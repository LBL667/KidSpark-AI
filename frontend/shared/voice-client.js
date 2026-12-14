/**
 * KidSpark · 前端语音客户端（shared/voice-client.js）
 * ------------------------------------------------------------------
 * 面向安卓浏览器 / 微信 H5：朗读(TTS) 与 录音转文字(ASR) 全部走服务端。
 *   - 服务端 TTS 会按句切片合成（单次上限约 100 字），返回多段音频 URL，
 *     这里按顺序连播（audioUrls 列表），最后一段结束再回调 onend。
 *   - 播放失败才回退 speechSynthesis（桌面兜底）。
 *   KidSparkVoice.tts(text,{lang,rate,onend,onerror})
 *   KidSparkVoice.stop()/pause()/resume()/isPlaying()
 *   var rec=KidSparkVoice.createRecorder(); rec.start()/rec.stop().then(text)
 * ------------------------------------------------------------------
 */
(function (g) {
  'use strict';
  var API = '/api/v1';
  var currentAudio = null;
  var playToken = 0;
  // 同文本合成结果缓存：音频直链短期内稳定，重播不再等合成
  var ttsCache = {};
  var ttsCacheTTL = 10 * 60 * 1000;

  function cacheGet(text) {
    var hit = ttsCache[text];
    if (hit && (Date.now() - hit.ts) < ttsCacheTTL) return hit.urls;
    if (hit) delete ttsCache[text];
    return null;
  }
  function cachePut(text, urls) {
    var keys = Object.keys(ttsCache);
    if (keys.length >= 30) delete ttsCache[keys[0]];
    ttsCache[text] = { urls: urls, ts: Date.now() };
  }

  function hasSpeech() { return 'speechSynthesis' in window; }

  function stop() {
    playToken++;                       // 使任何进行中的连播序列失效
    if (currentAudio) { try { currentAudio.pause(); } catch (e) {} currentAudio = null; }
    if (hasSpeech()) { try { speechSynthesis.cancel(); } catch (e) {} }
  }

  function _fallback(text, opts) {
    if (!hasSpeech()) { if (opts.onerror) { try { opts.onerror(); } catch (e) {} } return; }
    try {
      speechSynthesis.cancel();
      var u = new SpeechSynthesisUtterance(text);
      u.lang = opts.lang || 'zh-CN';
      u.rate = (opts.rate != null) ? opts.rate : 1;
      if (opts.onend) u.onend = function () { try { opts.onend(); } catch (e) {} };
      if (opts.onerror) u.onerror = function (e) { try { opts.onerror(e); } catch (_) {} };
      speechSynthesis.speak(u);
    } catch (e) { if (opts.onerror) { try { opts.onerror(e); } catch (_) {} } }
  }

  function tts(text, opts) {
    opts = opts || {};
    text = (text == null ? '' : String(text)).trim();
    if (!text) { if (opts.onerror) { try { opts.onerror(); } catch (e) {} } return; }
    stop();
    var tk = ++playToken;              // 本次播放的唯一令牌
    var done = false;
    function once(fn) { return function () { if (done) return; done = true; fn && fn.apply(null, arguments); }; }
    var onEnd = once(opts.onend);
    var onErr = once(function () { _fallback(text, { lang: opts.lang, rate: opts.rate, onend: opts.onend, onerror: opts.onerror }); });

    var pending = [];                  // 预加载的后续音频（消除句间等待）
    function playAt(urls, i) {
      if (tk !== playToken) return;                 // 已被新的播放/停止取代
      if (i >= urls.length) { currentAudio = null; onEnd(); return; }
      var a = pending[i] || new Audio(urls[i]);
      pending[i] = null;
      a.preload = 'auto';
      currentAudio = a;
      // 边播当前句边预加载下一句
      if (i + 1 < urls.length && !pending[i + 1]) {
        pending[i + 1] = new Audio(urls[i + 1]);
        pending[i + 1].preload = 'auto';
        try { pending[i + 1].load(); } catch (e) {}
      }
      a.onended = function () { if (tk !== playToken) return; playAt(urls, i + 1); };
      a.onerror = function () { if (tk !== playToken) return; currentAudio = null; onErr(); };
      var p = a.play();
      if (p && p.catch) p.catch(function () { if (tk !== playToken) return; currentAudio = null; onErr(); });
    }

    function fetchOnce() {
      return fetch(API + '/tts', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: text })
      }).then(function (r) { return r.json(); }).then(function (j) {
        var d = (j && j.data) || {};
        var urls = d.audioUrls || (d.audioUrl ? [d.audioUrl] : []);
        if (!urls.length) throw new Error('no audioUrl');
        return urls;
      });
    }

    var cached = cacheGet(text);
    if (cached && tk === playToken) { playAt(cached, 0); return; }
    fetchOnce().catch(function () {
      if (tk !== playToken) throw new Error('stopped');
      // 网络抖动重试一次
      return new Promise(function (res) { setTimeout(res, 600); }).then(fetchOnce);
    }).then(function (urls) {
      if (tk !== playToken) return;
      cachePut(text, urls);
      playAt(urls, 0);
    }).catch(function () { if (tk !== playToken) return; onErr(); });
  }

  function pause() {
    if (currentAudio) { try { currentAudio.pause(); return true; } catch (e) {} }
    if (hasSpeech()) { try { speechSynthesis.pause(); return true; } catch (e) {} }
    return false;
  }
  function resume() {
    if (currentAudio) { try { currentAudio.play(); return true; } catch (e) {} }
    if (hasSpeech()) { try { speechSynthesis.resume(); return true; } catch (e) {} }
    return false;
  }
  function isPlaying() {
    if (currentAudio) return !currentAudio.paused;
    if (hasSpeech()) return speechSynthesis.speaking;
    return false;
  }

  // ---- 录音 → WAV(16k 单声道) ----
  function _floatToWav(samples, sampleRate) {
    var buf = new ArrayBuffer(44 + samples.length * 2);
    var view = new DataView(buf);
    function ws(o, s) { for (var i = 0; i < s.length; i++) view.setUint8(o + i, s.charCodeAt(i)); }
    ws(0, 'RIFF'); view.setUint32(4, 36 + samples.length * 2, true); ws(8, 'WAVE'); ws(12, 'fmt ');
    view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true); view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    ws(36, 'data'); view.setUint32(40, samples.length * 2, true);
    var off = 44;
    for (var i = 0; i < samples.length; i++) {
      var s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7FFF, true); off += 2;
    }
    return new Blob([view], { type: 'audio/wav' });
  }
  function _downsample(data, inRate, outRate) {
    if (outRate >= inRate) return data;
    var ratio = inRate / outRate, newLen = Math.floor(data.length / ratio), res = new Float32Array(newLen), pos = 0;
    for (var i = 0; i < newLen; i++) {
      var idx = Math.floor(pos), frac = pos - idx;
      var s0 = data[idx] || 0, s1 = data[idx + 1] || s0;
      res[i] = s0 * (1 - frac) + s1 * frac; pos += ratio;
    }
    return res;
  }

  function createRecorder() {
    var stream = null, ctx = null, src = null, proc = null, buffers = [], sampleRate = 16000, recording = false;
    function start() {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        return Promise.reject(new Error('no-mediadevices'));
      }
      return navigator.mediaDevices.getUserMedia({ audio: true }).then(function (s) {
        stream = s;
        var AC = window.AudioContext || window.webkitAudioContext;
        try { ctx = new AC({ sampleRate: 16000 }); } catch (e) { ctx = new AC(); }
        sampleRate = ctx.sampleRate || 16000;
        src = ctx.createMediaStreamSource(s);
        proc = ctx.createScriptProcessor(4096, 1, 1);
        buffers = [];
        proc.onaudioprocess = function (ev) {
          if (!recording) return;
          buffers.push(new Float32Array(ev.inputBuffer.getChannelData(0)));
        };
        src.connect(proc); proc.connect(ctx.destination);
        recording = true;
        return true;
      });
    }
    function stop() {
      recording = false;
      try { proc && proc.disconnect(); src && src.disconnect(); } catch (e) {}
      try { stream && stream.getTracks().forEach(function (t) { t.stop(); }); } catch (e) {}
      try { ctx && ctx.close(); } catch (e) {}
      var total = 0; buffers.forEach(function (b) { total += b.length; });
      var merged = new Float32Array(total), off = 0;
      buffers.forEach(function (b) { merged.set(b, off); off += b.length; });
      var out = _downsample(merged, sampleRate, 16000);
      var blob = _floatToWav(out, 16000);
      var fd = new FormData(); fd.append('file', blob, 'rec.wav');
      return fetch(API + '/asr', { method: 'POST', body: fd }).then(function (r) { return r.json(); })
        .then(function (j) {
          if (j && j.code === 0 && j.data) return String(j.data.text || '').trim();
          throw new Error((j && j.message) || '识别失败');
        });
    }
    return { start: start, stop: stop, isRecording: function () { return recording; } };
  }

  g.KidSparkVoice = {
    tts: tts, stop: stop, pause: pause, resume: resume, isPlaying: isPlaying,
    createRecorder: createRecorder, hasSpeech: hasSpeech
  };
})(window);

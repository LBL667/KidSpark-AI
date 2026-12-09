/**
 * KidSpark · 移动端音频 / 麦克风适配层（shared/mobile-media.js）
 * ------------------------------------------------------------------
 * 解决三个移动端（含微信 H5 / iOS Safari）高频问题：
 *   1) 朗读(TTS)：speechSynthesis 必须在“用户手势”内首次触发才能出声；
 *      异步(await fetch)之后再 speak 会被静默拦截 → 桌面能响、手机没声。
 *   2) iOS 兼容：cancel() 后立刻 speak() 有概率被丢弃；需延迟 + resume()。
 *   3) 录音(ASR)：Web Speech / getUserMedia 在 iframe 内需显式授权，
 *      先 getUserMedia 触发系统麦克风授权弹窗，再启动识别更稳。
 *
 * 用法：
 *   <script src="../../shared/mobile-media.js"></script>
 *   KidSparkMedia.speak(text,{lang:'zh-CN',rate:.9,onend,onerror})
 *   KidSparkMedia.stop()
 *   KidSparkMedia.ensureMic().then(m=>{ if(m.ok) recog.start(); else ... })
 *   KidSparkMedia.unlock()   // 一般无需手调，首次触摸会自动解锁
 * ------------------------------------------------------------------
 */
(function (global) {
  'use strict';

  var hasTTS = ('speechSynthesis' in window) && ('SpeechSynthesisUtterance' in window);
  var unlocked = false;

  // 在用户手势内“预热”语音合成：说出一个 0 音量的空串，解锁音频会话。
  // iOS / 微信必须这样做一次，之后异步 speak 才能出声。
  function unlock() {
    if (unlocked || !hasTTS) return;
    unlocked = true;
    try {
      var u = new SpeechSynthesisUtterance(' ');
      u.volume = 0;
      u.rate = 1;
      u.lang = 'zh-CN';
      try { if (speechSynthesis.getVoices && speechSynthesis.getVoices().length === 0) { /* voices 异步加载，忽略 */ } } catch (e) {}
      speechSynthesis.speak(u);
      try { if (speechSynthesis.paused) speechSynthesis.resume(); } catch (e) {}
    } catch (e) { /* 忽略 */ }
  }

  // 首次任意交互（capture 阶段，早于业务 handler）即解锁音频
  ['pointerdown', 'touchstart', 'mousedown', 'click', 'keydown'].forEach(function (ev) {
    document.addEventListener(ev, unlock, { capture: true, passive: true });
  });

  function stop() {
    if (!hasTTS) return;
    try { speechSynthesis.cancel(); } catch (e) {}
  }

  // 稳健朗读：优先使用 speechSynthesis，处理 iOS 的 cancel→speak 静默问题
  function speak(text, opts) {
    opts = opts || {};
    text = (text == null) ? '' : String(text);
    if (!text) { if (opts.onerror) { try { opts.onerror(new Error('empty')); } catch (e) {} } return null; }
    if (!hasTTS) {
      if (opts.onerror) { try { opts.onerror(new Error('no-tts')); } catch (e) {} }
      return null;
    }
    unlock();
    try { speechSynthesis.cancel(); } catch (e) {}
    var u = new SpeechSynthesisUtterance(text);
    u.lang = opts.lang || 'zh-CN';
    u.rate = (opts.rate != null) ? opts.rate : 1;
    if (opts.pitch != null) u.pitch = opts.pitch;
    if (opts.volume != null) u.volume = opts.volume;
    if (opts.onend) u.onend = function () { try { opts.onend(); } catch (e) {} };
    if (opts.onerror) u.onerror = function (ev) { try { opts.onerror(ev); } catch (e) {} };
    // iOS：cancel 后立刻 speak 有概率被丢；稍作延迟并先 resume 更稳
    setTimeout(function () {
      try {
        if (speechSynthesis.paused) speechSynthesis.resume();
        speechSynthesis.speak(u);
      } catch (e) {
        if (opts.onerror) { try { opts.onerror(e); } catch (_) {} }
      }
    }, 60);
    return u;
  }

  /**
   * 申请麦克风权限（会触发系统授权弹窗）。默认拿到后立即停止音轨、释放麦克风，
   * 以免与随后的 SpeechRecognition 抢占麦克风。
   * 返回 Promise<{ok, stream?, reason?}>。
   */
  function ensureMic(keepStream) {
    return new Promise(function (resolve) {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        resolve({ ok: false, reason: 'no-mediadevices' });
        return;
      }
      navigator.mediaDevices.getUserMedia({ audio: true }).then(function (stream) {
        if (!keepStream) {
          try { stream.getTracks().forEach(function (t) { t.stop(); }); } catch (e) {}
          resolve({ ok: true });
        } else {
          resolve({ ok: true, stream: stream });
        }
      }).catch(function (err) {
        resolve({ ok: false, reason: (err && err.name) || 'error', err: err });
      });
    });
  }

  global.KidSparkMedia = {
    unlock: unlock,
    speak: speak,
    stop: stop,
    ensureMic: ensureMic,
    hasTTS: hasTTS,
    isSecure: function () { return window.isSecureContext !== false; },
    srSupported: !!(global.SpeechRecognition || global.webkitSpeechRecognition),
    get unlocked() { return unlocked; }
  };
})(window);

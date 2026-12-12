/**
 * KidSpark AI · 统一后端接口层（shared/api.js）
 * ------------------------------------------------------------------
 * 目的：五个业务模块（知天下 / 诗意园 / 小数岛 / Wonder ABC / 我的）
 *       的所有后端交互统一收敛到这里，业务代码只调用 KidSparkAPI.xxx()。
 *
 * 当前默认 mock 模式（USE_MOCK = true）：返回本地演示数据，前端零后端可运行。
 * 后端就绪后：
 *   1) 把 API_BASE 改成真实地址（如 https://api.example.com/api/v1 或 /api/v1）
 *   2) 把 USE_MOCK 改为 false
 *   即可无缝切换到真实后端，业务代码无需改动。
 *
 * 接口清单完全对应 backend/API_DOC.md（共 18+ 组 /api/v1/* 接口）。
 */
(function (global) {
  'use strict';

  // ===== 配置 =====
  var API_BASE = '/api/v1';
  var USE_MOCK = false;

  // ===== 接口路径常量（与 API_DOC.md 一一对应）=====
  var ENDPOINTS = {
    news: {
      feed: '/news/feed',                          // GET    资讯流
      story: '/news/stories/{storyId}',            // GET    新闻详情
      generate: '/news/generate',                  // POST   生成今日新闻
      version: '/news/version',                    // GET    当前生效期次与版本号
      stream: '/news/stream'                       // GET    SSE 实时更新推送
    },
    poetry: {
      plan: '/poetry/plan',                        // GET    按年级诗单 + 场景图 + 解说 + 朗读稿
      narration: '/poetry/{poemId}/narration',     // GET    单首完整朗读稿
      quiz: '/poetry/{poemId}/quiz',               // GET    该诗 10 关题目（不含答案）
      current: '/poetry/current',                  // GET    当前古诗（旧契约兼容）
      tts: '/poetry/tts',                          // POST   语音合成
      create: '/poetry/create',                    // POST   灵感创作小诗
      quizSubmit: '/poetry/quiz/submit'            // POST   答题判题
    },
    math: {
      problem: '/math/problems/current',           // GET    当前例题
      upload: '/math/upload',                      // POST   上传题目图片
      chat: '/math/chat',                          // POST   数学对话
      idea: '/math/idea',                          // POST   换个思路
      hint: '/math/hint',                          // POST   解题提示（旧契约）
      reset: '/math/sessions/reset'                // POST   重置会话
    },
    abc: {
      scenes: '/abc/scenes',                       // GET    分年级情景列表
      dialogueStart: '/abc/dialogue/start',        // POST   开始对话
      dialogueReply: '/abc/dialogue/reply',        // POST   用户回答判定
      dialogueHint: '/abc/dialogue/hint',          // POST   AI 生成提示文字
      words: '/abc/words',                         // GET    单词列表（旧契约）
      wordAudio: '/abc/words/{wordId}/audio',      // GET    单词发音
      progress: '/abc/progress'                    // POST   学习进度上报
    },
    user: {
      profile: '/user/profile',                    // GET    个人资料
      grade: '/user/grade',                        // PATCH  切换年级
      poems: '/user/poems',                        // GET    我的诗集
      favorites: '/user/favorites',                // GET/POST/DELETE 我的收藏
      favoritesBatchDelete: '/user/favorites/batch-delete', // POST 批量取消收藏
      report: '/user/report',                      // GET    学习报告
      parentalControl: '/user/parental-control',   // GET/PUT 家长控制
      settings: '/user/settings',                  // GET/PUT 设置
      about: '/app/about'                          // GET    关于我们
    },
    assistant: {
      chatStream: '/assistant/chat/stream',        // POST   SSE 流式问答
      reset: '/assistant/reset'                    // POST   重置助手会话
    }
  };

  // ===== mock 数据（演示用；完整基准数据见 backend/mock.json）=====
  var MOCK = {
    newsFeed: {
      categories: ['推荐', '科技', '自然', '艺术', '体育'],
      stories: [
        { storyId: 'rocket', title: '我国新一代火箭成功发射！', tags: ['航天', '科技'] },
        { storyId: 'panda', title: '大熊猫有了新家——更多森林被保护', tags: ['自然'] },
        { storyId: 'station', title: '中国空间站又有新发现', tags: ['航天', '科技'] },
        { storyId: 'polar', title: '北极冰川在变暖，科学家在行动', tags: ['自然', '科技'] }
      ]
    },
    poetryCurrent: {
      poemId: 'jingyesi',
      title: '静夜思',
      author: '李白',
      grade: '三年级',
      content: '床前明月光，疑是地上霜。举头望明月，低头思故乡。'
    },
    mathProblem: {
      sessionId: 'demo-session',
      problemId: 'apples-5',
      question: '一共有多少个苹果？',
      answer: '5'
    },
    abcWords: [
      { wordId: 'apple', word: 'apple', phonetic: '/ˈæpəl/', emoji: '🍎' },
      { wordId: 'banana', word: 'banana', phonetic: '/bəˈnænə/', emoji: '🍌' },
      { wordId: 'cat', word: 'cat', phonetic: '/kæt/', emoji: '🐱' },
      { wordId: 'dog', word: 'dog', phonetic: '/dɔːɡ/', emoji: '🐶' },
      { wordId: 'sun', word: 'sun', phonetic: '/sʌn/', emoji: '☀️' }
    ],
    userProfile: {
      nickname: '阳光小宝',
      level: 3,
      grade: '三年级',
      stats: { points: 56, tasks: 12, poems: 8, medals: 5 }
    }
  };

  // ===== 通用请求 =====
  function buildUrl(path, params) {
    var url = API_BASE + path;
    if (params) {
      var qs = [];
      Object.keys(params).forEach(function (k) {
        if (params[k] !== undefined && params[k] !== null) {
          qs.push(encodeURIComponent(k) + '=' + encodeURIComponent(params[k]));
        }
      });
      if (qs.length) url += (url.indexOf('?') === -1 ? '?' : '&') + qs.join('&');
    }
    return url;
  }

  // 演示模式单用户身份：首次访问生成 UUID 存 localStorage（BACKEND_DEV_DOC.md 一、总体架构）
  function getClientId() {
    try {
      var v = localStorage.getItem('kidspark:clientId');
      if (!v) {
        v = 'c-' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);
        localStorage.setItem('kidspark:clientId', v);
      }
      return v;
    } catch (e) { return 'demo-user'; }
  }

  function currentGrade() {
    try { return localStorage.getItem('kidspark:grade') || ''; } catch (e) { return ''; }
  }

  function request(method, path, options) {
    options = options || {};
    var url = buildUrl(path, options.params);
    // GET 请求加时间戳，避免浏览器启发式缓存导致生成后拿不到新数据
    if (method === 'GET') url += (url.indexOf('?') === -1 ? '?' : '&') + '_t=' + Date.now();
    var init = { method: method, headers: { 'Accept': 'application/json' } };
    init.headers['X-Client-Id'] = getClientId();
    var grade = currentGrade();
    // HTTP 头只允许单字节字符：中文年级需百分号编码，后端解码
    if (grade) init.headers['X-Child-Grade'] = encodeURIComponent(grade);
    if (options.body !== undefined) {
      if (options.body instanceof FormData) {
        init.body = options.body; // 交浏览器自动设置 multipart 边界
      } else {
        init.headers['Content-Type'] = 'application/json';
        init.body = JSON.stringify(options.body);
      }
    }
    return fetch(url, init).then(function (res) {
      if (!res.ok) throw new Error('HTTP ' + res.status + ' ' + url);
      return res.json();
    });
  }

  // mock 包装：USE_MOCK 时直接返回 Promise.resolve(数据)
  function mock(value) {
    return new Promise(function (resolve) { setTimeout(function () { resolve(value); }, 0); });
  }

  // ===== 业务接口方法 =====
  var KidSparkAPI = {
    config: { API_BASE: API_BASE, USE_MOCK: USE_MOCK, ENDPOINTS: ENDPOINTS },

    // ---- 知天下 ----
    getNewsFeed: function (params) {
      if (USE_MOCK) return mock(MOCK.newsFeed);
      return request('GET', ENDPOINTS.news.feed, { params: params });
    },
    getNewsStory: function (storyId) {
      if (USE_MOCK) {
        var s = MOCK.newsFeed.stories.filter(function (x) { return x.storyId === storyId; })[0] || null;
        return mock(s);
      }
      return request('GET', ENDPOINTS.news.story.replace('{storyId}', encodeURIComponent(storyId)));
    },
    generateNews: function (body) {
      if (USE_MOCK) return mock({ ok: true });
      return request('POST', ENDPOINTS.news.generate, { body: body });
    },
    // 异步生成任务：提交 -> 轮询（BACKEND_DEV_DOC.md 4.1）
    generateNewsTask: function (body) {
      if (USE_MOCK) return mock({ taskId: 'mock-task', cached: false });
      return request('POST', ENDPOINTS.news.generate, { body: body });
    },
    pollNewsTask: function (taskId) {
      if (USE_MOCK) {
        return mock({ taskId: taskId, status: 'done', step: 'pack', progress: 100, cached: false });
      }
      return request('GET', ENDPOINTS.news.generate + '/' + encodeURIComponent(taskId));
    },
    getNewsVersion: function (params) {
      if (USE_MOCK) {
        return mock({ code: 0, data: { grade: currentGrade() || '三年级', date: null, version: null, ready: false } });
      }
      return request('GET', ENDPOINTS.news.version, { params: params });
    },
    subscribeNewsUpdates: function (opts) {
      opts = opts || {};
      if (USE_MOCK || typeof EventSource === 'undefined') {
        return { close: function () {}, source: null };
      }
      var grade = opts.grade || currentGrade() || '三年级';
      var url = buildUrl(ENDPOINTS.news.stream, { grade: grade });
      var source = new EventSource(url);
      source.addEventListener('hello', function (e) {
        if (!opts.onHello) return;
        try { opts.onHello(JSON.parse(e.data || '{}')); } catch (err) {}
      });
      source.addEventListener('news_updated', function (e) {
        if (!opts.onUpdate) return;
        try { opts.onUpdate(JSON.parse(e.data || '{}')); } catch (err) {}
      });
      source.onerror = function (err) {
        if (opts.onError) opts.onError(err);
      };
      return {
        source: source,
        close: function () { try { source.close(); } catch (e) {} }
      };
    },

    // ---- 诗意园 ----
    getPoetryPlan: function (params) {
      if (USE_MOCK) return mock({ grade: '三年级', poems: [] });
      return request('GET', ENDPOINTS.poetry.plan, { params: params });
    },
    getPoetryNarration: function (poemId) {
      if (USE_MOCK) return mock({ poemId: poemId, scenes: [], script: '' });
      return request('GET', ENDPOINTS.poetry.narration.replace('{poemId}', encodeURIComponent(poemId)));
    },
    getPoetryQuiz: function (poemId) {
      if (USE_MOCK) return mock({ poemId: poemId, levels: [] });
      return request('GET', ENDPOINTS.poetry.quiz.replace('{poemId}', encodeURIComponent(poemId)));
    },
    getPoetryCurrent: function (params) {
      if (USE_MOCK) return mock(MOCK.poetryCurrent);
      return request('GET', ENDPOINTS.poetry.current, { params: params });
    },
    poetryTts: function (text) {
      if (USE_MOCK) return mock({ audioUrl: null, fallback: 'speechSynthesis' });
      return request('POST', ENDPOINTS.poetry.tts, { body: { text: text } });
    },
    // BACKEND_DEV_DOC.md 5.3：{grade, genre, text}
    createPoetry: function (body) {
      if (typeof body === 'string') body = { text: body };
      if (USE_MOCK) return mock({ title: '我的小诗', lines: ['（演示模式）', body.text || ''], genre: body.genre || '童谣' });
      return request('POST', ENDPOINTS.poetry.create, { body: body });
    },
    submitPoetryQuiz: function (body) {
      if (USE_MOCK) return mock({ isCorrect: true, feedback: '答对啦！', pointsAwarded: 5 });
      return request('POST', ENDPOINTS.poetry.quizSubmit, { body: body });
    },

    // ---- 小数岛 ----
    getMathProblem: function (params) {
      if (USE_MOCK) return mock(MOCK.mathProblem);
      return request('GET', ENDPOINTS.math.problem, { params: params });
    },
    uploadMathImage: function (file, sessionId) {
      if (USE_MOCK) return mock({ fileId: 'mock-file', imageId: 'mock-file', imageUrl: URL.createObjectURL(file), sessionId: sessionId || 'mock-session' });
      var fd = new FormData(); fd.append('file', file);
      if (sessionId) fd.append('sessionId', sessionId);
      return request('POST', ENDPOINTS.math.upload, { body: fd });
    },
    mathChat: function (body) {
      if (USE_MOCK) return mock({ sessionId: body.sessionId, reply: '（演示模式）我们一起想一想～' });
      return request('POST', ENDPOINTS.math.chat, { body: body });
    },
    // BACKEND_DEV_DOC.md 六：换个思路（对最近一条 AI 回复换角度重新生成）
    mathIdea: function (sessionId) {
      if (USE_MOCK) return mock({ sessionId: sessionId, reply: '（演示模式）我们换一种数法：两个两个地数～' });
      return request('POST', ENDPOINTS.math.idea, { body: { sessionId: sessionId } });
    },
    mathHint: function (body) {
      if (USE_MOCK) return mock({ hint: '也可以从左到右一个一个数：1、2、3、4、5。' });
      return request('POST', ENDPOINTS.math.hint, { body: body });
    },
    resetMathSession: function (body) {
      if (typeof body === 'string') body = { mode: body };
      body = body || {};
      if (USE_MOCK) return mock({ sessionId: 'demo-session', problem: null });
      return request('POST', ENDPOINTS.math.reset, { body: body });
    },

    // ---- Wonder ABC ----
    getAbcScenes: function (params) {
      if (USE_MOCK) return mock({ grade: '三年级', scenes: [] });
      return request('GET', ENDPOINTS.abc.scenes, { params: params });
    },
    abcDialogueStart: function (body) {
      if (USE_MOCK) return mock({ sessionId: 'mock-abc', step: 0, total: 2, en: 'Hello!', aiZh: '你好！', tip: '' });
      return request('POST', ENDPOINTS.abc.dialogueStart, { body: body });
    },
    abcDialogueReply: function (body) {
      if (USE_MOCK) return mock({ verdict: 'correct', feedbackZh: '听起来很棒！', stars: 10, finished: false, nextEn: 'I like apples.', nextZh: '我喜欢苹果。' });
      return request('POST', ENDPOINTS.abc.dialogueReply, { body: body });
    },
    abcDialogueHint: function (body) {
      if (USE_MOCK) return mock({ hintZh: '试着大声说出 you like 后面加上喜欢的东西哦！' });
      return request('POST', ENDPOINTS.abc.dialogueHint, { body: body });
    },
    getAbcWords: function (params) {
      if (USE_MOCK) return mock(MOCK.abcWords);
      return request('GET', ENDPOINTS.abc.words, { params: params });
    },
    getAbcWordAudio: function (wordId) {
      if (USE_MOCK) return mock({ audioUrl: null, fallback: 'speechSynthesis' });
      return request('GET', ENDPOINTS.abc.wordAudio.replace('{wordId}', encodeURIComponent(wordId)));
    },
    reportAbcProgress: function (body) {
      if (USE_MOCK) return mock({ ok: true });
      return request('POST', ENDPOINTS.abc.progress, { body: body });
    },

    // ---- 我的 / 个人中心 ----
    getUserProfile: function () {
      if (USE_MOCK) return mock(MOCK.userProfile);
      return request('GET', ENDPOINTS.user.profile);
    },
    updateUserGrade: function (grade) {
      if (USE_MOCK) return mock({ grade: grade });
      return request('PATCH', ENDPOINTS.user.grade, { body: { grade: grade } });
    },
    getUserPoems: function (params) {
      if (USE_MOCK) return mock({ items: [], total: 0 });
      return request('GET', ENDPOINTS.user.poems, { params: params });
    },
    saveUserPoem: function (body) {
      if (USE_MOCK) return mock({ saved: true });
      return request('POST', ENDPOINTS.user.poems, { body: body });
    },
    getUserFavorites: function (params) {
      if (USE_MOCK) return mock({ items: [], total: 0 });
      return request('GET', ENDPOINTS.user.favorites, { params: params });
    },
    addUserFavorite: function (body) {
      if (USE_MOCK) return mock({ code: 0, data: { saved: true, item: body } });
      return request('POST', ENDPOINTS.user.favorites, { body: body });
    },
    removeUserFavorite: function (favoriteId) {
      if (USE_MOCK) return mock({ code: 0, data: { removed: 1, favoriteId: favoriteId } });
      return request('DELETE', ENDPOINTS.user.favorites + '/' + encodeURIComponent(favoriteId));
    },
    batchRemoveUserFavorites: function (ids) {
      if (USE_MOCK) return mock({ code: 0, data: { removed: (ids || []).length } });
      return request('POST', ENDPOINTS.user.favoritesBatchDelete, { body: { ids: ids } });
    },
    getUserReport: function (params) {
      if (USE_MOCK) return mock({ studyMinutes: 0, completedTasks: 0, subjectBreakdown: {} });
      return request('GET', ENDPOINTS.user.report, { params: params });
    },
    getParentalControl: function () {
      if (USE_MOCK) return mock({ enabled: false, dailyLimitMinutes: 60 });
      return request('GET', ENDPOINTS.user.parentalControl);
    },
    updateParentalControl: function (body) {
      if (USE_MOCK) return mock({ enabled: !!body.enabled });
      return request('PUT', ENDPOINTS.user.parentalControl, { body: body });
    },
    getSettings: function () {
      if (USE_MOCK) return mock({ soundEffects: true, autoPlayVoice: true, reducedMotion: false });
      return request('GET', ENDPOINTS.user.settings);
    },
    updateSettings: function (body) {
      if (USE_MOCK) return mock(body);
      return request('PUT', ENDPOINTS.user.settings, { body: body });
    },
    getAbout: function () {
      if (USE_MOCK) return mock({ appName: 'KidSpark AI', version: '1.0.0' });
      return request('GET', ENDPOINTS.user.about);
    },

    // ---- 全局悬浮 AI 助手 ----
    assistantChatStream: function (body, handlers) {
      handlers = handlers || {};
      var controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
      var aborted = false;

      if (USE_MOCK) {
        var timer = setTimeout(function () {
          if (!aborted && handlers.onError) handlers.onError(new Error('USE_MOCK'));
        }, 0);
        return {
          abort: function () {
            aborted = true;
            clearTimeout(timer);
          }
        };
      }

      var headers = {
        'Content-Type': 'application/json',
        'Accept': 'text/event-stream',
        'X-Client-Id': getClientId()
      };
      var grade = currentGrade();
      if (grade) headers['X-Child-Grade'] = encodeURIComponent(grade);

      var url = buildUrl(ENDPOINTS.assistant.chatStream);
      fetch(url, {
        method: 'POST',
        headers: headers,
        body: JSON.stringify(body || {}),
        signal: controller ? controller.signal : undefined
      }).then(function (res) {
        if (!res.ok || !res.body || !res.body.getReader) {
          throw new Error('HTTP ' + res.status);
        }
        var ctype = (res.headers.get('content-type') || '').toLowerCase();
        if (ctype.indexOf('text/event-stream') === -1) {
          throw new Error('Unexpected content-type: ' + ctype);
        }

        var reader = res.body.getReader();
        var decoder = new TextDecoder('utf-8');
        var buffer = '';
        var finished = false;

        function dispatchFrame(rawFrame) {
          if (!rawFrame) return;
          var lines = rawFrame.split(/\r?\n/);
          var eventName = 'message';
          var dataLines = [];
          for (var i = 0; i < lines.length; i++) {
            var line = lines[i];
            if (!line || line.charAt(0) === ':') continue;
            if (line.indexOf('event:') === 0) {
              eventName = line.slice(6).trim();
            } else if (line.indexOf('data:') === 0) {
              dataLines.push(line.slice(5).replace(/^\s/, ''));
            }
          }
          if (!dataLines.length) return;
          var payload = {};
          try {
            payload = JSON.parse(dataLines.join('\n'));
          } catch (e) {
            payload = { text: dataLines.join('\n') };
          }
          if (eventName === 'meta') {
            if (handlers.onMeta) handlers.onMeta(payload);
          } else if (eventName === 'delta') {
            if (handlers.onDelta && payload.text) handlers.onDelta(payload.text, payload);
          } else if (eventName === 'done') {
            finished = true;
            if (handlers.onDone) handlers.onDone(payload);
          } else if (eventName === 'error') {
            finished = true;
            if (handlers.onError) handlers.onError(new Error(payload.message || 'AI error'));
          }
        }

        function pump() {
          return reader.read().then(function (result) {
            if (aborted) return;
            if (result.value) {
              buffer += decoder.decode(result.value, { stream: !result.done });
              var normalized = buffer.replace(/\r\n/g, '\n');
              var sepIdx;
              while ((sepIdx = normalized.indexOf('\n\n')) !== -1) {
                var frame = normalized.slice(0, sepIdx);
                normalized = normalized.slice(sepIdx + 2);
                dispatchFrame(frame);
              }
              buffer = normalized;
            }
            if (result.done) {
              if (buffer.trim()) dispatchFrame(buffer.trim());
              if (!finished && !aborted && handlers.onDone) handlers.onDone({});
              return;
            }
            return pump();
          });
        }
        return pump();
      }).catch(function (err) {
        if (aborted || (err && err.name === 'AbortError')) return;
        if (handlers.onError) handlers.onError(err);
      });

      return {
        abort: function () {
          aborted = true;
          if (controller) {
            try { controller.abort(); } catch (e) {}
          }
        }
      };
    },

    resetAssistantSession: function (sessionId) {
      if (USE_MOCK) return mock({ code: 0, data: { sessionId: '' } });
      return request('POST', ENDPOINTS.assistant.reset, {
        body: { sessionId: sessionId || null }
      });
    }
  };

  global.KidSparkAPI = KidSparkAPI;
})(window);

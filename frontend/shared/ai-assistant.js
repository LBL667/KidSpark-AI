/**
 * KidSpark AI · 全局悬浮语音 AI 助手（shared/ai-assistant.js）
 * ------------------------------------------------------------------
 * 状态流转：
 *   1. collapsed : 边缘常驻悬浮球（3.5s 闲置自动边缘半露休眠 Zz，支持自由拖拽吸边）
 *   2. input     : 点击悬浮球且无历史消息 -> 半模糊遮罩 + 底部胶囊语音输入栏（无顶部对话窗）
 *   3. reading   : 发送消息后 -> 顶部悬浮对话卡片 + 底部长条语音输入栏覆盖 Tab 栏
 */
(function (global) {
  'use strict';

  var scriptEl = document.currentScript;
  var scriptSrc = (scriptEl && scriptEl.src) || location.href;
  var ASSET_ACTIVE = new URL('./assets/ai-robot-active.png', scriptSrc).href;
  var ASSET_SLEEP = new URL('./assets/ai-robot-sleep.png', scriptSrc).href;
  var ASSET_USER = new URL('../assets/Personal_Center_UI_Assets/01_头像.png', scriptSrc).href;

  var STORAGE_KEY = 'kidspark:ai:assistant:v1';
  var TTS_KEY = 'kidspark:ai:tts'; // 自动朗读开关（默认开）
  var IDLE_SLEEP_MS = 3500;
  var FAB_SIZE = 64;
  var FAB_MARGIN = 12;
  // 悬浮球默认纵向位置：视口高度比例。0.445 让 64px 悬浮球中心落在约 48% 屏高处，
  // 即屏幕右侧边缘、垂直居中的空白带——用户不用往顶部找，也不挡标题和轮播。
  var FAB_DEFAULT_Y_RATIO = 0.445;

  // 自动朗读图标（扁平线性 SVG，与语音条图标同风格）
  var TTS_SVG_ON = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 5 6.5 9H3v6h3.5L11 19V5z"></path><path d="M15.5 8.5a5 5 0 0 1 0 7"></path><path d="M18.5 5.5a9 9 0 0 1 0 13"></path></svg>';
  var TTS_SVG_OFF = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 5 6.5 9H3v6h3.5L11 19V5z"></path><path d="m16 9.5 5 5M21 9.5l-5 5"></path></svg>';

  function initAssistant() {
    if (document.getElementById('ks-ai-root')) return;

    var state = 'collapsed'; // 'collapsed' | 'input' | 'reading'
    var sheetTier = 1; // 对话窗高度档位：0=50%-60% 1=60%-70% 2=70%-80% 3=80%-90%（默认 60%-70%）
    var sessionId = null;
    var messages = [];
    var isGenerating = false;
    var activeStream = null;
    var localTimer = null;
    var promptsOpen = false;
    var userScrolledUp = false;
    var idleTimer = null;
    var wakeAnimTimer = null;
    var toastTimer = null;

    var fabState = {
      side: 'right',
      x: 0,
      y: 0,
      awake: true,
      initialized: false,
      // 用户是否手动拖动过位置；没拖过就用默认位置（右侧边缘、屏幕中部偏上）
      userMoved: false
    };

    var recorder = null;
    var isRecording = false;
    var speechRec = null;
    var isRecognizing = false;
    var isHolding = false;
    var isCancelArmed = false;
    var recordStartAt = 0;
    var recordToken = 0;
    var activePointerId = null;

    // ==== 持久化读写（sessionStorage，同一会话保留记录） ====
    function loadSaved() {
      try {
        var raw = sessionStorage.getItem(STORAGE_KEY);
        if (!raw) return;
        var data = JSON.parse(raw);
        if (data && typeof data === 'object') {
          if (typeof data.sessionId === 'string') sessionId = data.sessionId;
          if (Array.isArray(data.messages)) {
            messages = data.messages.filter(function (m) {
              return m && (m.role === 'user' || m.role === 'bot') && typeof m.text === 'string' && m.text.length > 0;
            }).slice(-30);
          }
          // 只有用户自己拖动过才恢复保存的位置；早期版本没有 userMoved 标记，
          // 里面存的是旧默认值，若照搬会让新的默认位置失效。
          if (data.fab && data.fab.userMoved === true && (data.fab.side === 'left' || data.fab.side === 'right') && Number.isFinite(data.fab.y)) {
            fabState.side = data.fab.side;
            fabState.y = data.fab.y;
            fabState.userMoved = true;
          }
        }
      } catch (e) {}
    }

    function saveState() {
      try {
        sessionStorage.setItem(STORAGE_KEY, JSON.stringify({
          sessionId: sessionId,
          messages: messages.map(function (m) { return { role: m.role, text: m.text }; }).slice(-30),
          fab: { side: fabState.side, y: Math.round(fabState.y), userMoved: fabState.userMoved === true }
        }));
      } catch (e) {}
    }

    loadSaved();

    // ==== DOM 构建 ====
    var root = document.createElement('div');
    root.id = 'ks-ai-root';
    root.className = 'ks-ai-root';
    root.innerHTML =
      '<div class="ks-ai-backdrop" aria-hidden="true"></div>' +
      '<div class="ks-ai-blank-hint" aria-hidden="true"><span>点击空白处可以取消哦~</span></div>' +
      '<button type="button" class="ks-ai-fab" data-side="' + fabState.side + '" aria-label="打开 AI 小助手">' +
        '<span class="ks-ai-fab-inner">' +
          '<span class="ks-ai-fab-awake"><img src="' + ASSET_ACTIVE + '" alt="AI 小助手" draggable="false"></span>' +
          '<span class="ks-ai-fab-sleep" aria-hidden="true">' +
            '<span class="ks-ai-zz-wrap">' +
              '<span class="ks-ai-zz-bubble">Z<sub>z</sub></span>' +
              '<span class="ks-ai-zz-dot"></span>' +
            '</span>' +
            '<span class="ks-ai-sleep-tab"></span>' +
            '<img class="ks-ai-sleep-img" src="' + ASSET_SLEEP + '" alt="" draggable="false">' +
          '</span>' +
        '</span>' +
      '</button>' +
      '<section class="ks-ai-sheet" role="dialog" aria-modal="false" aria-label="小知 AI 助手对话窗" aria-hidden="true">' +
        '<header class="ks-ai-header">' +
          '<div class="ks-ai-title-wrap">' +
            '<span class="ks-ai-badge"><img src="' + ASSET_ACTIVE + '" alt="" draggable="false"></span>' +
            '<h2 class="ks-ai-title">小知 AI 助手</h2>' +
            '<span class="ks-ai-subtitle">知天下伙伴</span>' +
          '</div>' +
          '<div class="ks-ai-header-actions">' +
            '<button type="button" class="ks-ai-icon-btn ks-ai-icon-btn--tts" data-ai-action="tts" title="自动朗读：开（点击关闭）" aria-label="自动朗读开关" aria-pressed="true">' +
              TTS_SVG_ON +
            '</button>' +
            '<button type="button" class="ks-ai-icon-btn" data-ai-action="reset" title="开启新对话" aria-label="新对话">' +
              '<span aria-hidden="true">↻</span><span>新对话</span>' +
            '</button>' +
            '<button type="button" class="ks-ai-icon-btn ks-ai-icon-btn--close" data-ai-action="collapse" title="收起助手" aria-label="收起对话窗">×</button>' +
          '</div>' +
        '</header>' +
        '<div class="ks-ai-messages" role="log" aria-live="polite"></div>' +
        '<div class="ks-ai-tier-hint" aria-hidden="true"></div>' +
        '<div class="ks-ai-handle" role="separator" aria-orientation="horizontal" aria-label="上下拖动调整对话窗高度（50%-60%/60%-70%/70%-80%/80%-90% 四档），上滑到底收起">' +
          '<span class="ks-ai-handle-pill" aria-hidden="true"></span>' +
        '</div>' +
      '</section>' +
      '<div class="ks-ai-composer-wrap" aria-hidden="true">' +
        '<div class="ks-ai-prompts" hidden></div>' +
        '<div class="ks-ai-composer">' +
          '<button type="button" class="ks-ai-tool-btn" data-ai-action="prompts" title="快捷提问" aria-label="快捷提问" aria-expanded="false">✦</button>' +
          '<button type="button" class="ks-ai-voice-bar" data-ai-action="voice" title="按住说话" aria-label="按住说话，问问小知" aria-pressed="false">' +
            '<span class="ks-ai-voice-icon" aria-hidden="true">' +
              '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">' +
                '<rect x="9" y="2.5" width="6" height="11" rx="3"></rect>' +
                '<path d="M5 10.5a7 7 0 0 0 14 0"></path>' +
                '<path d="M12 17.5v4M9 21.5h6"></path>' +
              '</svg>' +
            '</span>' +
            '<span class="ks-ai-voice-wave" aria-hidden="true"><i></i><i></i><i></i></span>' +
            '<span class="ks-ai-voice-label">按住说话，问问小知</span>' +
          '</button>' +
          '<button type="button" class="ks-ai-send-btn is-stop" data-ai-action="stop" aria-label="停止生成" hidden>' +
            '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2.5"></rect></svg>' +
          '</button>' +
        '</div>' +
      '</div>' +
      '<div class="ks-ai-toast" role="status" aria-live="polite"></div>';

    document.body.appendChild(root);

    var backdrop = root.querySelector('.ks-ai-backdrop');
    var blankHintEl = root.querySelector('.ks-ai-blank-hint');
    var fab = root.querySelector('.ks-ai-fab');
    var sheet = root.querySelector('.ks-ai-sheet');
    var messagesEl = root.querySelector('.ks-ai-messages');
    var handleEl = root.querySelector('.ks-ai-handle');
    var tierHintEl = root.querySelector('.ks-ai-tier-hint');
    var composerWrap = root.querySelector('.ks-ai-composer-wrap');
    var promptsEl = root.querySelector('.ks-ai-prompts');
    var promptsBtn = root.querySelector('[data-ai-action="prompts"]');
    var voiceBtn = root.querySelector('[data-ai-action="voice"]');
    var voiceLabelEl = root.querySelector('.ks-ai-voice-label');
    var stopBtn = root.querySelector('[data-ai-action="stop"]');
    var resetBtn = root.querySelector('[data-ai-action="reset"]');
    var collapseBtn = root.querySelector('[data-ai-action="collapse"]');
    var ttsBtn = root.querySelector('[data-ai-action="tts"]');
    var toastEl = root.querySelector('.ks-ai-toast');

    // ==== 小知回答自动朗读 ====
    function ttsEnabled() {
      try { return localStorage.getItem(TTS_KEY) !== '0'; } catch (e) { return true; }
    }
    function ttsSet(on) {
      try { localStorage.setItem(TTS_KEY, on ? '1' : '0'); } catch (e) {}
    }
    // 去掉表情/符号/markdown 记号，避免朗读念出奇怪内容
    function cleanSpeechText(t) {
      return String(t || '')
        .replace(/[\u{1F000}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}\u{2B00}-\u{2BFF}]/gu, ' ')
        .replace(/[*#`~[\]()<>|]/g, ' ')
        .replace(/\s+/g, ' ')
        .trim();
    }
    function speakReply(text) {
      if (!ttsEnabled() || state === 'collapsed') return;
      if (!global.KidSparkVoice || !global.KidSparkVoice.tts) return;
      var clean = cleanSpeechText(text);
      if (!clean) return;
      try { global.KidSparkVoice.tts(clean, { lang: 'zh-CN', rate: .95 }); } catch (e) {}
    }
    function stopSpeak() {
      if (global.KidSparkVoice) { try { global.KidSparkVoice.stop(); } catch (e) {} }
    }
    function refreshTtsBtn() {
      if (!ttsBtn) return;
      var on = ttsEnabled();
      ttsBtn.innerHTML = on ? TTS_SVG_ON : TTS_SVG_OFF;
      ttsBtn.setAttribute('aria-pressed', String(on));
      ttsBtn.classList.toggle('is-off', !on);
      ttsBtn.title = on ? '自动朗读：开（点击关闭）' : '自动朗读：关（点击开启）';
    }
    ttsBtn.addEventListener('click', function () {
      var on = !ttsEnabled();
      ttsSet(on);
      refreshTtsBtn();
      if (!on) stopSpeak();
      showToast(on ? '小知回答后会自动朗读' : '已关闭自动朗读');
    });
    refreshTtsBtn();

    // ==== 工具函数 ====
    function showToast(msg) {
      clearTimeout(toastTimer);
      toastEl.textContent = msg;
      toastEl.classList.add('is-visible');
      toastTimer = setTimeout(function () {
        toastEl.classList.remove('is-visible');
      }, 1800);
    }

    function getViewportMetrics() {
      var vv = global.visualViewport;
      var h = vv ? vv.height : global.innerHeight;
      var top = vv ? vv.offsetTop : 0;
      var rootRect = root.getBoundingClientRect();
      return {
        width: rootRect.width || Math.min(480, global.innerWidth),
        height: h || global.innerHeight,
        offsetTop: top || 0
      };
    }

    function syncVisualViewport() {
      var vv = global.visualViewport;
      if (vv) {
        root.style.setProperty('--ks-vv-top', Math.round(vv.offsetTop) + 'px');
        root.style.setProperty('--ks-vv-height', Math.round(vv.height) + 'px');
      } else {
        root.style.setProperty('--ks-vv-top', '0px');
        root.style.setProperty('--ks-vv-height', '100dvh');
      }
      if (state === 'reading') {
        updateSheetHeight();
      } else {
        clampAndPositionFab(false);
      }
      if (state === 'input') scheduleLayoutBlankHint();
    }

    function getPageContext() {
      var ctx = { page: '知天下', category: '', headlines: [], activeStory: null };
      try {
        if (typeof global.KidSparkAIContext === 'function') {
          var custom = global.KidSparkAIContext();
          if (custom && typeof custom === 'object') return custom;
        }
      } catch (e) {}

      var activeTab = document.querySelector('.category[aria-selected="true"]');
      if (activeTab) ctx.category = activeTab.dataset.category || activeTab.textContent.trim();
      var cards = document.querySelectorAll('#news-list .news-card');
      for (var i = 0; i < cards.length && i < 5; i++) {
        var h2 = cards[i].querySelector('h2');
        var sum = cards[i].querySelector('.summary span:last-child');
        if (h2) {
          ctx.headlines.push({
            title: h2.textContent.trim(),
            summary: sum ? sum.textContent.trim() : ''
          });
        }
      }
      return ctx;
    }

    function getQuickPrompts() {
      var ctx = getPageContext();
      var list = [];
      if (ctx.activeStory && ctx.activeStory.title) {
        list.push('用小故事讲讲《' + ctx.activeStory.title.slice(0, 14) + '…》');
      }
      if (ctx.headlines && ctx.headlines.length) {
        var first = ctx.headlines[0].title || '';
        if (first) {
          list.push('为什么「' + first.slice(0, 13) + (first.length > 13 ? '…' : '') + '」这么厉害？');
        }
      }
      list.push(ctx.category ? ('今天「' + ctx.category + '」里最有趣的是什么？') : '今天世界上有哪些新鲜事？');
      list.push('帮我解释一个新闻里的科学小知识');
      return list.slice(0, 3);
    }

    function renderQuickPrompts() {
      var items = getQuickPrompts();
      promptsEl.innerHTML = '';
      items.forEach(function (q) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'ks-ai-prompt-chip';
        b.textContent = q;
        b.addEventListener('click', function () {
          setPromptsOpen(false);
          submitQuery(q);
        });
        promptsEl.appendChild(b);
      });
    }

    function setPromptsOpen(open) {
      promptsOpen = !!open;
      if (promptsOpen) renderQuickPrompts();
      promptsEl.hidden = !promptsOpen;
      promptsBtn.classList.toggle('is-active', promptsOpen);
      promptsBtn.setAttribute('aria-expanded', String(promptsOpen));
      if (state === 'reading') updateSheetHeight();
      layoutBlankHint();
    }

    // ==== 中间空白区提示：点击空白处可以取消哦~ ====
    // 只在「刚打开、还没有对话」的输入态显示，居中于顶部到输入区之间的空白地带。
    function scheduleLayoutBlankHint() {
      requestAnimationFrame(layoutBlankHint);
    }

    function layoutBlankHint() {
      if (!blankHintEl) return;
      var show = state === 'input';
      if (show) {
        // 空白区上界取屏幕顶部，下界取问题提示（显示中）或输入栏顶部
        var rootRect = root.getBoundingClientRect();
        var composerRect = composerWrap.getBoundingClientRect();
        var topY = rootRect.top + 16;
        var bottomY = composerRect.top;
        if (promptsOpen && !promptsEl.hidden) {
          var promptsRect = promptsEl.getBoundingClientRect();
          if (promptsRect.height > 0) bottomY = promptsRect.top;
        }
        bottomY -= 12;
        if (bottomY - topY < 96) {
          show = false;
        } else {
          blankHintEl.style.top = Math.round((topY + bottomY) / 2 - rootRect.top) + 'px';
        }
      }
      blankHintEl.classList.toggle('is-visible', show);
      blankHintEl.setAttribute('aria-hidden', String(!show));
    }
    function notifyShell(open) {
      if (open) document.documentElement.setAttribute('data-ks-ai-open', '');
      else document.documentElement.removeAttribute('data-ks-ai-open');
      try {
        if (global.parent && global.parent !== global) {
          global.parent.postMessage({ type: 'kidspark:ai-overlay', open: !!open }, '*');
        }
      } catch (e) {}
    }

    function updateScrollLock(locked) {
      document.documentElement.classList.toggle('ks-ai-scroll-lock', !!locked);
      document.body.classList.toggle('ks-ai-scroll-lock', !!locked);
    }

    // ==== 悬浮球定位、唤醒/休眠、吸边 ====
    function getFabBounds(awake) {
      var m = getViewportMetrics();
      var margin = awake ? FAB_MARGIN : 0;
      var minX = margin;
      var maxX = Math.max(margin, m.width - FAB_SIZE - margin);
      var minY = 58;
      var maxY = Math.max(minY, m.height - FAB_SIZE - 96);
      return { minX: minX, maxX: maxX, minY: minY, maxY: maxY, width: m.width, height: m.height };
    }

    function applyFabVisual(animate) {
      if (!animate) {
        var prev = fab.style.transition;
        fab.style.transition = 'none';
        fab.style.transform = 'translate3d(' + Math.round(fabState.x) + 'px,' + Math.round(fabState.y) + 'px,0)';
        fab.offsetHeight;
        fab.style.transition = prev;
      } else {
        fab.style.transform = 'translate3d(' + Math.round(fabState.x) + 'px,' + Math.round(fabState.y) + 'px,0)';
      }
      fab.setAttribute('data-side', fabState.side);
      fab.classList.toggle('is-sleeping', !fabState.awake);
    }

    function clampAndPositionFab(animate) {
      var b = getFabBounds(fabState.awake);
      if (!fabState.initialized) {
        fabState.initialized = true;
        // 默认停留在屏幕右侧边缘、垂直居中偏上一点的位置（约视口高度 48% 处），
        // 这里是页面主要内容的空白带，用户一眼就能找到，也不遮挡顶部的标题和焦点轮播。
        if (!fabState.y) fabState.y = Math.round(b.height * FAB_DEFAULT_Y_RATIO);
      }
      fabState.y = Math.max(b.minY, Math.min(b.maxY, fabState.y));
      fabState.x = fabState.side === 'left' ? b.minX : b.maxX;
      applyFabVisual(animate);
    }

    function scheduleIdleSleep() {
      clearTimeout(idleTimer);
      if (state !== 'collapsed') return;
      idleTimer = setTimeout(function () {
        if (state !== 'collapsed') return;
        clearTimeout(wakeAnimTimer);
        fab.classList.remove('is-waking');
        fabState.awake = false;
        clampAndPositionFab(true);
      }, IDLE_SLEEP_MS);
    }

    function wakeFab(restartTimer) {
      clearTimeout(idleTimer);
      if (!fabState.awake) {
        fabState.awake = true;
        clampAndPositionFab(true);
        fab.classList.remove('is-waking');
        fab.offsetWidth;
        fab.classList.add('is-waking');
        clearTimeout(wakeAnimTimer);
        wakeAnimTimer = setTimeout(function () {
          fab.classList.remove('is-waking');
        }, 440);
      }
      if (restartTimer) scheduleIdleSleep();
    }

    clampAndPositionFab(false);
    scheduleIdleSleep();

    // 悬浮球拖拽 + 点击判断
    var fabDrag = null;
    fab.addEventListener('pointerenter', function (e) {
      if (e.pointerType === 'mouse' && state === 'collapsed') wakeFab(false);
    });
    fab.addEventListener('pointerleave', function (e) {
      if (e.pointerType === 'mouse' && state === 'collapsed' && !fabDrag) scheduleIdleSleep();
    });

    fab.addEventListener('pointerdown', function (e) {
      if (e.button !== 0 && e.pointerType === 'mouse') return;
      if (state !== 'collapsed') return;
      wakeFab(false);
      var b = getFabBounds(true);
      fabDrag = {
        id: e.pointerId,
        startX: e.clientX,
        startY: e.clientY,
        origX: fabState.x,
        origY: fabState.y,
        moved: false,
        bounds: b
      };
      try { fab.setPointerCapture(e.pointerId); } catch (err) {}
    });

    fab.addEventListener('pointermove', function (e) {
      if (!fabDrag || e.pointerId !== fabDrag.id) return;
      var dx = e.clientX - fabDrag.startX;
      var dy = e.clientY - fabDrag.startY;
      if (!fabDrag.moved && (Math.abs(dx) > 6 || Math.abs(dy) > 6)) {
        fabDrag.moved = true;
        fab.classList.add('is-dragging');
      }
      if (!fabDrag.moved) return;
      var b = fabDrag.bounds;
      fabState.x = Math.max(0, Math.min(b.width - FAB_SIZE, fabDrag.origX + dx));
      fabState.y = Math.max(b.minY, Math.min(b.maxY, fabDrag.origY + dy));
      applyFabVisual(false);
    });

    function finishFabDrag(e) {
      if (!fabDrag || (e && e.pointerId !== undefined && e.pointerId !== fabDrag.id)) return;
      var info = fabDrag;
      fabDrag = null;
      fab.classList.remove('is-dragging');
      try {
        if (fab.hasPointerCapture(info.id)) fab.releasePointerCapture(info.id);
      } catch (err) {}

      if (info.moved) {
        var b = getFabBounds(true);
        fabState.side = (fabState.x + FAB_SIZE / 2) < (b.width / 2) ? 'left' : 'right';
        // 用户手动拖过：记住这个位置，后续刷新不再回到默认位置
        fabState.userMoved = true;
        clampAndPositionFab(true);
        saveState();
        scheduleIdleSleep();
      } else {
        openFromFab();
      }
    }

    fab.addEventListener('pointerup', finishFabDrag);
    fab.addEventListener('pointercancel', finishFabDrag);

    // ==== 对话窗高度计算 & 自动滚底 ====
    // 拖拽尺寸按档位固定：50%-60% / 60%-70% / 70%-80% / 80%-90%（每档取该区间中值）
    var SHEET_TIER_RATIOS = [0.55, 0.65, 0.75, 0.85];
    var SHEET_TIER_LABELS = ['50%-60%', '60%-70%', '70%-80%', '80%-90%'];

    function getSheetHeights() {
      var m = getViewportMetrics();
      var topOffset = parseFloat(getComputedStyle(sheet).top) || 10;
      var compRect = composerWrap.getBoundingClientRect();
      var compHeight = compRect.height || 54;
      var compBottom = state === 'input' ? 10 : 14;
      var maxAboveComposer = Math.max(180, Math.round(m.height - topOffset - compHeight - compBottom - 10));

      // 各档高度：按视口比例取整，再受「输入栏上方可用高度」限制；
      // 若视口过矮导致相邻档位被压到一起，强制保持单调递增，保证四档都能区分
      var tiers = SHEET_TIER_RATIOS.map(function (ratio) {
        return Math.min(maxAboveComposer, Math.max(150, Math.round(m.height * ratio)));
      });
      for (var i = 1; i < tiers.length; i++) {
        tiers[i] = Math.max(tiers[i], tiers[i - 1] + 24);
      }
      // 最后一档不得超过可用高度上限
      for (var j = tiers.length - 1; j >= 0; j--) {
        tiers[j] = Math.min(tiers[j], Math.max(150, maxAboveComposer - (tiers.length - 1 - j) * 24));
      }
      for (var k = 1; k < tiers.length; k++) {
        tiers[k] = Math.max(tiers[k], tiers[k - 1] + 24);
      }
      return { tiers: tiers, maxAboveComposer: maxAboveComposer };
    }

    // 按目标像素高度取最近的档位
    function snapTierForHeight(pxHeight) {
      var tiers = getSheetHeights().tiers;
      var best = 0;
      var bestDist = Infinity;
      for (var i = 0; i < tiers.length; i++) {
        var d = Math.abs(tiers[i] - pxHeight);
        if (d < bestDist) { bestDist = d; best = i; }
      }
      return best;
    }

    // 拖动过程中显示当前命中的档位（如「60%-70%」），松手吸附到该档
    function applySheetTierHint(tier) {
      if (tier === sheetTier) return;
      sheetTier = tier;
      sheet.setAttribute('data-tier', String(tier));
      if (tierHintEl) {
        tierHintEl.textContent = SHEET_TIER_LABELS[tier] || '';
        tierHintEl.classList.add('is-visible');
      }
    }

    function hideSheetTierHint() {
      if (tierHintEl) tierHintEl.classList.remove('is-visible');
    }

    function updateSheetHeight() {
      if (state !== 'reading') return;
      var h = getSheetHeights();
      sheetTier = Math.max(0, Math.min(h.tiers.length - 1, sheetTier));
      var target = h.tiers[sheetTier];
      var prevTier = sheet.getAttribute('data-tier');
      sheet.style.height = target + 'px';
      sheet.setAttribute('data-tier', String(sheetTier));
      // 吸附到新档位后播放一次抓手高光，让“固定档位”可感知
      if (prevTier !== String(sheetTier)) {
        sheet.classList.remove('is-tier-snapping');
        void sheet.offsetWidth;
        sheet.classList.add('is-tier-snapping');
        clearTimeout(tierSnapTimer);
        tierSnapTimer = setTimeout(function () {
          sheet.classList.remove('is-tier-snapping');
        }, 300);
      }
    }

    function scrollMessagesToBottom(instant) {
      if (userScrolledUp) return;
      requestAnimationFrame(function () {
        messagesEl.scrollTo({
          top: messagesEl.scrollHeight,
          behavior: instant ? 'instant' : 'smooth'
        });
      });
    }

    messagesEl.addEventListener('scroll', function () {
      var dist = messagesEl.scrollHeight - messagesEl.scrollTop - messagesEl.clientHeight;
      userScrolledUp = dist > 36;
    }, { passive: true });

    // ==== 消息渲染 ====
    function createMessageNode(msg) {
      var row = document.createElement('div');
      row.className = 'ks-ai-msg ks-ai-msg--' + (msg.role === 'user' ? 'user' : 'bot');

      var avatar = document.createElement('div');
      avatar.className = 'ks-ai-avatar';
      var img = document.createElement('img');
      img.src = msg.role === 'user' ? ASSET_USER : ASSET_ACTIVE;
      img.alt = msg.role === 'user' ? '我' : '小知';
      img.draggable = false;
      avatar.appendChild(img);

      var bubble = document.createElement('div');
      bubble.className = 'ks-ai-bubble';
      if (msg.pending) {
        bubble.innerHTML = '<span class="ks-ai-typing" aria-label="正在思考"><i></i><i></i><i></i></span>';
      } else {
        bubble.textContent = msg.text;
        if (msg.streaming) bubble.classList.add('is-streaming');
      }

      row.appendChild(avatar);
      row.appendChild(bubble);
      msg._bubble = bubble;
      return row;
    }

    function renderAllMessages() {
      messagesEl.innerHTML = '';
      messages.forEach(function (m) {
        messagesEl.appendChild(createMessageNode(m));
      });
      userScrolledUp = false;
      scrollMessagesToBottom(true);
    }

    renderAllMessages();

    // ==== 状态机切换 ====
    function setUIState(nextState) {
      state = nextState;

      root.classList.remove('is-open', 'is-input', 'is-reading');
      if (nextState !== 'collapsed') {
        root.classList.add('is-open', 'is-' + nextState);
      }

      var isOpen = nextState !== 'collapsed';
      var showSheet = nextState === 'reading';
      var showComposer = isOpen;

      fab.classList.toggle('is-hidden', isOpen);
      fab.setAttribute('aria-hidden', String(isOpen));

      backdrop.setAttribute('aria-hidden', String(!isOpen));

      sheet.classList.toggle('is-visible', showSheet);
      sheet.setAttribute('aria-hidden', String(!showSheet));

      composerWrap.classList.toggle('is-visible', showComposer);
      composerWrap.setAttribute('aria-hidden', String(!showComposer));

      updateScrollLock(isOpen);
      notifyShell(isOpen);

      if (!isOpen) {
        setPromptsOpen(false);
        scheduleLayoutBlankHint();
        sheetTier = 1;
        sheet.style.removeProperty('height');
        stopRecording(true);
        stopSpeak();
        wakeFab(true);
      } else {
        clearTimeout(idleTimer);
        // 淡出途中被重新打开：取消淡出，避免随后被自动收起
        clearSheetFade();
        // 问题提示默认显示：刚打开且还没有对话时先把快捷问题展开，点左下角 ✦ 即可隐藏
        if (nextState === 'input') {
          setPromptsOpen(true);
        }
        if (showSheet) {
          updateSheetHeight();
          scrollMessagesToBottom(false);
        }
        updateVoiceBarState();
        scheduleLayoutBlankHint();
      }
    }

    function openFromFab() {
      if (messages.length > 0) {
        sheetTier = 1;
        setUIState('reading');
      } else {
        setUIState('input');
      }
    }

    // ==== 语音长条按钮状态 ====
    function updateVoiceBarState() {
      voiceBtn.classList.toggle('is-recording', isRecording);
      voiceBtn.classList.toggle('is-cancel-armed', isRecording && isCancelArmed);
      voiceBtn.classList.toggle('is-recognizing', isRecognizing);
      voiceBtn.setAttribute('aria-pressed', String(isRecording));
      voiceBtn.disabled = isGenerating || isRecognizing;
      stopBtn.hidden = !isGenerating;

      var label = '按住说话，问问小知';
      if (isGenerating) {
        label = '小知正在回答…';
      } else if (isRecognizing) {
        label = '正在听懂你的话…';
      } else if (isRecording && isCancelArmed) {
        label = '松开取消发送';
      } else if (isRecording) {
        label = '松开结束，滑到空白处取消';
      }
      voiceLabelEl.textContent = label;
      voiceBtn.setAttribute('aria-label', label);
    }

    if (typeof ResizeObserver !== 'undefined') {
      new ResizeObserver(function () {
        if (state === 'reading') updateSheetHeight();
      }).observe(composerWrap);
    }

    // ==== 背景遮罩点击 & ESC 规则 ====
    // 点击悬浮球后，浏览器会在 pointerup 之后补发一次 click。此时助手已打开、
    // 悬浮球已隐藏且遮罩刚被激活，这次合成 click 会重新命中遮罩，
    // 把刚打开的助手立刻又关掉（手机上表现为「点机器人没反应」）。
    // 判定：只有先在遮罩自身按下过，这次 click 才算真正的「点遮罩关闭」。
    var backdropPressed = false;
    var backdropPressedAt = 0;

    function markBackdropPressed() {
      backdropPressed = true;
      backdropPressedAt = performance.now();
    }

    backdrop.addEventListener('pointerdown', markBackdropPressed, true);
    backdrop.addEventListener('touchstart', markBackdropPressed, { capture: true, passive: true });

    backdrop.addEventListener('click', function (e) {
      var fresh = backdropPressed && (performance.now() - backdropPressedAt) < 1000;
      backdropPressed = false;
      if (!fresh) {
        // 悬浮球打开助手后补发的合成 click（或落在遮罩上的非本意点击）：不放行关闭
        e.preventDefault();
        e.stopPropagation();
        return;
      }
      setPromptsOpen(false);
      if (state === 'reading' || state === 'input') {
        setUIState('collapsed');
      }
    });

    backdrop.addEventListener('touchmove', function (e) {
      e.preventDefault();
    }, { passive: false });

    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape' || state === 'collapsed') return;
      setUIState('collapsed');
    });

    // ==== 顶部对话窗操作：新对话 / 收起 / 抓手条拖拽 ====
    resetBtn.addEventListener('click', function () {
      stopRecording(true);
      stopGeneration(false);
      var oldSid = sessionId;
      sessionId = null;
      messages = [];
      saveState();
      renderAllMessages();
      sheetTier = 1;
      setPromptsOpen(false);
      if (oldSid && global.KidSparkAPI && global.KidSparkAPI.resetAssistantSession) {
        global.KidSparkAPI.resetAssistantSession(oldSid).catch(function () {});
      }
      setUIState('input');
      showToast('已开启新对话');
    });

    collapseBtn.addEventListener('click', function () {
      setUIState('collapsed');
    });

    // 上拉消失阈值：只有把对话窗上拉到「屏幕上部 20% 区域」才收起（不再一上拉就消失）
    var SHEET_DISMISS_TOP_RATIO = 0.2;
    var SHEET_DRAG_MIN_H = 56;
    var sheetFadeTimer = null;
    var cancelSheetFade = null;
    var tierSnapTimer = null;

    function getSheetDismissLine() {
      // 以助手根容器（等价于当前可见屏幕区域）为基准，取「屏幕上部 20%」分界线
      // 与 sheet.getBoundingClientRect() 使用同一坐标系，确保顶部阈值准确
      var rect = root.getBoundingClientRect();
      var h = rect.height || getViewportMetrics().height || 0;
      return rect.top + h * SHEET_DISMISS_TOP_RATIO;
    }

    // 拖动过程中的实时渐隐
    function applySheetDragFade(opacity) {
      sheet.style.opacity = opacity >= 0.999 ? '' : String(Math.max(0.06, opacity));
    }

    function clearSheetFade() {
      clearTimeout(sheetFadeTimer);
      sheetFadeTimer = null;
      if (typeof cancelSheetFade === 'function') {
        var cancel = cancelSheetFade;
        cancelSheetFade = null;
        cancel();
      }
      sheet.classList.remove('is-dismissing');
      sheet.style.removeProperty('opacity');
      sheet.style.removeProperty('--ks-ai-fade-from');
    }

    // 渐变消失：对话窗淡出后再真正收起
    function dismissSheetWithFade() {
      if (state !== 'reading') {
        setUIState('collapsed');
        return;
      }
      var fromOpacity = 1;
      try {
        var computed = parseFloat(getComputedStyle(sheet).opacity);
        if (isFinite(computed)) fromOpacity = Math.max(0, Math.min(1, computed));
      } catch (err) {}

      clearTimeout(sheetFadeTimer);
      sheet.classList.remove('is-resizing');
      sheet.style.removeProperty('opacity');
      sheet.style.setProperty('--ks-ai-fade-from', String(fromOpacity));
      sheet.classList.add('is-dismissing');

      var finished = false;
      var finish = function () {
        if (finished) return;
        finished = true;
        cancelSheetFade = null;
        clearTimeout(sheetFadeTimer);
        sheetFadeTimer = null;
        sheet.removeEventListener('animationend', onAnimEnd);
        sheet.classList.remove('is-dismissing');
        sheet.style.removeProperty('opacity');
        sheet.style.removeProperty('--ks-ai-fade-from');
        sheet.style.removeProperty('height'); // 清掉拖动残留高度，下次打开按档位重新计算
        setUIState('collapsed');
      };
      var onAnimEnd = function (ev) {
        // 只认对话窗自身的淡出动画，忽略内部消息气泡等冒泡上来的动画
        if (!ev || ev.target !== sheet) return;
        if (ev.animationName && String(ev.animationName).indexOf('ksAiSheetFade') === -1) return;
        finish();
      };
      sheet.addEventListener('animationend', onAnimEnd);

      // 淡出途中若重新打开对话窗，立即取消淡出与随之而来的自动收起
      cancelSheetFade = function () {
        if (finished) return;
        finished = true;
        clearTimeout(sheetFadeTimer);
        sheetFadeTimer = null;
        sheet.removeEventListener('animationend', onAnimEnd);
      };
      // 兜底：动画被降级（prefers-reduced-motion）时也能正常收起
      sheetFadeTimer = setTimeout(finish, 380);
    }

    var handleDrag = null;
    handleEl.addEventListener('pointerdown', function (e) {
      if (e.button !== 0 && e.pointerType === 'mouse') return;
      if (state !== 'reading') return;
      var rect = sheet.getBoundingClientRect();
      handleDrag = {
        id: e.pointerId,
        startY: e.clientY,
        startH: rect.height,
        sheetTop: rect.top,
        dismissLine: getSheetDismissLine(),
        startTime: performance.now(),
        moved: false,
        dismissArmed: false,
        heights: getSheetHeights()
      };
      clearSheetFade();
      sheet.classList.add('is-resizing');
      if (tierHintEl) {
        tierHintEl.textContent = SHEET_TIER_LABELS[sheetTier] || '';
      }
      try { handleEl.setPointerCapture(e.pointerId); } catch (err) {}
    });

    handleEl.addEventListener('pointermove', function (e) {
      if (!handleDrag || e.pointerId !== handleDrag.id) return;
      var dy = e.clientY - handleDrag.startY;
      if (Math.abs(dy) > 4) handleDrag.moved = true;
      if (!handleDrag.moved) return;

      var nextH = Math.max(SHEET_DRAG_MIN_H, Math.min(handleDrag.heights.maxAboveComposer, handleDrag.startH + dy));
      sheet.style.height = nextH + 'px';
      applySheetTierHint(snapTierForHeight(nextH));

      // 底边上移进入屏幕上部 20% 区域内才渐隐；未进入该区域时保持完全不透明
      var bottom = handleDrag.sheetTop + nextH;
      var lineY = handleDrag.dismissLine;
      var zone = Math.max(1, lineY - handleDrag.sheetTop);
      handleDrag.dismissArmed = bottom <= lineY;
      if (handleDrag.dismissArmed) {
        var span = Math.max(24, zone * 0.55);
        var p = Math.min(1, Math.max(0, (lineY - bottom) / span));
        applySheetDragFade(1 - p * 0.9);
      } else {
        applySheetDragFade(1);
      }
    });

    function finishHandleDrag(e) {
      if (!handleDrag || (e && e.pointerId !== undefined && e.pointerId !== handleDrag.id)) return;
      var info = handleDrag;
      handleDrag = null;
      sheet.classList.remove('is-resizing');
      hideSheetTierHint();
      try {
        if (handleEl.hasPointerCapture(info.id)) handleEl.releasePointerCapture(info.id);
      } catch (err) {}

      var dy = (e && typeof e.clientY === 'number') ? (e.clientY - info.startY) : 0;
      var dt = Math.max(16, performance.now() - info.startTime);
      var velocity = dy / dt; // px/ms，向上为负，向下为正
      var bottomNow = info.sheetTop + sheet.getBoundingClientRect().height;

      // 只有上拉到屏幕上部 20% 区域（或拖动已越过该分界线）才触发渐变消失
      if (info.dismissArmed && (bottomNow <= info.dismissLine || velocity < -0.6)) {
        dismissSheetWithFade();
        return;
      }

      if (!info.moved) {
        // 轻点抓手：在四档之间循环上调，到顶后回到最低档
        clearSheetFade();
        var tierCount = info.heights.tiers.length;
        sheetTier = (sheetTier + 1) % tierCount;
        updateSheetHeight();
        return;
      }

      clearSheetFade();
      // 松手后吸附到当前拖动高度最近的档位（50%-60% / 60%-70% / 70%-80% / 80%-90%）
      sheetTier = snapTierForHeight(sheet.getBoundingClientRect().height);
      updateSheetHeight();
    }

    handleEl.addEventListener('pointerup', finishHandleDrag);
    handleEl.addEventListener('pointercancel', function (e) {
      if (!handleDrag || e.pointerId !== handleDrag.id) return;
      var info = handleDrag;
      handleDrag = null;
      sheet.classList.remove('is-resizing');
      hideSheetTierHint();
      clearSheetFade();
      updateSheetHeight();
      try {
        if (handleEl.hasPointerCapture(info.id)) handleEl.releasePointerCapture(info.id);
      } catch (err) {}
    });

    // ==== 快捷提问 & 按住说话语音输入 ====
    // 点击左下角 ✦ 按钮：问题提示（快捷问题）收起或展开，同时重算空白区提示位置
    promptsBtn.addEventListener('click', function () {
      setPromptsOpen(!promptsOpen);
      scheduleLayoutBlankHint();
    });

    function stopRecording(silent) {
      recordToken++;
      isHolding = false;
      isRecording = false;
      isCancelArmed = false;
      isRecognizing = false;
      activePointerId = null;
      if (speechRec) {
        try {
          if (typeof speechRec.abort === 'function') speechRec.abort();
          else speechRec.stop();
        } catch (e) {}
        speechRec = null;
      }
      if (recorder) {
        var rec = recorder;
        recorder = null;
        if (silent) {
          try {
            var p = rec.stop();
            if (p && p.catch) p.catch(function () {});
          } catch (e) {}
        }
      }
      updateVoiceBarState();
    }

    function startVoiceHold() {
      if (isGenerating || isRecognizing || isHolding) return;
      isHolding = true;
      isCancelArmed = false;
      recordStartAt = performance.now();
      var token = ++recordToken;

      if (global.KidSparkVoice && global.KidSparkVoice.stop) {
        try { global.KidSparkVoice.stop(); } catch (e) {}
      }

      isRecording = true;
      updateVoiceBarState();

      if (global.KidSparkVoice && global.KidSparkVoice.createRecorder) {
        var rec = global.KidSparkVoice.createRecorder();
        recorder = rec;
        rec.start().then(function () {
          if (token !== recordToken || !isHolding) {
            if (recorder === rec) recorder = null;
            try {
              var p = rec.stop();
              if (p && p.catch) p.catch(function () {});
            } catch (e) {}
            return;
          }
          if (!isCancelArmed) showToast('正在听你说，松开结束，滑到空白处取消');
        }).catch(function () {
          if (recorder === rec) recorder = null;
          if (token !== recordToken || !isHolding) {
            isRecording = false;
            isCancelArmed = false;
            updateVoiceBarState();
            return;
          }
          tryWebSpeechFallback(token);
        });
      } else {
        tryWebSpeechFallback(token);
      }
    }

    function endVoiceHold(cancelled) {
      if (!isHolding) return;
      if (cancelled || isCancelArmed) {
        stopRecording(true);
        showToast('已取消语音输入');
        return;
      }
      isHolding = false;
      isCancelArmed = false;
      var heldMs = performance.now() - recordStartAt;
      var token = recordToken;

      if (heldMs < 280) {
        stopRecording(true);
        showToast('按住按钮再说话哦，松开就会发给小知～');
        return;
      }

      isRecording = false;

      if (speechRec) {
        var sr = speechRec;
        isRecognizing = true;
        updateVoiceBarState();
        try {
          sr.stop();
        } catch (e) {
          isRecognizing = false;
          speechRec = null;
          updateVoiceBarState();
        }
        return;
      }

      if (recorder) {
        var rec = recorder;
        recorder = null;
        isRecognizing = true;
        updateVoiceBarState();
        showToast('正在识别语音…');
        rec.stop().then(function (text) {
          if (token !== recordToken) return;
          isRecognizing = false;
          updateVoiceBarState();
          var cleaned = String(text || '').trim();
          if (cleaned) {
            submitQuery(cleaned);
          } else {
            showToast('没有听清呢，按住按钮再说一次吧');
          }
        }).catch(function () {
          if (token !== recordToken) return;
          isRecognizing = false;
          updateVoiceBarState();
          showToast('语音识别没成功，按住按钮再试一次吧');
        });
        return;
      }

      recordToken++;
      updateVoiceBarState();
    }

    function tryWebSpeechFallback(token) {
      var SR = global.SpeechRecognition || global.webkitSpeechRecognition;
      if (!SR) {
        isHolding = false;
        isRecording = false;
        isCancelArmed = false;
        updateVoiceBarState();
        showToast('当前浏览器不支持录音，可以点左下角 ✦ 快捷提问哦～');
        return;
      }
      var gotResult = false;
      var hadError = false;
      try {
        speechRec = new SR();
        speechRec.lang = 'zh-CN';
        speechRec.interimResults = false;
        speechRec.onresult = function (evt) {
          if (token !== recordToken) return;
          var txt = evt.results && evt.results[0] && evt.results[0][0] ? evt.results[0][0].transcript : '';
          var cleaned = String(txt || '').trim();
          if (cleaned) {
            gotResult = true;
            isRecognizing = false;
            isRecording = false;
            isCancelArmed = false;
            isHolding = false;
            speechRec = null;
            updateVoiceBarState();
            submitQuery(cleaned);
          }
        };
        speechRec.onerror = function () {
          if (token !== recordToken) return;
          hadError = true;
          isHolding = false;
          isRecording = false;
          isCancelArmed = false;
          isRecognizing = false;
          speechRec = null;
          updateVoiceBarState();
          showToast('没能开启麦克风，请允许麦克风权限或点 ✦ 快捷提问哦');
        };
        speechRec.onend = function () {
          if (token !== recordToken) return;
          var wasActive = isRecording || isRecognizing;
          isHolding = false;
          isRecording = false;
          isCancelArmed = false;
          isRecognizing = false;
          speechRec = null;
          updateVoiceBarState();
          if (wasActive && !gotResult && !hadError) {
            showToast('没有听清呢，按住按钮再说一次吧');
          }
        };
        speechRec.start();
        isRecording = true;
        updateVoiceBarState();
        if (!isCancelArmed) showToast('正在听你说，松开结束，滑到空白处取消');
      } catch (e) {
        isHolding = false;
        isRecording = false;
        isCancelArmed = false;
        isRecognizing = false;
        speechRec = null;
        updateVoiceBarState();
        showToast('没能开启麦克风，请允许麦克风权限或点 ✦ 快捷提问哦');
      }
    }

    function isPointerInCancelZone(clientX, clientY) {
      var rect = voiceBtn.getBoundingClientRect();
      return (
        clientY < rect.top - 14 ||
        clientY > rect.bottom + 18 ||
        clientX < rect.left - 18 ||
        clientX > rect.right + 18
      );
    }

    voiceBtn.addEventListener('pointerdown', function (e) {
      if (e.button !== 0 && e.pointerType === 'mouse') return;
      e.preventDefault();
      activePointerId = e.pointerId;
      try { voiceBtn.setPointerCapture(e.pointerId); } catch (err) {}
      startVoiceHold();
    });

    voiceBtn.addEventListener('pointermove', function (e) {
      if (!isHolding || (activePointerId !== null && e.pointerId !== activePointerId)) return;
      var nextCancel = isPointerInCancelZone(e.clientX, e.clientY);
      if (nextCancel !== isCancelArmed) {
        isCancelArmed = nextCancel;
        updateVoiceBarState();
      }
    });

    function finishVoicePointer(e, forceCancel) {
      if (activePointerId !== null && e && e.pointerId !== undefined && e.pointerId !== activePointerId) return;
      if (e && e.pointerId !== undefined) {
        try {
          if (voiceBtn.hasPointerCapture(e.pointerId)) voiceBtn.releasePointerCapture(e.pointerId);
        } catch (err) {}
      }
      activePointerId = null;
      var cancelOnRelease = !!forceCancel || isCancelArmed ||
        (e && typeof e.clientX === 'number' && typeof e.clientY === 'number' && isPointerInCancelZone(e.clientX, e.clientY));
      endVoiceHold(cancelOnRelease);
    }

    voiceBtn.addEventListener('pointerup', function (e) {
      finishVoicePointer(e, false);
    });
    voiceBtn.addEventListener('pointercancel', function (e) {
      finishVoicePointer(e, true);
    });
    voiceBtn.addEventListener('contextmenu', function (e) {
      e.preventDefault();
    });
    voiceBtn.addEventListener('keydown', function (e) {
      if ((e.key === ' ' || e.key === 'Enter') && !e.repeat) {
        e.preventDefault();
        startVoiceHold();
      }
    });
    voiceBtn.addEventListener('keyup', function (e) {
      if (e.key === ' ' || e.key === 'Enter') {
        e.preventDefault();
        endVoiceHold(false);
      }
    });

    // ==== 发送消息 & 流式响应（支持本地上下文兜底流式） ====
    function buildLocalFallbackReply(query) {
      var ctx = getPageContext();
      var q = query.trim();
      var headlines = (ctx.headlines || []).map(function (h) { return h.title; }).filter(Boolean);
      if (ctx.activeStory && ctx.activeStory.title) {
        return '关于《' + ctx.activeStory.title + '》，' +
          (ctx.activeStory.text ? ctx.activeStory.text.slice(0, 120) : '这是一个特别值得探索的科学小故事！') +
          ' 如果你想知道里面的小原理，还可以继续问我哦！';
      }
      if (headlines.length && /新闻|今天|讲讲|什么|为什么|怎么/.test(q)) {
        return '小知看到你正在逛「' + (ctx.category || '知天下') + '」栏目！今天有很多有趣的新鲜事，比如《' +
          headlines[0] + '》' + (headlines[1] ? '和《' + headlines[1] + '》' : '') +
          '。点开你感兴趣的那一张卡片，或者告诉我你最想了解哪一个，我用更好懂的话讲给你听！';
      }
      return '这是一个超棒的问题！关于「' + q.slice(0, 24) +
        '」，你可以把它想象成生活里的小魔法：科学家们先仔细观察大自然的规律，再一步步动手做实验验证。你还想了解它哪一部分的小秘密呀？';
    }

    function stopGeneration(markCancelled) {
      stopSpeak();
      if (activeStream) {
        try { activeStream.abort(); } catch (e) {}
        activeStream = null;
      }
      if (localTimer) {
        clearInterval(localTimer);
        localTimer = null;
      }
      if (!isGenerating) return;
      isGenerating = false;
      var last = messages[messages.length - 1];
      if (last && last.role === 'bot') {
        last.pending = false;
        last.streaming = false;
        if (last._bubble) {
          last._bubble.classList.remove('is-streaming');
          if (!last.text && markCancelled) {
            last.text = '（已停止回答）';
            last._bubble.textContent = last.text;
          }
        }
      }
      saveState();
      updateVoiceBarState();
    }

    function streamLocalFallback(botMsg, fullText) {
      var idx = 0;
      botMsg.pending = false;
      botMsg.streaming = true;
      botMsg.text = '';
      if (botMsg._bubble) {
        botMsg._bubble.textContent = '';
        botMsg._bubble.classList.add('is-streaming');
      }
      localTimer = setInterval(function () {
        if (!isGenerating) {
          clearInterval(localTimer);
          localTimer = null;
          return;
        }
        var step = Math.min(fullText.length, idx + 2);
        botMsg.text = fullText.slice(0, step);
        idx = step;
        if (botMsg._bubble) botMsg._bubble.textContent = botMsg.text;
        scrollMessagesToBottom(true);
        if (idx >= fullText.length) {
          clearInterval(localTimer);
          localTimer = null;
          isGenerating = false;
          botMsg.streaming = false;
          if (botMsg._bubble) botMsg._bubble.classList.remove('is-streaming');
          saveState();
          updateVoiceBarState();
          speakReply(fullText);
        }
      }, 28);
    }

    function submitQuery(rawText) {
      var text = String(rawText || '').trim();
      if (!text || isGenerating) return;

      setPromptsOpen(false);
      stopRecording(true);
      stopSpeak();

      var userMsg = { role: 'user', text: text };
      var botMsg = { role: 'bot', text: '', pending: true, streaming: false };
      messages.push(userMsg, botMsg);
      messagesEl.appendChild(createMessageNode(userMsg));
      messagesEl.appendChild(createMessageNode(botMsg));
      userScrolledUp = false;

      isGenerating = true;
      updateVoiceBarState();
      sheetTier = 1;
      setUIState('reading');
      scrollMessagesToBottom(true);

      var ctx = getPageContext();
      var gotDelta = false;

      if (global.KidSparkAPI && global.KidSparkAPI.assistantChatStream) {
        activeStream = global.KidSparkAPI.assistantChatStream({
          sessionId: sessionId,
          message: text,
          page: ctx.page || '知天下',
          context: ctx
        }, {
          onMeta: function (meta) {
            if (meta && meta.sessionId) sessionId = meta.sessionId;
          },
          onDelta: function (chunk) {
            if (!isGenerating) return;
            if (!gotDelta) {
              gotDelta = true;
              botMsg.pending = false;
              botMsg.streaming = true;
              if (botMsg._bubble) {
                botMsg._bubble.textContent = '';
                botMsg._bubble.classList.add('is-streaming');
              }
            }
            botMsg.text += chunk;
            if (botMsg._bubble) botMsg._bubble.textContent = botMsg.text;
            scrollMessagesToBottom(true);
          },
          onDone: function (donePayload) {
            activeStream = null;
            if (!isGenerating) return;
            if (donePayload && donePayload.sessionId) sessionId = donePayload.sessionId;
            if (!gotDelta && donePayload && donePayload.reply) {
              botMsg.pending = false;
              botMsg.text = donePayload.reply;
              if (botMsg._bubble) botMsg._bubble.textContent = botMsg.text;
            }
            if (!botMsg.text) {
              streamLocalFallback(botMsg, buildLocalFallbackReply(text));
              return;
            }
            isGenerating = false;
            botMsg.pending = false;
            botMsg.streaming = false;
            if (botMsg._bubble) botMsg._bubble.classList.remove('is-streaming');
            saveState();
            updateVoiceBarState();
            scrollMessagesToBottom(false);
            speakReply(botMsg.text);
          },
          onError: function () {
            activeStream = null;
            if (!isGenerating) return;
            if (gotDelta && botMsg.text) {
              isGenerating = false;
              botMsg.streaming = false;
              if (botMsg._bubble) botMsg._bubble.classList.remove('is-streaming');
              saveState();
              updateVoiceBarState();
            } else {
              streamLocalFallback(botMsg, buildLocalFallbackReply(text));
            }
          }
        });
      } else {
        streamLocalFallback(botMsg, buildLocalFallbackReply(text));
      }
    }

    stopBtn.addEventListener('click', function () {
      if (isGenerating) stopGeneration(true);
    });

    updateVoiceBarState();

    // ==== 视口、窗口变化、SPA 页面切换联动 ====
    if (global.visualViewport) {
      global.visualViewport.addEventListener('resize', syncVisualViewport);
      global.visualViewport.addEventListener('scroll', syncVisualViewport);
    }
    global.addEventListener('resize', syncVisualViewport);

    global.addEventListener('message', function (e) {
      var d = e && e.data;
      if (d && d.type === 'kidspark:deactivated' && state !== 'collapsed') {
        setUIState('collapsed');
      }
    });

    global.KidSparkAssistant = {
      open: openFromFab,
      collapse: function () { setUIState('collapsed'); },
      getState: function () { return state; }
    };
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initAssistant);
  } else {
    initAssistant();
  }
})(window);

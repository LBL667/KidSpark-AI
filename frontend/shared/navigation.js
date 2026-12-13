/* ============================================================
 * 共享底部导航 · iOS 26 液态玻璃（Liquid Glass）Dock
 * ------------------------------------------------------------
 * 纯 HTML + CSS + JS，零第三方依赖。
 *
 * 用法：页面里放 <nav data-shared-nav="当前栏目名"></nav>
 *      引入本文件（会自动构建 DOM），再引入 navigation.css。
 *
 * 三种运行模式（与原实现保持一致）：
 *   1. 嵌入模式 —— 被 KidSpark SPA 外壳以 iframe 承载时，
 *      页内导航隐藏占位，点击转发给父窗口
 *   2. 外壳模式 —— 自身就是 SPA 外壳（含 #spa-root）时，
 *      提供 window.KidSparkNav.setActive(name)
 *   3. 独立模式 —— 直接打开某个模块页时，走 fade-through 页面过渡
 *
 * 视觉：双层图标 + 胶囊动态裁切
 *   · 底层 .track    永久未选中色（可交互）
 *   · 顶层 .hi-layer 永久高亮色（按胶囊实时 clip-path 裁切，不可交互）
 *   静止时之所以看到高亮，唯一原因是胶囊正好停在该图标上方。
 *
 * 手感：弹簧物理 + 挤压拉伸 + iOS 橡皮筋边界
 * ============================================================ */
(function () {
  'use strict';

  var scriptSrc = (document.currentScript && document.currentScript.src) || location.href;

  var ROUTES = {
    '知天下': new URL('../modules/news/index.html', scriptSrc).href,
    '诗意园': new URL('../modules/poetry/index.html', scriptSrc).href,
    '小数岛': new URL('../modules/math/index.html', scriptSrc).href,
    'Wonder ABC': new URL('../modules/abc/index.html', scriptSrc).href,
    '我的': new URL('../modules/profile/index.html', scriptSrc).href
  };

  var ICONS = {
    '知天下': '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c-3 3.2-3.8 6.3-3.8 9s.8 5.8 3.8 9M12 3c3.2 3.2 3.8 6.3 3.8 9s-.8 5.8-3.8 9"/></svg>',
    '诗意园': '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20c4-6 8-9 15-14M6 16C5 10 10 5 20 3c0 9-3 14-10 14M4 20l4-4"/></svg>',
    '小数岛': '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="2.5" width="16" height="19" rx="1.5"/><path d="M4 8.5h16M4 15h16M12 8.5v13"/></svg>',
    'Wonder ABC': '<svg viewBox="0 0 30 24" aria-hidden="true"><text x="10" y="10" font-size="12" font-weight="900" font-family="Arial">B</text><text x="2" y="22" font-size="13" font-weight="900" font-family="Arial">A</text><text x="17" y="22" font-size="13" font-weight="900" font-family="Arial">C</text></svg>',
    '我的': '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="7" r="4"/><path d="M3.5 21c.3-4.4 3.6-7 8.5-7s8.2 2.6 8.5 7z"/></svg>'
  };

  var TAB_ORDER = ['知天下', '诗意园', '小数岛', 'Wonder ABC', '我的'];
  // Wonder ABC 字样更长，给它更大的弹性分配
  var TAB_GROW = { 'Wonder ABC': 1.3 };

  var reduced = function () {
    return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  };

  /* ============================================================
   *  物理参数（集中在此，方便微调手感）
   * ============================================================ */
  var PHYS = {
    FOLLOW_STIFFNESS: 620,   // 跟手刚度：↑ 跟得更紧、更"硬"
    FOLLOW_DAMPING:   34,    // 跟手阻尼：↑ 更粘、更少晃动

    SNAP_STIFFNESS:   340,   // 吸附刚度
    SNAP_DAMPING:     24,    // 吸附阻尼：↓ 到位过冲更明显（果冻回弹）

    WIDTH_STIFFNESS:  420,   // 宽度弹簧刚度
    WIDTH_DAMPING:    30,

    MAX_STRETCH:      1.22,  // scaleX 上限
    MIN_STRETCH:      0.92,  // scaleX 下限
    STRETCH_MAX_VEL:  900,   // 速度归一化上限 px/s
    STRETCH_RATE:     14,    // 每秒逼近速率

    BOUND_STRETCH:    1.22,  // 顶住边界时的最大 scaleX
    SQUASH_SATURATION: 26,   // 被吃掉多少 px 后挤压满值

    PRESS_SCALE:      1.12,  // 按住整体放大
    PRESS_STIFFNESS:  520,
    PRESS_DAMPING:    30,

    MAX_PULL:         34,    // 阻尼后的中心位移上限 px
    PULL_SOFTNESS:    18,    // 软化特征长度：↓ 更快拉不动

    /* —— 外层 Dock 容器的越界液态畸变 ——
       越界阻尼量映射到整个 .poetry-nav：拉扯方向位移 + 横向拉长 + 纵向压扁。
       锚点始终落在拉扯方向的对侧（左拉锚右、右拉锚左；上拉锚下、下拉锚上），
       整层统一缩放，内部双层图标与高亮裁切随之一体形变，不会错位。 */
    DOCK_SHIFT_MAX:   8,     // 位移上限 px（左拉为负），取 6~10 的中值
    DOCK_STRETCH_MAX: 0.05,  // 横向拉长上限 → scaleX 1.05，取 1.04~1.06 的中值
    DOCK_SQUASH_MAX:  0.025, // 纵向压扁上限 → scaleY 0.975，取 1-0.02~0.03 的中值
    DOCK_PULL_SAT:    18,    // 阻尼越界量达到该值即形变满值 px
    DOCK_STIFFNESS:   360,   // 形变弹簧刚度（≈内部胶囊 SNAP 的节奏）
    DOCK_DAMPING:     18,    // 阻尼低于临界(≈37.9) → 归位带一次约 15% 的微弱余震

    /* —— 收敛：Dock 伸出视口的总量上限 ——
       Dock 本来就近满宽（手机上左右各只剩几 px），满幅形变会把玻璃拉出屏幕。
       这里按「到视口的剩余空间 + 该出血量」反推形变幅度，屏幕越窄形变越小，
       既不糊在屏幕外，也不会在窄屏上完全不动。 */
    DOCK_BLEED_MAX:   8,     // 允许伸出视口的最大 px

    /* —— 竖直方向拉扯（拖拽时上下拽胶囊）——
       胶囊只做水平移动，上下拽时由外层 Dock 轻微纵向拉伸、横向收窄，保持体积感。 */
    DOCK_V_STRETCH_MAX: 0.035, // scaleY 增大幅（上/下拽满值时）
    DOCK_V_SQUASH_MAX:  0.015, // scaleX 收窄幅（体积守恒）
    DOCK_V_SHIFT_MAX:   5,     // 竖直位移上限 px
    DOCK_V_PULL_SAT:    60,    // 竖直方向超出死区多少 px 达到满幅
    DOCK_V_DEAD:        8,     // 死区 px：横向拖拽时的手抖不会误触

    TAP_SLOP:         6,     // 横向位移 < 6px 且未长按 → 单击
    TAP_SLOP_V:       10,    // 纵向容差更宽：手指上下抖动仍算单击（纵向超容差才算拖拽）
    LONG_PRESS_MS:    180    // 按住超过 180ms → 浮起拖拽
  };

  /* ============================================================
   *  SVG 折射滤镜（全局只需一份，由脚本自动注入）
   *  feTurbulence 生成液面起伏，feDisplacementMap 制造透镜畸变，
   *  作用于 .dock-sheen 高光层，让玻璃边缘出现真实折射位移。
   * ============================================================ */
  function ensureRefractFilter() {
    if (document.getElementById('ks-lg-refract')) return;
    var svgNS = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('width', '0');
    svg.setAttribute('height', '0');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    svg.style.cssText = 'position:absolute;width:0;height:0;overflow:hidden';

    var filter = document.createElementNS(svgNS, 'filter');
    filter.setAttribute('id', 'ks-lg-refract');
    filter.setAttribute('x', '-20%');
    filter.setAttribute('y', '-60%');
    filter.setAttribute('width', '140%');
    filter.setAttribute('height', '220%');
    filter.setAttribute('color-interpolation-filters', 'sRGB');

    var turb = document.createElementNS(svgNS, 'feTurbulence');
    turb.setAttribute('type', 'fractalNoise');
    turb.setAttribute('baseFrequency', '0.010 0.020');
    turb.setAttribute('numOctaves', '2');
    turb.setAttribute('seed', '7');
    turb.setAttribute('result', 'noise');

    var disp = document.createElementNS(svgNS, 'feDisplacementMap');
    disp.setAttribute('in', 'SourceGraphic');
    disp.setAttribute('in2', 'noise');
    disp.setAttribute('scale', '12');
    disp.setAttribute('xChannelSelector', 'R');
    disp.setAttribute('yChannelSelector', 'G');

    filter.appendChild(turb);
    filter.appendChild(disp);
    svg.appendChild(filter);
    document.body.appendChild(svg);
  }

  /* ============================================================
   *  单个导航实例
   * ============================================================ */
  function createDock(nav, currentName) {
    var state = {
      index: Math.max(0, TAB_ORDER.indexOf(currentName)),
      pos: 0, vel: 0, target: 0,
      k: PHYS.SNAP_STIFFNESS, c: PHYS.SNAP_DAMPING,
      wpos: 56, wvel: 0, wtarget: 56,
      press: 1, pressVel: 0, pressTarget: 1,
      stretchX: 1, boundOvershoot: 0,
      // 外层 Dock 形变：dockScale ∈ [-1, 1]，正=向右拉扯，负=向左拉扯
      dockScale: 0, dockVel: 0, dockTarget: 0,
      // 竖直形变：dockV ∈ [-1, 1]，正=向下拽，负=向上拽
      dockV: 0, dockVVel: 0, dockVTarget: 0,
      dragging: false, drag: null, ready: false
    };

    var items = [];
    var trackSize = { w: 0, h: 0 };
    var trackOffset = { x: 0, y: 0 };
    var dom = {};

    /* Dock 在视口中的静止几何（measure 时在"无形变"状态下量取），
       用于把形变幅度收敛到不出屏。 */
    var dockGeom = null;

    /* 已写入 nav 的形变缓存：静止时避免每帧重复写 style。
       h/v 为 null 表示"缓存失效，下一帧必须重写"（量取几何前会清空）。 */
    var dockWritten = { h: null, v: null };

    /* 把水平/竖直形变合成一次性的 transform 写到外层 Dock。
       整层缩放天然保证：底层图标、高亮层 clip-path、玻璃胶囊、描边
       共享同一坐标系，变形过程中像素级对齐不会漂移。 */
    function writeDockDeform(h, v) {
      if (!isFinite(h)) h = 0;
      if (!isFinite(v)) v = 0;
      if (Math.abs(h) < 0.0005) h = 0;   // 浮点噪声归零 → 恢复静止样式
      if (Math.abs(v) < 0.0005) v = 0;
      if (h === dockWritten.h && v === dockWritten.v) return;
      dockWritten.h = h;
      dockWritten.v = v;

      if (h === 0 && v === 0) {
        nav.style.transform = '';
        nav.style.transformOrigin = '';
        return;
      }
      var mh = Math.abs(h);
      var mv = Math.abs(v);
      var tx = h * PHYS.DOCK_SHIFT_MAX;                          // 横向位移：朝拉扯方向
      var ty = v * PHYS.DOCK_V_SHIFT_MAX;                        // 竖直位移：朝拽动方向
      // 横向拉伸 × 竖直拉伸合并；竖直方向收窄/拉伸时横向反向补偿，保持体积感
      var sx = (1 + mh * PHYS.DOCK_STRETCH_MAX) * (1 - mv * PHYS.DOCK_V_SQUASH_MAX);
      var sy = (1 - mh * PHYS.DOCK_SQUASH_MAX) * (1 + mv * PHYS.DOCK_V_STRETCH_MAX);
      // 锚点落在拉扯方向的对侧：左拉锚右、右拉锚左；上拉锚下、下拉锚上
      var ox = h === 0 ? 'center' : (h < 0 ? 'right' : 'left');
      var oy = v === 0 ? 'center' : (v < 0 ? 'bottom' : 'top');
      nav.style.transformOrigin = ox + ' ' + oy;
      nav.style.transform =
        'translate3d(' + tx.toFixed(2) + 'px,' + ty.toFixed(2) + 'px,0) ' +
        'scale(' + sx.toFixed(4) + ',' + sy.toFixed(4) + ')';
    }

    /* ---------- 构建 DOM ---------- */
    function build() {
      nav.className = 'poetry-nav';
      nav.setAttribute('aria-label', '底部导航');

      var edge = document.createElement('div');
      edge.className = 'dock-edge';
      edge.setAttribute('aria-hidden', 'true');

      var sheen = document.createElement('div');
      sheen.className = 'dock-sheen';
      sheen.setAttribute('aria-hidden', 'true');

      var glider = document.createElement('div');
      glider.className = 'glider';
      glider.setAttribute('data-pressed', 'false');

      var track = document.createElement('div');
      track.className = 'track';
      track.setAttribute('role', 'tablist');
      track.setAttribute('aria-label', '主导航');

      var hi = document.createElement('div');
      hi.className = 'hi-layer';
      hi.setAttribute('aria-hidden', 'true');
      hi.setAttribute('role', 'presentation');

      TAB_ORDER.forEach(function (name) {
        track.appendChild(makeTab(name, true));
      });
      // 高亮层：结构完全镜像，但不进入无障碍树
      TAB_ORDER.forEach(function (name) {
        var t = makeTab(name, false);
        t.setAttribute('aria-hidden', 'true');
        t.removeAttribute('role');
        t.removeAttribute('type');
        t.tabIndex = -1;
        hi.appendChild(t);
      });

      nav.appendChild(edge);
      nav.appendChild(sheen);
      nav.appendChild(glider);
      nav.appendChild(track);
      nav.appendChild(hi);

      dom = { glider: glider, track: track, hi: hi };
      dom.tabs = Array.prototype.slice.call(track.querySelectorAll('.tab'));
      dom.hiTabs = Array.prototype.slice.call(hi.querySelectorAll('.tab'));
      dom.track = track;
      dom.hi = hi;
      dom.glider = glider;
    }

    function makeTab(name, interactive) {
      var b = document.createElement('button');
      b.className = 'tab' + (name === 'Wonder ABC' ? ' is-abc' : '');
      b.setAttribute('data-nav', name);
      b.setAttribute('type', 'button');
      // role 在两层都先设为 tab，高亮层随后会被移除
      b.setAttribute('role', 'tab');
      b.style.flexGrow = TAB_GROW[name] || 1;
      b.innerHTML = ICONS[name] + '<span>' + name + '</span>';
      return b;
    }

    /* ---------- 几何量取 ----------
       坐标约定：
         items[].center  → 相对 .track（.hi-layer 与之同 inset，裁切直接用）
         glider          → 相对 .poetry-nav（left:0），写 transform 时要加 trackOffset.x */
    function measure() {
      // 外层 Dock 的形变会放大/压缩 getBoundingClientRect，
      // 量取期间必须临时归位，否则会把被拉伸后的宽度当成真实布局宽度
      if (dockWritten.h || dockWritten.v) {
        nav.style.transform = '';
        nav.style.transformOrigin = '';
      }
      dockWritten.h = null;
      dockWritten.v = null;

      var tr = dom.track.getBoundingClientRect();
      var dr = nav.getBoundingClientRect();
      trackSize.w = tr.width;
      trackSize.h = tr.height;
      trackOffset.x = tr.left - dr.left;
      trackOffset.y = tr.top - dr.top;

      /* 记录 Dock 的静止几何与视口尺寸，供形变收敛用（此时一定是无形变状态） */
      dockGeom = {
        left: dr.left, right: dr.right, top: dr.top, bottom: dr.bottom,
        w: dr.width, h: dr.height,
        vw: window.innerWidth || document.documentElement.clientWidth || 0,
        vh: window.innerHeight || document.documentElement.clientHeight || 0
      };

      items = dom.tabs.map(function (b) {
        var r = b.getBoundingClientRect();
        return {
          left: r.left - tr.left,
          width: r.width,
          center: r.left - tr.left + r.width / 2
        };
      });

      if (!items.length) return;
      state.ready = true;
      dom.glider.classList.add('is-ready');

      var it = items[state.index];
      if (it) {
        state.pos = it.center;
        state.target = it.center;
        state.vel = 0;
        state.wpos = it.width;
        state.wtarget = it.width;
        state.wvel = 0;
      }
      render();
    }

    /* ---------- 宽度与边界 ---------- */
    function capsuleWidth() {
      var sx = state.stretchX;
      if (!isFinite(sx) || sx <= 0) sx = 1;
      if (sx < PHYS.MIN_STRETCH) sx = PHYS.MIN_STRETCH;
      if (sx > PHYS.MAX_STRETCH) sx = PHYS.MAX_STRETCH;
      var press = (isFinite(state.press) && state.press > 0) ? state.press : 1;
      return state.wpos * sx * press;
    }

    function snapBounds() {
      if (!items.length) {
        var w = trackSize.w || nav.getBoundingClientRect().width;
        var hw = capsuleWidth() / 2;
        var ins = trackOffset.x || 0;
        return { min: ins + hw, max: w - ins - hw };
      }
      return {
        min: items[0].center,
        max: items[items.length - 1].center
      };
    }

    /* 硬边缘：胶囊整体不得越出 Dock。
       track 坐标系里胶囊占 [pos-w/2, pos+w/2]；
       换算到 dock 还要加 trackOffset.x（轨道 inset）。
       要求边缘 >= 0 且 <= dockW，故中心须落在 [w/2 - inset, trackW - w/2 + inset]。 */
    function hardBounds() {
      var inset = trackOffset.x || 0;
      var hw = capsuleWidth() / 2;
      var tw = trackSize.w;
      if (!tw || tw <= 0) return { min: -Infinity, max: Infinity };

      var edgeMin = hw - inset;
      var edgeMax = tw - hw + inset;

      var sb = snapBounds();
      var min = Math.min(edgeMin, sb.min);
      var max = Math.max(edgeMax, sb.max);

      if (max < min) {
        var mid = tw / 2;
        return { min: mid, max: mid };
      }
      return { min: min, max: max };
    }

    /* 渐近阻尼：越界位移压缩到 MAX_PULL 以内 */
    function dampOvershoot(over) {
      var d = PHYS.MAX_PULL * (1 - 1 / (1 + Math.abs(over) / PHYS.PULL_SOFTNESS));
      return over < 0 ? -d : d;
    }

    /* 越界阻尼量（带符号）→ 外层 Dock 形变目标，取值 [-1, 1]。
       ease-out 让刚拽出边界时形变起步柔和，越拉越饱满。 */
    function dockTargetFromOverscroll(over) {
      if (!over) return 0;
      var n = Math.abs(over) / PHYS.DOCK_PULL_SAT;
      if (n > 1) n = 1;
      n = 1 - (1 - n) * (1 - n);
      return over < 0 ? -n : n;
    }

    /* 竖直拽动量 → 外层 Dock 竖直形变目标，取值 [-1, 1]（正=向下拽）。
       横向拖拽时 dy 只是手抖，用死区滤掉。 */
    function dockVTargetFromPull(dy) {
      var over = Math.abs(dy) - PHYS.DOCK_V_DEAD;
      if (over <= 0) return 0;
      var n = over / PHYS.DOCK_V_PULL_SAT;
      if (n > 1) n = 1;
      n = 1 - (1 - n) * (1 - n);
      return dy < 0 ? -n : n;
    }

    /* 收敛：按 Dock 到视口边缘的剩余空间反推形变幅度上限。
       span = 幅度为 1 时朝该方向伸出多少 px（缩放外扩 + 位移）。
       屏幕越窄、Dock 越贴边 → 允许幅度越小；仍允许 DOCK_BLEED_MAX 的轻微出血。 */
    function dockLimit(raw, roomPx, span) {
      if (!dockGeom || !(span > 0) || !isFinite(roomPx)) return raw;
      var maxMag = (roomPx + PHYS.DOCK_BLEED_MAX) / span;
      if (maxMag >= 1) return raw;
      if (maxMag < 0) maxMag = 0;
      return raw < 0 ? -Math.min(-raw, maxMag) : Math.min(raw, maxMag);
    }

    /* 水平幅度上限：左拉看左边距，右拉看右边距 */
    function limitDockH(v) {
      if (!dockGeom || !v) return v;
      var w = dockGeom.w || trackSize.w;
      var span = w * PHYS.DOCK_STRETCH_MAX + PHYS.DOCK_SHIFT_MAX;
      return dockLimit(v, v < 0 ? dockGeom.left : (dockGeom.vw - dockGeom.right), span);
    }

    /* 竖直幅度上限：上拉看上边距，下拉看下边距 */
    function limitDockV(v) {
      if (!dockGeom || !v) return v;
      var h = dockGeom.h || trackSize.h;
      var span = h * PHYS.DOCK_V_STRETCH_MAX + PHYS.DOCK_V_SHIFT_MAX;
      return dockLimit(v, v < 0 ? dockGeom.top : (dockGeom.vh - dockGeom.bottom), span);
    }

    /* 橡皮筋：区间内 1:1；区间外渐近压缩并夹在硬边缘内，
       同时记录"推力"用于驱动边界挤压形变 */
    function rubber(raw) {
      if (!items.length) return raw;
      var sb = snapBounds();
      var hb = hardBounds();
      var out;

      if (raw < sb.min) out = sb.min + dampOvershoot(raw - sb.min);
      else if (raw > sb.max) out = sb.max + dampOvershoot(raw - sb.max);
      else out = raw;

      var clamped = Math.max(hb.min, Math.min(hb.max, out));

      /* 越界阻尼量（带符号，取「硬边缘钳制前」的阻尼位移）：
         胶囊一旦被 Dock 边缘顶住就不再前进，但手指继续往外拉时
         这里的阻尼量仍会渐近增长 → 外层 Dock 会被持续拉紧，
         这正是"越拉越绷、越绷越薄"的液态手感来源。 */
      var over = 0;
      if (raw < sb.min) over = Math.min(0, out - sb.min);
      else if (raw > sb.max) over = Math.max(0, out - sb.max);
      state.dockTarget = dockTargetFromOverscroll(over);

      var pushOut = 0;
      if (raw < sb.min) pushOut = sb.min - raw;
      else if (raw > sb.max) pushOut = raw - sb.max;

      if (pushOut > 0.5) {
        state.boundOvershoot = Math.max(state.boundOvershoot * 0.6, pushOut);
      } else {
        state.boundOvershoot *= 0.7;
        if (state.boundOvershoot < 0.5) state.boundOvershoot = 0;
      }
      return clamped;
    }

    function clampPos(p) {
      if (!items.length) return p;
      var hb = hardBounds();
      return Math.max(hb.min, Math.min(hb.max, p));
    }

    function nearestIndex(p) {
      var best = 0, bestD = Infinity;
      for (var i = 0; i < items.length; i++) {
        var d = Math.abs(items[i].center - p);
        if (d < bestD) { bestD = d; best = i; }
      }
      return best;
    }

    function indexAtX(clientX) {
      var tr = dom.track.getBoundingClientRect();
      var localX = clientX - tr.left;
      for (var i = 0; i < items.length; i++) {
        var it = items[i];
        if (localX >= it.left && localX <= it.left + it.width) return i;
      }
      return nearestIndex(localX);
    }

    /* ---------- 弹簧积分（半隐式欧拉） ---------- */
    function spring(st, k, c, dt) {
      var a = -k * (st.p - st.t) - c * st.v;
      st.v += a * dt;
      st.p += st.v * dt;
      if (Math.abs(st.p - st.t) < 0.03 && Math.abs(st.v) < 1) {
        st.p = st.t; st.v = 0;
      }
    }

    /* ---------- 渲染 ---------- */
    function render() {
      // 硬钳：无论位置来源，写入前先夹到硬边缘区间
      var hb = items.length ? hardBounds() : null;
      var clamped = clampPos(state.pos);
      if (clamped !== state.pos) {
        state.pos = clamped;
        if (hb) {
          if (state.vel < 0 && state.pos <= hb.min + 0.5) state.vel = 0;
          if (state.vel > 0 && state.pos >= hb.max - 0.5) state.vel = 0;
        }
      }

      var sx = state.stretchX;
      if (!isFinite(sx) || sx <= 0) sx = 1;
      if (sx < PHYS.MIN_STRETCH) sx = PHYS.MIN_STRETCH;
      if (sx > PHYS.MAX_STRETCH) sx = PHYS.MAX_STRETCH;
      var sy = 1 / sx;   // 面积守恒

      var w = state.wpos;
      var hBase = trackSize.h || (nav.getBoundingClientRect().height - 12);

      /* 形变修正：scaleX 绕中心缩放会两侧等量外扩，
         拉伸后必须按实际半宽校正中心，否则会顶出 Dock。 */
      if (trackSize.w > 0) {
        var halfAfter = (w * sx * state.press) / 2;
        var insetPx = trackOffset.x || 0;
        var lo = halfAfter - insetPx;
        var hi = trackSize.w - halfAfter + insetPx;
        if (hi < lo) { var mid = trackSize.w / 2; lo = mid; hi = mid; }
        if (state.pos < lo) state.pos = lo;
        if (state.pos > hi) state.pos = hi;
      }

      var tx = trackOffset.x + state.pos - w / 2;
      dom.glider.style.top = trackOffset.y + 'px';
      dom.glider.style.height = hBase + 'px';
      dom.glider.style.width = w.toFixed(2) + 'px';
      dom.glider.style.transform =
        'translate3d(' + tx.toFixed(2) + 'px,0,0) ' +
        'scaleX(' + sx.toFixed(4) + ') scaleY(' + sy.toFixed(4) + ') scale(' + state.press.toFixed(4) + ')';

      /* 高亮层裁切：严格跟随胶囊每一帧的实时坐标/宽度/圆角 */
      if (trackSize.w > 0 && w > 0) {
        var visW = w * sx * state.press;
        var visH = hBase * sy * state.press;
        var rx = (hBase / 2) * sx * state.press;
        var ry = visH / 2;
        var left = state.pos - visW / 2;
        var right = trackSize.w - (state.pos + visW / 2);
        var top = (hBase - visH) / 2;
        var bottom = top;

        if (left < 0) left = 0;
        if (right < 0) right = 0;
        if (top < 0) top = 0;

        var clip = 'inset(' + top.toFixed(2) + 'px ' + right.toFixed(2) + 'px '
          + bottom.toFixed(2) + 'px ' + left.toFixed(2) + 'px round '
          + rx.toFixed(2) + 'px / ' + ry.toFixed(2) + 'px)';
        dom.hi.style.clipPath = clip;
        dom.hi.style.webkitClipPath = clip;
      }

      /* 外层 Dock 容器形变：越界水平拉伸 + 竖直拽动微形变，写入前先按视口余量收敛 */
      writeDockDeform(limitDockH(state.dockScale), limitDockV(state.dockV));
    }

    /* ---------- 逐帧物理 ---------- */
    function tick(dtSec) {
      if (!state.ready) return;

      var st = { p: state.pos, v: state.vel, t: state.target };
      spring(st, state.k, state.c, dtSec);
      state.pos = st.p; state.vel = st.v;

      var ws = { p: state.wpos, v: state.wvel, t: state.wtarget };
      spring(ws, PHYS.WIDTH_STIFFNESS, PHYS.WIDTH_DAMPING, dtSec);
      state.wpos = ws.p; state.wvel = ws.v;

      var ps = { p: state.press, v: state.pressVel, t: state.pressTarget };
      spring(ps, PHYS.PRESS_STIFFNESS, PHYS.PRESS_DAMPING, dtSec);
      state.press = ps.p; state.pressVel = ps.v;

      var norm = Math.min(1, Math.abs(state.vel) / PHYS.STRETCH_MAX_VEL);
      var goal = 1;
      if (!reduced()) {
        if (state.dragging) goal = 1 + norm * (PHYS.MAX_STRETCH - 1);
        else if (Math.abs(state.vel) > 40) goal = 1 + norm * (PHYS.MAX_STRETCH - 1) * 0.8;

        if (state.dragging && state.boundOvershoot > 0.5) {
          var sq = Math.min(1, state.boundOvershoot / PHYS.SQUASH_SATURATION);
          goal = 1 + (PHYS.BOUND_STRETCH - 1) * sq;
        }
      }
      var lerp = Math.min(1, dtSec * PHYS.STRETCH_RATE);
      state.stretchX += (goal - state.stretchX) * lerp;

      if (!(state.dragging && state.boundOvershoot > 0.5)) {
        state.boundOvershoot *= Math.max(0, 1 - dtSec * 6);
      }

      if (items.length && state.dragging) {
        var hb2 = hardBounds();
        if (state.target < hb2.min) state.target = hb2.min;
        if (state.target > hb2.max) state.target = hb2.max;
      }

      /* 外层 Dock 形变（水平越界 + 竖直拽动）：只有手指还在拖拽时才保持；
         回到区间内或松手 → 目标归零，由弹簧带回一次微弱余震。
         与内部胶囊共用同一套半隐式欧拉积分，归位节奏一致。
         写样式前统一走 limitDock* 收敛：形变幅度不超出「到视口的余量 + 少量出血」。 */
      if (!state.dragging) {
        state.dockTarget = 0;
        state.dockVTarget = 0;
      }
      if (reduced()) {
        // 无障碍降级：形变瞬时跟随，不做弹性余震
        state.dockScale = state.dockTarget;
        state.dockVel = 0;
        state.dockV = state.dockVTarget;
        state.dockVVel = 0;
      } else {
        var ds = { p: state.dockScale, v: state.dockVel, t: state.dockTarget };
        spring(ds, PHYS.DOCK_STIFFNESS, PHYS.DOCK_DAMPING, dtSec);
        state.dockScale = ds.p;
        state.dockVel = ds.v;

        var vv = { p: state.dockV, v: state.dockVVel, t: state.dockVTarget };
        spring(vv, PHYS.DOCK_STIFFNESS, PHYS.DOCK_DAMPING, dtSec);
        state.dockV = vv.p;
        state.dockVVel = vv.v;
      }

      render();
    }

    /* ---------- rAF 循环（每个实例独立） ---------- */
    var rafId = 0, lastT = 0;
    function loop(now) {
      if (!lastT) lastT = now;
      var dt = (now - lastT) / 1000;
      lastT = now;
      if (dt > 0.048) dt = 0.048;
      if (dt <= 0) dt = 0.016;
      tick(dt);
      rafId = requestAnimationFrame(loop);
    }
    function startLoop() {
      if (rafId) return;
      lastT = 0;
      rafId = requestAnimationFrame(loop);
    }

    /* ---------- 选中 ---------- */
    function applyActive(i) {
      state.index = i;
      dom.tabs.forEach(function (b, k) {
        b.setAttribute('aria-current', k === i ? 'page' : 'false');
        b.tabIndex = k === i ? 0 : -1;
      });
      nav.setAttribute('data-active', TAB_ORDER[i] || '');
    }

    function snapTo(i, instant) {
      if (i < 0 || i >= dom.tabs.length || !items[i]) return;
      applyActive(i);
      var it = items[i];
      state.wtarget = it.width;
      // 吸附到某个 Tab 时，外层 Dock 一定回到静止形变
      state.dockTarget = 0;
      state.dockVTarget = 0;

      if (instant || reduced()) {
        state.pos = state.target = it.center;
        state.vel = 0;
        state.wpos = it.width; state.wvel = 0;
        state.stretchX = 1;
        state.dockScale = 0; state.dockVel = 0;
        state.dockV = 0; state.dockVVel = 0;
        render();
        return;
      }
      state.k = PHYS.SNAP_STIFFNESS;
      state.c = PHYS.SNAP_DAMPING;
      state.target = it.center;
      if (state.pos < it.center && state.vel < 0) state.vel = 0;
      if (state.pos > it.center && state.vel > 0) state.vel = 0;
      startLoop();
    }

    /* ---------- 指针手势：区分单击与拖拽 ----------
       不能在 pointerdown 就 setPointerCapture —— 那会改写后续 click 的
       target，导致按钮上的 click 永远收不到（曾经"只能拖拽"的根因）。
       改为位移 >= 6px 或按住 >= 180ms 才升级为拖拽并开启捕获。 */
    var gesture = null;
    var suppressClickUntil = 0;

    function enterDragMode() {
      var g = gesture;
      if (!g || g.dragging) return;
      g.dragging = true;
      state.dragging = true;
      state.k = PHYS.FOLLOW_STIFFNESS;
      state.c = PHYS.FOLLOW_DAMPING;
      state.pressTarget = PHYS.PRESS_SCALE;
      dom.glider.setAttribute('data-pressed', 'true');
      try { dom.track.setPointerCapture(g.id); } catch (err) {}
      startLoop();
    }

    function abortGesture() {
      if (!gesture) return;
      clearTimeout(gesture.longTimer);
      gesture = null;
      state.dragging = false;
      state.pressTarget = 1;
      dom.glider.setAttribute('data-pressed', 'false');
      if (items.length) snapTo(nearestIndex(state.pos));
      startLoop();
    }

    function onDown(e) {
      if (e.button !== undefined && e.button !== 0) return;
      if (!items.length) return;
      // 残留手势（pointerup 丢失）会永久锁死 Dock，先异常终止它
      if (gesture) abortGesture();

      gesture = {
        id: e.pointerId,
        startX: e.clientX,
        startY: e.clientY,
        startIndex: indexAtX(e.clientX),
        basePos: state.pos,
        moved: false,
        dragging: false,
        longTimer: 0
      };
      gesture.longTimer = setTimeout(function () {
        if (gesture && !gesture.moved) enterDragMode();
      }, PHYS.LONG_PRESS_MS);
    }

    function onMove(e) {
      var g = gesture;
      if (!g || e.pointerId !== g.id) return;
      var dx = e.clientX - g.startX;
      var dy = e.clientY - g.startY;

      if (!g.dragging) {
        // 横向或纵向超出容差都升级为拖拽（纵向拖同样要能驱动 Dock 形变）；
        // 纵向容差更宽，避免手指正常的上下抖动把单击吃掉
        if (Math.abs(dx) >= PHYS.TAP_SLOP || Math.abs(dy) >= PHYS.TAP_SLOP_V) {
          g.moved = true;
          clearTimeout(g.longTimer);
          enterDragMode();
        } else {
          return;
        }
      }
      // 胶囊本身只横向移动；竖直方向由外层 Dock 轻微形变来表达
      state.target = rubber(g.basePos + dx);
      state.dockVTarget = dockVTargetFromPull(dy);
      startLoop();
    }

    function endGesture(e) {
      var g = gesture;
      if (!g) return;
      if (e && e.pointerId !== undefined && e.pointerId !== g.id) return;

      clearTimeout(g.longTimer);
      var wasDragging = g.dragging;
      var startIndex = g.startIndex;
      var pointerX = (e && typeof e.clientX === 'number') ? e.clientX : null;
      var pointerId = g.id;

      gesture = null;
      state.dragging = false;
      state.pressTarget = 1;
      dom.glider.setAttribute('data-pressed', 'false');
      try { dom.track.releasePointerCapture(pointerId); } catch (err) {}

      // pointercancel 表示手势被打断（系统手势、来电等），
      // 这种情况只回弹归位，不应该触发页面跳转。
      var cancelled = !!(e && e.type === 'pointercancel');

      if (wasDragging) {
        /* 落点判定用 state.target 而不是 state.pos：
           pos 是弹簧逐帧积分的当前位置，释放瞬间可能还没跟上指针
           （尤其在快速一甩就松手时），用它判断会落到旧的 Tab 上。
           target 在 pointermove 里同步更新，才是用户真正指向的位置。 */
        var dragTarget = nearestIndex(state.target);
        var prevIndex = state.index;
        if (cancelled) {
          // 手势被打断：原地回弹，不跳转
          snapTo(prevIndex);
        } else if (dragTarget !== prevIndex) {
          // 拖到别的 Tab 上松手 = 切换到该栏目。
          // 必须走 emitNavigate：snapTo() 只做视觉吸附、不切页面，
          // 这正是「拖拽不跳转、只有单击能跳」的根因。
          emitNavigate(TAB_ORDER[dragTarget]);
        } else {
          // 原地松手：只需弹回当前位置
          snapTo(dragTarget);
        }
      } else {
        // 单击：按指针位置命中并切换
        var t = pointerX === null ? startIndex : indexAtX(pointerX);
        if (t !== state.index) emitNavigate(TAB_ORDER[t]);
      }
      suppressClickUntil = Date.now() + 400;
      startLoop();
    }

    /* ---------- DOM 构建必须早于事件绑定 ----------
       dom.track 等元素在此之前不可用，任何 addEventListener
       都会抛 "Cannot read properties of undefined"。 */
    build();
    applyActive(state.index);
    measure();
    snapTo(state.index, true);
    startLoop();

    /* ---------- 事件绑定 ---------- */
    dom.track.addEventListener('pointerdown', onDown);
    dom.track.addEventListener('pointermove', onMove);
    dom.track.addEventListener('pointerup', endGesture);
    dom.track.addEventListener('pointercancel', endGesture);

    // 兜底：窗口外松开 / 切应用导致 pointerup 丢失
    window.addEventListener('pointerup', function (e) {
      if (gesture && e.pointerId === gesture.id) endGesture(e);
    }, true);
    window.addEventListener('pointercancel', function (e) {
      if (gesture && e.pointerId === gesture.id) endGesture(e);
    }, true);
    window.addEventListener('blur', abortGesture);

    // 键盘 / 读屏触发的 click（无指针坐标）
    dom.tabs.forEach(function (b, i) {
      b.addEventListener('click', function (ev) {
        if (Date.now() < suppressClickUntil) return;
        if (ev.detail !== 0 && gesture) return;
        var name = b.getAttribute('data-nav');
        if (name && name !== TAB_ORDER[state.index]) emitNavigate(name);
      });
    });

    // 左右方向键
    dom.track.addEventListener('keydown', function (e) {
      if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
      e.preventDefault();
      var next = e.key === 'ArrowRight'
        ? Math.min(TAB_ORDER.length - 1, state.index + 1)
        : Math.max(0, state.index - 1);
      snapTo(next);
      dom.tabs[next].focus();
    });

    /* ---------- 视口变化与字体就绪：重新量取并落位 ---------- */
    window.addEventListener('resize', function () { measure(); snapTo(state.index, true); });
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(function () {
        measure();
        snapTo(state.index, true);
      }).catch(function () {});
    }

    return {
      nav: nav,
      setActive: function (name, animate) {
        var i = TAB_ORDER.indexOf(name);
        if (i < 0) return;
        if (animate === false) snapTo(i, true);
        else snapTo(i);
      },
      getIndex: function () { return state.index; },
      name: function () { return TAB_ORDER[state.index]; }
    };
  }

  /* ============================================================
   *  导航事件分发（由各运行模式覆写）
   * ============================================================ */
  var emitNavigate = function () {};

  /* ============================================================
   *  运行模式判定
   * ============================================================ */
  var isShell = !!(document.getElementById('spa-root') ||
                   document.querySelector('[data-tab-panel]'));

  function insideKidSparkShell() {
    try {
      var p = window.parent;
      if (!p || p === window) return false;
      return !!(p.document.getElementById('spa-root') ||
                p.document.querySelector('[data-tab-panel]'));
    } catch (e) {
      return false; // 跨域父窗口 → 视为独立打开
    }
  }

  var isEmbedded = window.self !== window.top && insideKidSparkShell();

  // 玻璃折射滤镜：三种模式都需要（外壳模式下 Dock 在父页面渲染）
  ensureRefractFilter();

  /* ---------- 模式 1：嵌入（iframe 内隐藏，由父外壳接管） ---------- */
  if (isEmbedded) {
    document.documentElement.setAttribute('data-ks-embedded', '');
    document.querySelectorAll('[data-shared-nav]').forEach(function (nav) {
      // 保留占位以免布局跳动，但隐藏
      nav.className = 'poetry-nav';
      nav.setAttribute('aria-label', '底部导航');
      nav.setAttribute('aria-hidden', 'true');
    });
    // 转发点击（虽然已隐藏，防御性地保留）
    document.addEventListener('click', function (e) {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      var btn = e.target.closest('.poetry-nav-item[data-nav], .tab[data-nav]');
      if (!btn) return;
      var name = btn.getAttribute('data-nav');
      if (!name || !ROUTES[name]) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      try {
        window.parent.postMessage({ type: 'kidspark:navigate', route: name, url: ROUTES[name] }, '*');
      } catch (err) {}
    }, true);
    return;
  }

  /* ---------- 模式 2：SPA 外壳（提供 setActive） ---------- */
  if (isShell) {
    emitNavigate = function (name) {
      if (!name || !ROUTES[name]) return;
      window.dispatchEvent(new CustomEvent('kidspark:shell:navigate', {
        detail: { route: name }
      }));
    };

    var shellDocks = [];
    document.querySelectorAll('[data-shared-nav]').forEach(function (nav) {
      shellDocks.push(createDock(nav, nav.getAttribute('data-shared-nav') || '知天下'));
    });

    window.KidSparkNav = {
      setActive: function (name, animate) {
        shellDocks.forEach(function (d) {
          if (d.name() !== name) d.setActive(name, animate);
        });
      }
    };
    return;
  }

  /* ---------- 模式 3：独立打开（fade-through 页面过渡） ---------- */
  var FADE_OUT_MS = 140;
  var FADE_IN_FALLBACK_MS = 340;
  var TAB_TRANSITION_KEY = 'tab-fade-through';
  var WINDOW_NAME_PREFIX = '__tabFadeThrough:';

  var app = document.querySelector('.app');
  var stage = app ? app.querySelector(':scope > .tab-stage') : null;
  if (app && !stage) {
    stage = document.createElement('div');
    stage.className = 'tab-stage';
    var children = [].slice.call(app.children);
    app.prepend(stage);
    children.forEach(function (el) {
      if (!el.matches('.tab-stage,.poetry-nav,[data-shared-nav],.composer-dock,.grade-backdrop')) {
        stage.appendChild(el);
      }
    });
  }

  function markFadeThrough() {
    var now = String(Date.now());
    try { sessionStorage.setItem(TAB_TRANSITION_KEY, now); } catch (e) {}
    if (!window.name || window.name.indexOf(WINDOW_NAME_PREFIX) === 0) {
      window.name = WINDOW_NAME_PREFIX + now;
    }
  }

  function consumeFadeThrough() {
    var now = Date.now();
    var raw = null;
    try {
      raw = sessionStorage.getItem(TAB_TRANSITION_KEY);
      if (raw !== null) sessionStorage.removeItem(TAB_TRANSITION_KEY);
    } catch (e) {}
    if (typeof window.name === 'string' && window.name.indexOf(WINDOW_NAME_PREFIX) === 0) {
      if (!raw) raw = window.name.slice(WINDOW_NAME_PREFIX.length);
      window.name = '';
    }
    var ts = Number(raw);
    return Number.isFinite(ts) && ts >= 0 && now - ts < 3000;
  }

  // 入场动画
  if (app && stage && !reduced() && consumeFadeThrough()) {
    app.classList.add('tab-entering');
    var enterTimer;
    var clearEntering = function () {
      clearTimeout(enterTimer);
      app.classList.remove('tab-entering');
      stage.removeEventListener('animationend', onEnterEnd);
    };
    var onEnterEnd = function (e) {
      if (e.target === stage && e.animationName === 'tabFadeThroughIn') clearEntering();
    };
    stage.addEventListener('animationend', onEnterEnd);
    enterTimer = setTimeout(clearEntering, FADE_IN_FALLBACK_MS);
  }

  var isNavigating = false;
  var leaveTimer;

  emitNavigate = function (name) {
    if (isNavigating) return;
    var url = ROUTES[name];
    if (!url) return;

    // 先让胶囊滑过去（视觉上先响应）
    docks.forEach(function (d) { d.setActive(name); });

    if (reduced() || !app || !stage) {
      location.href = url;
      return;
    }
    isNavigating = true;
    markFadeThrough();
    app.classList.remove('tab-entering');
    app.classList.add('tab-leaving');
    leaveTimer = setTimeout(function () { location.href = url; }, FADE_OUT_MS);
  };

  var docks = [];
  document.querySelectorAll('[data-shared-nav]').forEach(function (nav) {
    docks.push(createDock(nav, nav.getAttribute('data-shared-nav') || '知天下'));
  });

  window.addEventListener('pageshow', function () {
    isNavigating = false;
    clearTimeout(leaveTimer);
    if (app) app.classList.remove('tab-leaving');
    docks.forEach(function (d) {
      var cur = d.nav.getAttribute('data-shared-nav');
      if (cur) d.setActive(cur, false);
    });
  });
})();

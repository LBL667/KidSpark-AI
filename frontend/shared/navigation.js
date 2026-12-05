(()=>{
 const scriptSrc=document.currentScript?.src||location.href;
 const routes={
  '知天下':new URL('../modules/news/index.html',scriptSrc).href,
  '诗意园':new URL('../modules/poetry/index.html',scriptSrc).href,
  '小数岛':new URL('../modules/math/index.html',scriptSrc).href,
  'Wonder ABC':new URL('../modules/abc/index.html',scriptSrc).href,
  '我的':new URL('../modules/profile/index.html',scriptSrc).href
 };
 const icons={
  '知天下':'<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c-3 3.2-3.8 6.3-3.8 9s.8 5.8 3.8 9M12 3c3.2 3.2 3.8 6.3 3.8 9s-.8 5.8-3.8 9"/></svg>',
  '诗意园':'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20c4-6 8-9 15-14M6 16C5 10 10 5 20 3c0 9-3 14-10 14M4 20l4-4"/><path d="M10 11l-1-3m4 2 2 1"/></svg>',
  '小数岛':'<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="2.5" width="16" height="19" rx="1.5"/><path d="M4 8.5h16M4 15h16M12 8.5v13"/></svg>',
  'Wonder ABC':'<svg class="abc" viewBox="0 0 30 24" aria-hidden="true"><text x="10" y="10" font-size="12" font-weight="900" font-family="Arial">B</text><text x="2" y="22" font-size="13" font-weight="900" font-family="Arial">A</text><text x="17" y="22" font-size="13" font-weight="900" font-family="Arial">C</text></svg>',
  '我的':'<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="7" r="4"/><path d="M3.5 21c.3-4.4 3.6-7 8.5-7s8.2 2.6 8.5 7z"/></svg>'
 };
 const reduced=()=>matchMedia('(prefers-reduced-motion: reduce)').matches;
 const GLIDE_INSET=5; // 胶囊相对按钮的内缩距离(px)

 function buildNav(nav){
  const current=nav.dataset.sharedNav;
  nav.className='poetry-nav';
  nav.setAttribute('aria-label','底部导航');
  nav.innerHTML='<div class="poetry-nav-track"><span class="poetry-nav-glider" aria-hidden="true"></span>'
   +Object.entries(icons).map(([name,icon])=>`<button class="poetry-nav-item" type="button" data-nav="${name}" ${name===current?'aria-current="page"':''}>${icon}<span>${name}</span></button>`).join('')
   +'</div>';
 }

 function activeItem(nav){return nav.querySelector('.poetry-nav-item[aria-current="page"]');}

 function stopGlide(nav){
  const g=nav.querySelector('.poetry-nav-glider');
  if(g&&g._anim){try{g._anim.cancel();}catch(e){}g._anim=null;}
 }

 // 胶囊滑动：移动中沿移动方向拉伸(scaleX)，越过目标后弹性回弹
 function placeGlider(nav,item,animate=true){
  const track=nav.querySelector('.poetry-nav-track');
  const g=nav.querySelector('.poetry-nav-glider');
  if(!track||!g||!item)return;
  const w=Math.max(0,item.offsetWidth-GLIDE_INSET*2);
  const x=item.offsetLeft+GLIDE_INSET;
  if(g.style.width!==w+'px')g.style.width=w+'px';
  const x0=parseFloat(g.dataset.x);
  stopGlide(nav);
  if(!Number.isFinite(x0)||x0===x||!animate||reduced()){
   g.dataset.x=String(x);
   g.style.transform=`translateX(${x}px)`;
   return;
  }
  g.style.transform='';
  const dist=Math.abs(x-x0),dir=Math.sign(x-x0);
  const stretch=Math.min(1.5,1+dist/380);
  const over=x+dir*Math.min(10,dist*.12);
  const dur=Math.round(Math.min(560,250+dist*.9));
  g._anim=g.animate([
   {transform:`translateX(${x0}px) scaleX(1)`,offset:0,easing:'cubic-bezier(.4,0,.6,1)'},
   {transform:`translateX(${x0+(over-x0)*.55}px) scaleX(${stretch.toFixed(3)})`,offset:.5,easing:'cubic-bezier(.25,.1,.25,1)'},
   {transform:`translateX(${over}px) scaleX(${(stretch*.92).toFixed(3)})`,offset:.72,easing:'cubic-bezier(.2,.8,.25,1.15)'},
   {transform:`translateX(${x}px) scaleX(1.08)`,offset:.87,easing:'cubic-bezier(.3,1.35,.55,1)'},
   {transform:`translateX(${x}px) scaleX(1)`,offset:1}
  ],{duration:dur,fill:'both'});
  if(g._anim.finished)g._anim.finished.catch(()=>{});
  g.dataset.x=String(x);
 }

 function repositionAll(animate=false){
  document.querySelectorAll('[data-shared-nav]').forEach(nav=>{
   const item=activeItem(nav);
   if(item)placeGlider(nav,item,animate);
  });
 }

 document.querySelectorAll('[data-shared-nav]').forEach(buildNav);
 if(document.querySelector('[data-shared-nav]')){
  requestAnimationFrame(repositionAll);
  window.addEventListener('resize',()=>repositionAll(false));
  if(document.fonts&&document.fonts.ready)document.fonts.ready.then(()=>repositionAll(false)).catch(()=>{});
 }

 // 仅当父窗口确实是 KidSpark SPA 外壳时才算“嵌入模式”
 // （被外部页面/预览工具用 iframe 打开时保持独立模式，导航可见可用）
 function insideKidSparkShell(){
  try{
   const p=window.parent;
   if(!p||p===window)return false;
   return !!(p.document.getElementById('spa-root')||p.document.querySelector('[data-tab-panel]'));
  }catch(e){return false;} // 跨域父窗口 → 视为独立打开
 }

 // ==== 嵌入模式：被 SPA 外壳以 iframe 承载，导航交给外壳（iframe 内导航隐藏占位） ====
 if(window.self!==window.top&&insideKidSparkShell()){
  document.documentElement.setAttribute('data-ks-embedded','');
  document.addEventListener('click',e=>{
   if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
   const btn=e.target.closest('.poetry-nav-item[data-nav]');
   if(!btn)return;
   const nav=btn.closest('[data-shared-nav]');
   const target=btn.dataset.nav;
   if(!nav||!target||target===nav.dataset.sharedNav)return;
   e.preventDefault();
   e.stopImmediatePropagation();
   try{window.parent.postMessage({type:'kidspark:navigate',route:target,url:routes[target]},'*');}catch(err){}
  },true);
  return;
 }

 // ==== SPA 外壳模式：导航常驻外壳层，切换时胶囊持续滑向新栏目 ====
 if(document.getElementById('spa-root')||document.querySelector('[data-tab-panel]')){
  window.KidSparkNav={
   setActive(name,animate=true){
    document.querySelectorAll('[data-shared-nav]').forEach(nav=>{
     nav.dataset.sharedNav=name; // 同步当前栏目，避免切回初始栏目被当作重复点击
     let moved=false;
     nav.querySelectorAll('.poetry-nav-item').forEach(item=>{
      const isTarget=item.dataset.nav===name;
      const was=item.getAttribute('aria-current')==='page';
      if(isTarget&&!was)moved=true;
      if(isTarget)item.setAttribute('aria-current','page');
      else item.removeAttribute('aria-current');
     });
     const item=activeItem(nav);
     if(item)placeGlider(nav,item,animate&&moved);
    });
   }
  };
  document.addEventListener('click',e=>{
   if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
   const btn=e.target.closest('.poetry-nav-item[data-nav]');
   if(!btn)return;
   const nav=btn.closest('[data-shared-nav]');
   if(!nav)return;
   const target=btn.dataset.nav;
   if(!target||target===nav.dataset.sharedNav)return;
   e.preventDefault();
   e.stopImmediatePropagation();
   window.dispatchEvent(new CustomEvent('kidspark:shell:navigate',{detail:{route:target}}));
  },true);
  return;
 }

 // ==== 独立打开模式：保留多页 fade-through 过渡（降级方案），胶囊先滑动再离场 ====
 const FADE_OUT_MS=140,FADE_IN_FALLBACK_MS=340,TAB_TRANSITION_KEY='tab-fade-through',WINDOW_NAME_PREFIX='__tabFadeThrough:';
 const app=document.querySelector('.app');
 let stage=app?app.querySelector(':scope > .tab-stage'):null;
 if(app&&!stage){
  stage=document.createElement('div');
  stage.className='tab-stage';
  const children=[...app.children];
  app.prepend(stage);
  children.forEach(el=>{
   if(!el.matches('.tab-stage,.poetry-nav,[data-shared-nav],.composer-dock,.grade-backdrop'))stage.appendChild(el);
  });
 }

 function markFadeThrough(){
  const now=String(Date.now());
  try{sessionStorage.setItem(TAB_TRANSITION_KEY,now)}catch(e){}
  if(!window.name||window.name.startsWith(WINDOW_NAME_PREFIX))window.name=WINDOW_NAME_PREFIX+now;
 }

 function consumeFadeThrough(){
  const now=Date.now();
  let raw=null;
  try{
   raw=sessionStorage.getItem(TAB_TRANSITION_KEY);
   if(raw!==null)sessionStorage.removeItem(TAB_TRANSITION_KEY);
  }catch(e){}
  if(typeof window.name==='string'&&window.name.startsWith(WINDOW_NAME_PREFIX)){
   if(!raw)raw=window.name.slice(WINDOW_NAME_PREFIX.length);
   window.name='';
  }
  const ts=Number(raw);
  return Number.isFinite(ts)&&ts>=0&&now-ts<3000;
 }

 if(app&&stage&&!reduced()&&consumeFadeThrough()){
  app.classList.add('tab-entering');
  let enterTimer;
  const clearEntering=()=>{
   clearTimeout(enterTimer);
   app.classList.remove('tab-entering');
   stage.removeEventListener('animationend',onEnterEnd);
  };
  const onEnterEnd=e=>{
   if(e.target===stage&&e.animationName==='tabFadeThroughIn')clearEntering();
  };
  stage.addEventListener('animationend',onEnterEnd);
  enterTimer=setTimeout(clearEntering,FADE_IN_FALLBACK_MS);
 }

 let isNavigating=false,leaveTimer;
 document.addEventListener('click',e=>{
  if(e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
  const btn=e.target.closest('.poetry-nav-item[data-nav]');
  const nav=btn?.closest('[data-shared-nav]');
  const target=btn?.dataset.nav;
  const targetUrl=target?routes[target]:'';
  if(!btn||!nav||!target||target===nav.dataset.sharedNav||!targetUrl)return;
  e.preventDefault();
  e.stopImmediatePropagation();
  if(isNavigating)return;
  isNavigating=true;
  nav.querySelectorAll('.poetry-nav-item[data-nav]').forEach(item=>{
   if(item===btn)item.setAttribute('aria-current','page');
   else item.removeAttribute('aria-current');
  });
  placeGlider(nav,btn,true); // 离场前胶囊先滑起来
  if(reduced()||!app||!stage){
   location.href=targetUrl;
   return;
  }
  markFadeThrough();
  app.classList.remove('tab-entering');
  app.classList.add('tab-leaving');
  leaveTimer=setTimeout(()=>{location.href=targetUrl},FADE_OUT_MS);
 },true);

 window.addEventListener('pageshow',()=>{
  isNavigating=false;
  clearTimeout(leaveTimer);
  if(app)app.classList.remove('tab-leaving');
  document.querySelectorAll('[data-shared-nav]').forEach(nav=>{
   const current=nav.dataset.sharedNav;
   nav.querySelectorAll('.poetry-nav-item[data-nav]').forEach(item=>{
    if(item.dataset.nav===current)item.setAttribute('aria-current','page');
    else item.removeAttribute('aria-current');
   });
  });
  repositionAll(false);
 });
})();

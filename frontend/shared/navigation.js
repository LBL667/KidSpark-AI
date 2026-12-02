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
 document.querySelectorAll('[data-shared-nav]').forEach(nav=>{
  const current=nav.dataset.sharedNav;
  nav.className='poetry-nav';
  nav.setAttribute('aria-label','底部导航');
  nav.innerHTML=Object.entries(icons).map(([name,icon])=>`<button class="poetry-nav-item" data-nav="${name}" ${name===current?'aria-current="page"':''}>${icon}<span>${name}</span></button>`).join('');
 });
 if(document.querySelector('[data-tab-panel]'))return;

 // ==== 嵌入模式：被 SPA 外壳以 iframe 承载，导航点击交给父窗口做视图切换 ====
 if(window.self!==window.top){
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

 // ==== 独立打开模式：保留多页 fade-through 过渡（降级方案） ====
 const FADE_OUT_MS=140,FADE_IN_FALLBACK_MS=340,TAB_TRANSITION_KEY='tab-fade-through',WINDOW_NAME_PREFIX='__tabFadeThrough:';
 const reducedMotion=()=>matchMedia('(prefers-reduced-motion: reduce)').matches;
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

 if(app&&stage&&!reducedMotion()&&consumeFadeThrough()){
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
  if(reducedMotion()||!app||!stage){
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
 });
})();

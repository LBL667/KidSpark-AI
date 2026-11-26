(()=>{
 const icons={
 '知天下':'<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c-3 3.2-3.8 6.3-3.8 9s.8 5.8 3.8 9M12 3c3 3.2 3.8 6.3 3.8 9s-.8 5.8-3.8 9"/></svg>',
 '诗意园':'<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20c4-6 8-9 15-14M6 16C5 10 10 5 20 3c0 9-3 14-10 14M4 20l4-4"/><path d="M10 11l-1-3m4 2 2 1"/></svg>',
 '小数岛':'<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="2.5" width="16" height="19" rx="1.5"/><path d="M4 8.5h16M4 15h16M12 8.5v13"/></svg>',
 'Wonder ABC':'<svg class="abc" viewBox="0 0 30 24" aria-hidden="true"><text x="10" y="10" font-size="12" font-weight="900" font-family="Arial">B</text><text x="2" y="22" font-size="13" font-weight="900" font-family="Arial">A</text><text x="17" y="22" font-size="13" font-weight="900" font-family="Arial">C</text></svg>',
 '我的':'<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="7" r="4"/><path d="M3.5 21c.3-4.4 3.6-7 8.5-7s8.2 2.6 8.5 7z"/></svg>'};
 document.querySelectorAll('[data-shared-nav]').forEach(nav=>{const current=nav.dataset.sharedNav;nav.className='poetry-nav';nav.setAttribute('aria-label','底部导航');nav.innerHTML=Object.entries(icons).map(([name,icon])=>`<button class="poetry-nav-item" data-nav="${name}" ${name===current?'aria-current="page"':''}>${icon}<span>${name}</span></button>`).join('')});
})();

'use strict';
const {dictionary:dict,results:rows,asOf}=window.HM_DATA;
const main=document.querySelector('#main');
const e=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const known=s=>s && !/^(未注明|未披露|未知|Undisclosed)$/i.test(s);
const field=s=>known(s)?e(s):'<span class="muted">未披露</span>';
const byId=id=>dict.find(d=>d.id===id);
const external=(url,name)=>`<a href="${e(url)}" target="_blank" rel="noopener noreferrer">${e(name)} ↗</a>`;
function render(){
  const [path,query]=location.hash.slice(1).split('?');
  const route=path==='model-rank'?'model-rank':'product-rank';
  main.classList.add('rank-page');
  document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('active',a.getAttribute('href')==='#'+route));
  rankPage(route,new URLSearchParams(query));
  const tab=main.querySelector('.rank-tabs a[aria-current]');
  const sub=tab?.getAttribute('aria-label')||tab?.textContent.trim();
  document.title=(route==='model-rank'?'模型榜':'产品榜')+(sub?' · '+sub:'')+' · 黄毛 Benchmark';
}

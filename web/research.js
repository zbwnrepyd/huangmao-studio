'use strict';
const {dictionary:dict,results:rows,asOf}=window.HM_DATA;
const main=document.querySelector('#main');
const e=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const uniq=arr=>[...new Set(arr)];
const known=s=>s && !/^(未注明|未披露|未知|Undisclosed)$/i.test(s);
const field=s=>known(s)?e(s):'<span class="muted">未披露</span>';
const metricName=r=>({resolved:'解决率',p50:'50% 成功率任务时长',p80:'80% 成功率任务时长'})[r.metric];
const fmt=r=>r.value.toLocaleString('zh-CN',{maximumFractionDigits:r.unit==='%'?1:2,minimumFractionDigits:r.unit==='%'?1:0})+e(r.unit);
const label=r=>r.modelKind==='multiple'?'多模型组合':field(r.model);
const models=new Map();
for(const r of rows) if(r.modelId){
  if(!models.has(r.modelId)) models.set(r.modelId,[]);
  models.get(r.modelId).push(r);
}
const byId=id=>dict.find(d=>d.id===id);
const best=list=>[...list].sort((a,b)=>b.value-a.value);
const external=(url,name)=>`<a href="${e(url)}" target="_blank" rel="noopener noreferrer">${e(name)} ↗</a>`;
const modelLink=r=>r.modelId?`<a href="#model/${e(r.modelId)}">${label(r)}</a>`:label(r);
const opts=(values,sel)=>values.map(v=>`<option value="${e(v)}" ${sel===v?'selected':''}>${field(v)}</option>`).join('');
const empty='<p class="call">没有匹配的记录。试试清空搜索或更换条件。</p>';


function feature(){
  const data=best(rows.filter(r=>r.benchmark==='swe-verified'&&r.rawModel==='Claude 3.5 Sonnet')).reverse();
  if(data.length<2)return '';
  const diff=(data.at(-1).value-data[0].value).toFixed(1);
  return `<a class="hero" href="#model/${data[0].modelId}">
    <div><div class="kicker">读榜实例　/　SWE-bench Verified</div>
    <h2>同名 Claude 3.5 Sonnet，<br>解决率为何差了 ${diff} 个百分点？</h2>
    <p>${data.length} 次提交用了 ${uniq(data.map(r=>r.agent)).length} 种代理。版本、工具和尝试次数都可能影响分数。</p>
    <p><b>逐条查看提交条件　→</b></p></div>
    <svg class="chart" viewBox="0 0 380 163" role="img" aria-label="按解决率从低到高排列的提交">
      ${[0,25,50,75,100].map(n=>`<path d="M34 ${135-n*1.2}h342" stroke="#c6d9d0" stroke-dasharray="3 3"/><text x="28" y="${139-n*1.2}" font-size="10" text-anchor="end" fill="#526761">${n}%</text>`).join('')}
      ${data.map((r,i)=>`<rect x="${37+i*336/data.length}" y="${135-r.value*1.2}" width="${230/data.length}" height="${r.value*1.2}" rx="2" fill="${i===0||i===data.length-1?'#075e50':'#7fb4a1'}"><title>${e(r.agent)} · ${fmt(r)}</title></rect>`).join('')}
      ${[data[0],data.at(-1)].map((r,i)=>`<text x="${i?375:37}" y="${126-r.value*1.2}" text-anchor="${i?'end':'start'}" fill="#075e50" font-weight="bold" font-size="15">${fmt(r)}</text>`).join('')}
      <text x="205" y="157" text-anchor="middle" font-size="11" fill="#526761">按提交解决率排序</text>
    </svg></a>`;
}
function tile(d){
  const list=best(rows.filter(r=>r.benchmark===d.id&&r.metric!=='p80')),r=list[0];
  return `<a href="#bench/${d.id}" class="tile">
    <div class="split"><span class="tag">${e(d.domain)}</span><small>${e(d.status)}　↗</small></div>
    <h3>${e(d.name)}</h3><p>${e(d.summary)}</p>
    <div class="bottom">${r?`<div>快照最高 ${e(metricName(r))}${list.filter(x=>x.value===r.value).length>1?' · 并列':''}</div><div class="split">${label(r)} <span class="big">${fmt(r)}</span></div>`:`${e(d.org)} · 阅读五问 →`}</div></a>`;
}
function home(){
  main.innerHTML=`<div class="split"><h1>评测词典</h1><span class="muted">收录 ${dict.length} 项评测　/　${rows.length} 条成绩　/　快照 ${e(asOf)}</span></div>
    ${feature()}<div class="line filters" id="types">${['全部',...uniq(dict.map(d=>d.domain))].map(t=>`<button>${e(t)}</button>`).join('')}
    <input type="search" placeholder="搜索评测、机构" aria-label="搜索评测"><select aria-label="解读限制"><option value="">全部解读限制</option>${opts(uniq(dict.map(d=>d.status)))}</select></div>
    <div class="grid" id="cards" aria-live="polite"></div>`;
  let domain='全部';
  const show=()=>{
    const q=main.querySelector('input').value.trim().toLowerCase(),status=main.querySelector('select').value;
    main.querySelectorAll('button').forEach(b=>{b.classList.toggle('on',b.textContent===domain);b.setAttribute('aria-pressed',String(b.textContent===domain))});
    main.querySelector('#cards').innerHTML=dict.filter(d=>(domain==='全部'||domain===d.domain)&&(!status||status===d.status)&&[d.name,d.org,d.summary].join(' ').toLowerCase().includes(q)).map(tile).join('')||empty;
  };
  main.querySelectorAll('button').forEach(b=>b.onclick=()=>{domain=b.textContent;show()});
  main.querySelector('input').oninput=main.querySelector('select').onchange=show;show();
}

function board(d,params){
  const source=rows.filter(r=>r.benchmark===d.id);
  if(!source.length)return;
  const target=main.querySelector('#scores');
  function draw(){
    const version=params.get('v')||d.version,metric=params.get('m')||source[0].metric;
    const items=source.filter(r=>r.metric===metric&&r.version===version);
    const conf=uniq(items.map(r=>r.conditions)).sort((a,b)=>items.filter(r=>r.conditions===b).length-items.filter(r=>r.conditions===a).length);
    const selected=params.get('c')??conf.find(known)??'*';
    const group=best(items.filter(r=>selected==='*'||r.conditions===selected)),max=group[0]?.value||1;
    const valid=known(selected)&&selected!=='*'&&known(version);
    target.innerHTML=`<div class="line filters"><select aria-label="评测版本" data-filter="v">${opts(uniq(source.map(r=>r.version)),version)}</select>
      <select aria-label="评测指标" data-filter="m">${uniq(source.map(r=>r.metric)).map(m=>`<option value="${m}" ${m===metric?'selected':''}>${metricName({metric:m})}</option>`).join('')}</select>
      <select style="flex:1 1 310px" data-filter="c" aria-label="测试条件"><option value="*" ${selected==='*'?'selected':''}>所有条件 · 仅供查阅</option>${opts(conf,selected)}</select></div>
      <p class="${valid?'muted':'warn'}">${group.length} 条记录　${valid?'已按相同公开配置筛选，未披露的设置仍可能不同。':'条件不同或缺失，不做横向排名。'}点击数值查看日期和出处。</p>
      <div class="score head"><b>模型</b><b>${metric==='resolved'?'解决率':'时长'}</b><b>条件</b><b>${d.id==='swe-verified'?'榜单记录':'模型发布'}</b></div>
      ${group.map((r,i)=>`<div class="result"><div class="score"><strong>${modelLink(r)}</strong>
      <button class="expand" aria-expanded="false">${fmt(r)}<span class="bar"><i style="width:${100*r.value/max}%"></i></span></button>
      <div><button class="tag" data-group="${i}" title="${e(r.conditions)}">${field(r.agent.split(' / ')[0])}${r.conditions.includes('reasoning_effort=')?' · '+e(r.conditions.split('reasoning_effort=')[1].split(' / ')[0]):''}</button></div>
      <small>${field(r.date)}</small></div>
      <div hidden class="call">${field(r.rawModel)} · ${field(r.version)}<br>完整条件　${field(r.conditions)}<br>评测 ${field(r.evaluatedAt)}　模型发布 ${field(r.modelReleasedAt)}${r.dateKind==='source_record'?'　榜单记录 '+field(r.date):''}<br>${external(r.source,'来源榜单')}　${e(r.entry)}</div></div>`).join('')||empty}`;
    const set=(k,v)=>{if(k!=='c')params.delete('c');params.set(k,v);draw()};
    target.querySelectorAll('select').forEach(s=>s.onchange=()=>set(s.dataset.filter,s.value));
    target.querySelectorAll('.result').forEach(el=>el.onclick=ev=>{
      if(ev.target.closest('a'))return;
      const button=ev.target.closest('[data-group]');
      if(button){set('c',group[button.dataset.group].conditions);target.scrollIntoView();return}
      const info=el.lastElementChild;info.hidden=!info.hidden;el.querySelector('.expand').setAttribute('aria-expanded',String(!info.hidden));
    });
  }
  draw();if(params.has('c'))target.scrollIntoView();
}
function benchmark(d,params){
  const list=rows.filter(r=>r.benchmark===d.id),questions=['测什么','谁测的','和谁比','现实里等于什么','可信吗'];
  main.innerHTML=`<div class="split"><a href="#home">← 评测词典</a>${list.length?'<button id="jump">查看成绩 ↓</button>':''}</div>
    <h1>${e(d.name)}</h1><p class="muted">${e(d.org)}　·　版本 ${e(d.version)}　·　${list.length?'数据快照 '+e(asOf):'仅收录解读'}</p>
    <p class="line">${external(d.url,'原始资料')} ${d.extra.map(x=>external(x.url,x.label)).join(' ')}</p>
    <h2>黄毛五问</h2><div class="qa">${d.questions.map((q,i)=>{
      const tag=i<3?'article':'aside';
      return `<${tag} class="${i===3?'call':i===4?'warn':''}"><h3><span>0${i+1}</span>${questions[i]}</h3>${e(q)}</${tag}>`;
    }).join('')}</div>
    ${list.length?'<div class="split" id="board"><h2>跑分记录</h2><a href="#compare?benchmark='+d.id+'">比较两款模型 →</a></div><div id="scores"></div>':'<p class="call">尚未收录结构化成绩，可先查阅上方原始资料。</p>'}`;
  if(list.length)main.querySelector('#jump').onclick=()=>main.querySelector('#board').scrollIntoView();
  board(d,params);
}

const company={anthropic:'Anthropic',openai:'OpenAI',google:'Google',alibaba:'阿里巴巴',deepseek:'DeepSeek',moonshot:'月之暗面',bytedance:'字节跳动',zhipu:'智谱',minimax:'MiniMax',meta:'Meta',mistral:'Mistral'};
const identity=list=>list.find(r=>r.benchmark==='metr-horizon')||list[0];
function library(){
  main.innerHTML=`<div class="split"><h1>模型库</h1><a class="solid" href="#compare">对比模型 →</a></div>
    <p>精确匹配的版本可以跨榜查阅。其余名称按原榜单单列，保留版本疑点。</p>
    <div class="line filters"><input type="search" placeholder="搜索名称、别名" style="margin:0" aria-label="搜索名称、别名">
    <select aria-label="匹配状态"><option value="">全部模型</option><option value="mapped">已核对别名</option><option value="unmapped">仅原榜名称</option></select>
    <span class="muted" id="total"></span></div><div class="grid" id="cards"></div>`;
  const show=()=>{
    const q=main.querySelector('input').value.trim().toLowerCase(),kind=main.querySelector('select').value;
    const filtered=[...models.values()].filter(list=>(!kind||kind===list[0].modelKind)&&list.some(r=>[r.model,r.rawModel,r.companyId].join(' ').toLowerCase().includes(q)))
      .sort((a,b)=>a[0].modelKind.localeCompare(b[0].modelKind)||b.length-a.length);
    main.querySelector('#total').textContent=filtered.length+' 个名称';
    main.querySelector('#cards').innerHTML=filtered.map(list=>{
      const r=identity(list);
      return `<a class="tile" href="#model/${r.modelId}"><div class="split"><span class="tag">${company[r.companyId]||'仅原榜名称'}</span><small>${list.length} 条成绩 ↗</small></div><h3>${label(r)}</h3>
      <p>${uniq(list.map(x=>byId(x.benchmark).name)).map(e).join(' · ')}</p>
      <div class="bottom">模型发布 ${field(r.modelReleasedAt)}</div></a>`;
    }).join('')||empty;
  };
  main.querySelector('input').oninput=main.querySelector('select').onchange=show;show();
}
function trend(list){
  const base=list.find(r=>r.metric==='p50');
  if(!base?.familyId||!known(base.conditions))return '';
  const same=rows.filter(r=>r.familyId===base.familyId&&r.metric==='p50'&&r.version===base.version&&r.conditions===base.conditions);
  const dated=same.filter(r=>r.modelReleasedAt).sort((a,b)=>a.modelReleasedAt.localeCompare(b.modelReleasedAt));
  const start=Date.parse(dated[0]?.modelReleasedAt),duration=Date.parse(dated.at(-1)?.modelReleasedAt)-start;
  if(!duration)return '<p class="muted">同系列、同条件且有发布日期的记录不足，暂不绘图。</p>';
  const max=Math.max(...dated.map(r=>r.value))||1;
  const coords=dated.map(r=>[50+490*(Date.parse(r.modelReleasedAt)-start)/duration,165-r.value*130/max]);
  return `<h2>同系列变化 · METR 50% 成功率</h2><p class="muted">按模型发布日期排列，纵轴为人类任务时长（分钟）。仅显示相同公开配置。</p>
    <svg class="chart" style="max-width:640px" viewBox="0 0 595 200" role="img" aria-label="同系列任务时长，精确值见图下">
    <path d="M50 35V165H540" stroke="#b2c9bc" fill="none"/><text x="5" y="40" font-size="12">${max.toFixed(1)}</text><text x="30" y="165" font-size="12">0</text>
    ${!same.every(r=>r.modelReleasedAt)?'':`<polyline points="${coords.map(p=>p.join(',')).join(' ')}" fill="none" stroke="#609d88" stroke-width="2"/>`}
    ${coords.map(([x,y],i)=>`<circle cx="${x}" cy="${y}" r="5" fill="#075e50"><title>${label(dated[i])} · ${fmt(dated[i])}</title></circle>`).join('')}
    <g font-size="12"><text x="50" y="187">${e(dated[0].modelReleasedAt)}</text><text x="540" y="187" text-anchor="end">${e(dated.at(-1).modelReleasedAt)}</text></g></svg>
    ${[...dated,...same.filter(r=>!r.modelReleasedAt)].map(r=>`<div class="split read">${modelLink(r)} <span class="muted">发布 ${field(r.modelReleasedAt)}　${fmt(r)}</span></div>`).join('')}`;
}
function modelPage(list){
  const r=identity(list),peer=r.modelId==='gpt-5-2'?'claude-opus-4-5':'gpt-5-2';
  main.innerHTML=`<div class="split"><a href="#models">← 模型库</a><a class="solid" href="#compare?models=${r.modelId},${peer}&benchmark=${r.benchmark}">加入对比 →</a></div>
    <h1>${label(r)}</h1><p>所属公司 ${field(company[r.companyId])}　·　模型发布 ${field(r.modelReleasedAt)}</p>
    ${r.modelKind==='unmapped'?'<p class="warn">按榜单原名聚合，具体模型版本未经核对。请勿把同名提交视为同一版本。</p>':''}
    <details><summary>跨信源别名</summary>${uniq(list.map(x=>`<p>${e(byId(x.benchmark).name)}　${field(x.rawModel)}</p>`)).join('')}</details>
    ${uniq(list.map(x=>x.benchmark)).map(id=>`<h2><a href="#bench/${id}">${e(byId(id).name)} ↗</a></h2>
    ${list.filter(x=>x.benchmark===id).map(x=>`<article class="result" style="padding:15px 0 15px 12px">
      <div class="split"><strong>${metricName(x)}　<span class="big">${fmt(x)}</span></strong>
      <small>${x.dateKind==='source_record'?'榜单记录':'模型发布'} ${field(x.date)}　评测 ${field(x.evaluatedAt)}</small></div>
      <a style="display:inline-block;margin:9px 0" class="tag" href="#bench/${id}?${e(new URLSearchParams({v:x.version,m:x.metric,c:x.conditions}))}">${field(x.version)} · ${field(x.conditions)}　查看同条件 →</a>
      <div class="muted">${external(x.source,'原始榜单')}　${e(x.entry)}</div></article>`).join('')}`).join('')}
      ${trend(list)}`;
}
function render(){
  document.querySelector('#asof').textContent='数据快照　'+asOf;
  const [path,query]=location.hash.slice(1).split('?'),[route,id]=path.split('/'),params=new URLSearchParams(query);
  const bench=route==='bench'&&byId(id),model=route==='model'&&models.get(id);
  const active=['model-rank','product-rank'].includes(route)?route:route==='compare'?'compare':model||route==='models'?'models':'home';
  document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('active',a.getAttribute('href')==='#'+active));
  window.scrollTo(0,0);
  if(route==='model-rank'||route==='product-rank')rankPage(route,params);
  else if(bench)benchmark(bench,params);
  else if(model)modelPage(model);
  else if(route==='models')library();
  else if(route==='compare')main.innerHTML=compare(params);
  else if(!path||path==='home')home();
  else main.innerHTML='<h1>未收录此条目</h1><a href="#home">返回评测词典</a>';
  const sub=main.querySelector('.rank-tabs a[aria-current]')?.firstChild.textContent.trim();
  const title=(main.querySelector('h1')?.textContent||'评测词典')+(sub?' · '+sub:'');
  document.title=title+' · 黄毛 Benchmark';
  /*__NOTE_HOOK__*/
}

function historicalRank(route,category,params){
  const s=category.study, selected=Number(params.get('metric'));
  const idx=Number.isInteger(selected)&&s.metrics[selected]?selected:0;
  const metric=s.metrics[idx], value=r=>r[idx+1], data=[...s.entries].sort((a,b)=>value(b)-value(a));
  const show=(r,i)=>r[i+1].toFixed(s.metrics[i].digits)+e(s.metrics[i].unit);
  const related=byId(category.benchmark);
  document.querySelector('#asof').textContent='历史样本　·　非实时排名';
  main.innerHTML+=`<div class="split"><h2>${e(s.name)}</h2>${external(s.source,'查看原表')}</div>
    <p class="muted">历史样本　·　${e(s.credit)}</p>
    <p>${e(s.config)}</p>
    ${s.metrics.length>1?'<div class="rank-tabs">'+s.metrics.map((m,i)=>
      `<a href="#${route}?category=${category.id}&metric=${i}" ${idx===i?'aria-current="true"':''}>${e(m.label)}</a>`).join('')+'</div>':''}
    <p class="call">${e(s.note)}</p>
    <div class="split"><strong>${data.length} 条记录　·　${e(metric.label)}</strong>
      ${related?`<a href="#bench/${related.id}">评测词典 · ${e(related.name)} →</a>`:''}</div>
    <div class="ranking">${data.map(r=>{
      const pos=data.findIndex(x=>value(x)===value(r))+1;
      const other=s.metrics.map((m,i)=>i===idx?'':e(m.label)+' '+show(r,i)).filter(Boolean).join(' · ');
      return `<details><summary><span class="muted">${String(pos).padStart(2,'0')}</span>
        <span>${e(r[0])}<small>${other||'展开查看测试条件'}</small>
        <i style="width:${100*value(r)/Math.max(1,value(data[0]))}%"></i></span><span class="big">${show(r,idx)}</span></summary>
        <p>${e(s.config)}　·　评测日期未披露</p><small>${external(s.source,s.credit)}</small></details>`;
    }).join('')}</div><p class="muted">仅在所列样本内排序。横条以本组最高值为基准，日期以原表版本标识为准。</p>`;
}

function rankPage(route,params){
  const isModel=route==='model-rank', kind=isModel?'model':'product';
  const groups=window.HM_DATA.boards[kind], categories=window.HM_DATA.categories[kind];
  const title=isModel?'模型能力榜':'产品实测榜';
  const selected=Number(params.get('group'));
  const category=categories.find(c=>c.id===params.get('category'))||
    categories.find(c=>c.groups?.includes(selected))||categories[0];
  main.innerHTML=`<div class="kicker">黄毛研究档案　/　${isModel?'01　MODEL':'02　PRODUCT'}</div>
    <h1>${title}</h1>
    <div class="rank-tabs" role="group" aria-label="${isModel?'按能力分类':'按场景分类'}">${categories.map(c=>
      `<a href="#${route}?category=${c.id}" ${c===category?'aria-current="true"':''}>${e(c.name)}
       <small>${c.study?'历史样本':c.groups.length+' 组条件'}</small></a>`).join('')}</div>
    <p class="rank-question">${e(category.question)}</p>`;
  if(category.study)return historicalRank(route,category,params);
  const indices=category.groups;
  if(!indices.length){main.innerHTML+='<p class="warn">目前没有两个对象满足分组条件。</p>';return;}
  const idx=indices.includes(selected)?selected:indices[0];
  const g=groups[idx], data=g.rows.map(i=>rows[i]), first=data[0];
  const caption=x=>[byId(x.benchmark).name,x.version,metricName(rows[x.rows[0]]),x.label].join(' · ');
  const max=Math.max(data[0].value,1);
  const note=isModel?'按公开配置分组。未披露的测试细节仍可能影响结果，接近的分数不足以证明能力有差距。':'每行代表一次系统提交。同一产品可以搭配多个模型。多次尝试的具体预算可能不同，结果不能直接推断产品日常体验。';
  main.innerHTML+=`<h2><label for="group">选择比较条件</label></h2>
    <select id="group">${indices.map(i=>`<option value="${i}" ${i===idx?'selected':''}>${e(caption(groups[i]))}</option>`).join('')}</select>
    <p class="call">${e(g.label)}<br>${note}</p>
    <div class="split"><strong>${data.length} 条提交　·　${metricName(first)}</strong><a href="#bench/${g.benchmark}">读懂 ${e(byId(g.benchmark).name)} →</a></div>
    <div class="ranking">${data.map((r,i)=>{
      const position=data.findIndex(x=>x.value===r.value)+1;
      const model=r.modelKind==='multiple'?'多模型组合':field(r.model);
      return `<details><summary><span class="muted">${String(position).padStart(2,'0')}</span>
        <span>${isModel?model:field(r.product)}<small>${isModel?'展开查看测试条件':model+' · 展开查看配置'}</small>
        <i style="width:${100*r.value/max}%"></i></span><span class="big">${fmt(r)}</span></summary>
        <p>底层模型　${modelLink(r)}　·　${r.dateKind==='model_release'?'模型发布':'榜单记录'} ${field(r.date)}</p>
        <p>测试配置　${field(r.conditions)}</p><p>评测日期　${field(r.evaluatedAt)}　·　独立复测情况未披露</p>
        <small>${external(r.source,'查看原榜')}　${e(r.entry)}</small></details>`;
    }).join('')}</div><p class="muted">快照 ${e(asOf)}　·　仅含已收录且满足分组条件的提交。横条以本组最高值为基准，按原值并列排名。</p>`;
  main.querySelector('#group').onchange=ev=>location.hash=route+'?category='+category.id+'&group='+ev.target.value;
}

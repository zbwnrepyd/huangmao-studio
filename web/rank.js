// 快照分组和历史样本共用展示逻辑，始终保留原始名次与证据。
const companies={anthropic:'Anthropic',google:'Google',openai:'OpenAI',minimax:'MiniMax',
  zhipu:'智谱',deepseek:'DeepSeek',moonshot:'月之暗面',bytedance:'字节跳动',
  alibaba:'阿里巴巴',meta:'Meta',mistral:'Mistral AI'};

function rankIcon(type){
  const shapes={
    down:'M6 9l6 6 6-6',right:'M9 6l6 6-6 6',
    search:'M16 16l5 5 M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0',
    info:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M12 11v5 M12 7.5v.4',
    sort:'M12 4v16 M6 14l6 6 6-6',
    filter:'M3 7h4m4 0h10M3 17h11m4 0h3 M11 7a2 2 0 1 1-4 0 2 2 0 1 1 4 0 M18 17a2 2 0 1 1-4 0 2 2 0 1 1 4 0'
  };
  return `<svg aria-hidden="true" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${shapes[type]}"/></svg>`;
}

function groupLabel(group,kind){
  if(group.benchmark==='metr-horizon')
    return group.label.split(' / ')[0]+' · 成功率 '+group.metric.slice(1)+'%';
  if(kind==='product')return group.scope.endsWith(' 1')?'单次尝试':'多次尝试（至少 2 次）';
  return group.label.replace(/\s*·\s*/g,' · ').replace('尝试 1 次','单次尝试')
    .replace(/推理强度 (高|中|低|未披露)$/,'推理强度$1');
}

function rankTime(minutes){
  if(minutes<1)return Number((minutes*60).toFixed(1))+' 秒';
  if(minutes<60)return Number(minutes.toFixed(2))+' 分钟';
  const whole=Math.round(minutes),rest=whole%60;
  return Math.floor(whole/60)+' 小时'+(rest?' '+rest+' 分':'');
}

function rankData(category,groups,idx,kind){
  const study=category.study, isModel=kind==='model';
  if(study){
    const metric=study.metrics[idx];
    return study.entries.map(([full,...scores])=>{
      const [name,version]=full.split(' · ');
      const secondary=study.metrics.map((m,i)=>i===idx?'':m.label+' '+scores[i].toFixed(m.digits)+m.unit).filter(Boolean);
      return {name,value:scores[idx],display:scores[idx].toFixed(metric.digits)+metric.unit,
        sub:version?'版本 '+version:secondary.join(' · '),source:study.source,config:study.config,
        info:[['原表名称',full],['评测来源',study.credit],['测试条件',study.config],
          ...study.metrics.map((m,i)=>[m.label,scores[i].toFixed(m.digits)+m.unit])]};
    }).sort((a,b)=>b.value-a.value);
  }
  return groups[idx].rows.map(index=>{
    const r=rows[index], company=companies[r.companyId]||'';
    const model=r.modelKind==='multiple'?'多模型组合':known(r.model)?r.model:'模型未披露';
    const sub=isModel?[company,r.modelReleasedAt?'发布 '+r.modelReleasedAt:''].filter(Boolean).join(' · '):model;
    return {name:isModel?r.model:r.product,sub,value:r.value,
      display:r.unit==='分钟'?rankTime(r.value):r.value.toLocaleString('zh-CN',{minimumFractionDigits:r.unit==='%'?1:0,maximumFractionDigits:2})+r.unit,
      source:r.source,raw:r,info:[['底层模型',model],['原始成绩',r.value+' '+r.unit],['测试配置',r.conditions],
        [r.dateKind==='model_release'?'模型发布':'榜单记录',r.date],['评测日期',r.evaluatedAt],['原始编号',r.entry]]};
  });
}

function rankLead(category,data,idx,kind,group){
  const first=data[0], name=e(first.name), top='<b>'+e(first.display)+'</b>';
  const n=data.filter(r=>r.value===first.value).length;
  if(n>1){
    const context=category.id==='office'?'在表格任务测试中，':category.id==='audio'?'在音乐片段盲听中，':'';
    return `${context}本组有 ${n} 条记录并列第一，成绩均为 ${top}。`;
  }
  switch(category.id){
    case 'coding': {
      const gap=data[1]?Number((first.value-data[1].value).toFixed(2)):0;
      if(kind==='product')return `${name} 在本组排名第一，问题解决率为 ${top}。`;
      return `${name} 解决了 ${top} 的代码问题${gap>0?'，比第二名高 '+gap+' 个百分点':''}。`;
    }
    case 'long':return `专家约需 ${top} 完成的任务，${name} 的预计成功率为 ${group.metric.slice(1)}%。`;
    case 'research':return idx===0?`${name} 的报告综合分最高，得到 ${top}。`:`${name} 的引用准确率最高，达到 ${top}。`;
    case 'browser':return `在真实网站上，${name} 完成了 ${top} 的指定任务。`;
    case 'office':return `在表格任务测试中，${name} 的${e(category.study.metrics[idx].label)}为 ${top}，排名第一。`;
    case 'audio':return `在音乐片段盲听中，${name} 的${e(category.study.metrics[idx].label)}为 ${top}，排名第一。`;
    default:return `这组测试中，${name} 排名第一，成绩为 ${top}。`;
  }
}

function rankMethod(category,kind,group,metric,source){
  const s=category.study, long=category.id==='long', dictionary=byId(category.benchmark);
  const coding=kind==='model'?'固定编程工具和已披露的配置，比较模型解决真实代码问题的比例。':
    '每行对应一套产品和模型的提交。同一产品搭配不同模型，成绩会不同。';
  const task=long?'按人类专家完成任务所需的时间衡量任务难度。成功率相同时，数值越大，模型能应付的任务越长。':coding;
  const limit=long?'这里的分钟数指专家耗时。模型实际运行多久，需要另查运行记录。':
    kind==='model'?'榜单看的是特定工具下的表现。小幅分差可能受测试波动影响。':'多次尝试的预算可能不同。要判断是否划算，还需核对价格和重试成本。';
  return `<section class="rank-method" id="rank-method" hidden>
    <h2>这张榜怎么看</h2>
    <dl>${[
      ['测什么',s?category.question:task],
      ['谁测的',s?s.credit:long?'METR 评测团队':'SWE-bench 收录的各团队提交，独立复测情况未披露。'],
      ['比较条件',s?s.config:groupLabel(group,kind)],
      ['怎么排',metric+'从高到低排列，原始值相同则并列。搜索和重排保留组内名次。'],
      ['怎么看分差',s?s.note:limit]
    ].map(([a,b])=>`<div><dt>${e(a)}</dt><dd>${e(b)}</dd></div>`).join('')}</dl>
    ${dictionary?`<p>${e(dictionary.summary)}</p>${dictionary.questions.map(q=>`<p>${e(q)}</p>`).join('')}`:''}${external(source,'查看原始评测')}
    </section>`;
}

function rankRow(item,position,scale,kind){
  return `<details class="rank-row${position===1?' leading':''}"><summary>
    <span class="ordinal">${String(position).padStart(2,'0')}</span>
    <span class="rank-name">${e(item.name)}${item.sub?`<small>${e(item.sub).replace(/发布 (\d{4}-\d{2}-\d{2})$/, '<span style="white-space:nowrap">发布 $1</span>')}</small>`:''}</span>
    <span class="rank-score"><span class="track" aria-hidden="true"><i style="width:${100*item.value/scale}%"></i></span>
      <strong>${e(item.display)}</strong></span>${rankIcon('down')}</summary>
    <div class="rank-proof"><dl>${item.info.map(([a,b])=>`<div><dt>${e(a)}</dt><dd>${field(b)}</dd></div>`).join('')}</dl>
    ${external(item.source,'核对原表')}</div></details>`;
}

// 分类名以读者的使用场景呈现，数据仍来自对应评测组。
function rankCategoryName(c,kind){
  const labels=kind==='model'?{coding:'编程能力',long:'长任务',reasoning:'科学推理',knowledge:'学科知识',multimodal:'看图解题',office:'办公能力',audio:'音频生成'}:
    {coding:'编程工具',research:'深度研究工具',browser:'浏览器智能体',office:'办公工具',audio:'音频生成'};
  return labels[c.id]||c.name;
}
function rankNews(kind,category){
  const news=(Array.isArray(window.HM_DATA.news)?window.HM_DATA.news:[])
    .filter(n=>n.kind===kind&&(category==='overall'||n.category===category));
  if(!news.length)return '';
  const route=kind+'-rank';
  const item=n=>`<details class="news-item"><summary><time>${e(n.date)}</time><span>${e(n.title)}</span></summary><p>${e(n.summary)}</p><div>${e(n.source||'来源未注明')} · ${/^https?:\/\//i.test(n.url||'')?external(n.url,'阅读原文'):''} ${n.category!==category?`<a href="#${route}${n.category==='overall'?'':'?category='+encodeURIComponent(n.category)}">查看对应榜单 →</a>`:''}</div></details>`;
  return `<section class="rank-news"><h2>相关动态 <small>报道日期</small></h2>${item(news[0])}${news.length>1?`<div class="news-desktop">${news.slice(1).map(item).join('')}</div><details class="news-more"><summary>更多动态（${news.length-1}）</summary>${news.slice(1).map(item).join('')}</details>`:''}</section>`;
}
function bindRankList(data,metric,count){
  const body=main.querySelector('.rank-body'),items=Array.from(body.children),search=main.querySelector('.rank-find input');
  const empty=main.querySelector('.rank-empty'),order=main.querySelector('.rank-order');
  const normalize=v=>v.toLowerCase().replace(/[\s._-]+/g,'');
  function filter(){
    const key=normalize(search.value);let found=0;
    items.forEach((item,i)=>{item.hidden=!normalize(data[i].name+' '+data[i].sub).includes(key);if(!item.hidden)found++;});
    main.querySelector('.rank-count').textContent=key?found+' / '+count:count;empty.hidden=found>0;
  }
  search.oninput=filter;
  empty.querySelector('button').onclick=()=>{search.value='';filter();search.focus();};
  order.onclick=()=>{
    const asc=order.classList.toggle('ascending');
    order.setAttribute('aria-label',metric+(asc?'升序，切换降序':'降序，切换升序'));
    const indices=items.map((_,i)=>i).sort((a,b)=>(asc?1:-1)*(data[a].value-data[b].value));
    body.replaceChildren(...indices.map(i=>items[i]));
  };
}
function rankOverall(kind){
  const overall=window.HM_DATA.overall?.[kind];
  if(!overall?.entries?.length){main.querySelector('.method-toggle').hidden=true;main.insertAdjacentHTML('beforeend','<p class="call">综合榜数据暂未收录。</p>');return;}
  document.querySelector('#asof').textContent='评测发布 '+overall.date;
  const model=kind==='model',digits=model?0:1,unit=model?' 分':'%';
  const data=overall.entries.map(([name,sub,value])=>{
    const rounded=Number(Number(value).toFixed(digits));
    const parts=(sub||'').split(' · '), interval=!model?parts.find(p=>p.startsWith('95% 区间')):null;
    return {name,sub:interval?parts.filter(p=>p!==interval).join(' · '):sub,value:rounded,display:rounded.toFixed(digits)+unit,source:overall.url,
      info:[...(interval?[['95% 区间',interval.replace('95% 区间 ','')]]:[]),['评测',overall.benchmark],['指标',overall.metric],['评测发布',overall.date],['来源',overall.source],['说明',overall.note]]};
  }).sort((a,b)=>b.value-a.value);
  const first=data[0],winners=data.filter(x=>x.value===first.value),count='节选 '+data.length+' 款'+(model?'模型':'产品');
  let position=0;
  const list=data.map((item,i)=>{if(!i||data[i-1].value!==item.value)position=i+1;return rankRow(item,position,Math.max(100,first.value),kind);}).join('');
  const names=winners.map(x=>e(x.name)).join('、'), place=winners.length>1?'并列第一':'排名第一';
  const lead=model?`${names} 以 <b>${e(first.display)}</b>${place}。`:`${names} 完成了 <b>${e(first.display)}</b> 的任务，${place}。`;
  main.insertAdjacentHTML('beforeend',`<section class="rank-method" id="rank-method" hidden><h2>这张榜怎么看</h2><dl>
    <div><dt>评测</dt><dd>${e(overall.benchmark)}</dd></div><div><dt>指标边界</dt><dd>${e(overall.note)}</dd></div><div><dt>来源</dt><dd>${e(overall.source)}</dd></div><div><dt>排名</dt><dd>按展示成绩从高到低排列，相同成绩并列。</dd></div></dl>${external(overall.url,'查看原榜')}</section>
    <section class="rank-intro overall-intro"><div class="rank-context"><strong>${model?'模型综合榜':'个人助手综合榜'}</strong><span>${e(overall.benchmark)}</span></div><p>${lead}</p></section>
    <div class="overall-layout"><div class="overall-board"><div class="rank-tools"><div><span class="rank-count">${count}</span></div><label class="rank-find">${rankIcon('search')}<input type="search" placeholder="搜索${model?'模型':'产品'}" aria-label="搜索${model?'模型':'产品'}" autocomplete="off"></label></div>
    <div class="ranking"><div class="rank-head"><span>名次</span><span>${model?'模型':'产品'}</span><button class="rank-order" aria-label="按${e(overall.metric)}排序"><span class="metric-wide">${e(overall.metric)}</span><span class="metric-compact">${model?'综合分':'完成率'}</span>${rankIcon('sort')}</button></div><div class="rank-body">${list}</div><div class="rank-empty" hidden>本组没有匹配项。<button>清空搜索</button></div></div><div class="rank-end"><span>${e(overall.source)}</span>${external(overall.url,'查看原榜')}</div></div>${rankNews(kind,'overall')}</div>`);
  const toggle=main.querySelector('.method-toggle'),method=main.querySelector('#rank-method');
  toggle.onclick=()=>{method.hidden=!method.hidden;toggle.setAttribute('aria-expanded',String(!method.hidden));};
  bindRankList(data,overall.metric,count);
}

function rankPage(route,params){
  const model=route==='model-rank',kind=model?'model':'product';
  const groups=window.HM_DATA.boards[kind], categories=window.HM_DATA.categories[kind];
  const selected=params.has('group')?Number(params.get('group')):null;
  const c=categories.find(c=>c.id===params.get('category'))||
    (selected!==null?categories.find(c=>c.groups?.includes(selected)):null);
  const s=c?.study, title=model?'模型榜':'产品榜', target=model?'模型':'产品';
  const url=c?'#'+route+'?category='+c.id:'#'+route;
  document.querySelector('#asof').textContent='快照 '+asOf;
  main.innerHTML=`<div class="rank-heading"><h1>${title}</h1>
    <button class="method-toggle" aria-controls="rank-method" aria-expanded="false">${rankIcon('info')}排名说明</button></div>
    <div class="rank-tabs" role="group" aria-label="${model?'选择使用场景':'选择产品形态'}"><a href="#${route}" ${!c?'aria-current="true"':''}>综合</a>${categories.map(item=>
      `<a href="#${route}?category=${item.id}" aria-label="${e(rankCategoryName(item,kind))}" ${item===c?'aria-current="true"':''}><span class="tab-full">${e(rankCategoryName(item,kind))}</span><span class="tab-short" aria-hidden="true">${e((model?{coding:'编程',long:'长任务',reasoning:'科研',knowledge:'问答',multimodal:'看图',office:'办公',audio:'音频'}:{coding:'编程工具',research:'深度研究',browser:'浏览器',office:'办公',audio:'音频'})[item.id]||item.name)}</span></a>`).join('')}</div>`;
  if(!c){
    rankOverall(kind);
    return;
  }
  const studyDate=s?.date?(c.id==='audio'?'数据快照 ':'评测发布 ')+s.date:'历史样本';
  document.querySelector('#asof').textContent=s?studyDate:'快照 '+asOf;
  if(!s&&!c.groups.length){
    main.querySelector('.method-toggle').hidden=true;
    main.insertAdjacentHTML('beforeend','<p class="call">当前没有两条符合相同条件的成绩。</p>');return;
  }
  const requested=Number(params.get('metric'));
  const idx=s?(Number.isInteger(requested)&&s.metrics[requested]?requested:0)
    :(c.groups.includes(selected)?selected:c.groups[0]);
  const group=s?null:groups[idx], data=rankData(c,groups,idx,kind), long=c.id==='long';
  const metric=s?s.metrics[idx].label:(long?'任务时长':'问题解决率');
  const benchmark=s?s.name:byId(c.benchmark).name;
  const scope=s?s.credit:groupLabel(group,kind);
  const shortMetric=({ '问题解决率':'解决率','RACE 报告综合分':'综合分','FACT 引用准确率':'引用准确率','答题准确率':'准确率','任务成功率':'成功率' })[metric]||metric;
  const archiveTag=s?`<span class="historical">${e(studyDate)}</span>`:'';
  const count=c.id==='browser'?data.length+' 套系统':s||model?data.length+' 个'+target:data.length+' 条提交';
  const choices=s?s.metrics.map((_,i)=>i):c.groups;
  const controls=choices.length===1?'':choices.length===2&&(c.id==='research'||!s&&!model)?
    `<div class="rank-switch">${choices.map(i=>`<a ${idx===i?'aria-current="true"':''} href="${url}&${s?'metric':'group'}=${i}">${s?['报告质量','引用准确率'][i]:groups[i].scope.endsWith(' 1')?'单次尝试':'多次尝试'}</a>`).join('')}</div>`:
    `<label class="rank-select">${rankIcon('filter')}切换条件 ${rankIcon('down')}
      <select id="group" aria-label="切换比较条件">${choices.map(i=>`<option value="${i}" ${i===idx?'selected':''}>${e(s?s.metrics[i].label:groupLabel(groups[i],kind))}（${s?s.entries.length:groups[i].rows.length} 条）</option>`).join('')}</select></label>`;
  const scale=long?Math.max(data[0].value,0.000001):100;
  let position=0;
  const list=data.map((item,i)=>{
    if(!i||data[i-1].value!==item.value)position=i+1;
    return rankRow(item,position,scale,kind);
  });
  main.insertAdjacentHTML('beforeend',rankMethod(c,kind,group,metric,data[0].source)+`
    <section class="rank-intro">
      <div class="rank-context"><strong>${e(rankCategoryName(c,kind))}${model&&rankCategoryName(c,kind)!==c.name?' · '+e(c.name):''}</strong></div>
      <div class="rank-context">${archiveTag}<strong>${e(benchmark)}</strong><span>${e(scope)}</span></div>
      <p>${rankLead(c,data,idx,kind,group)}</p>
      ${long?'<small>时长指专家用时。模型实际运行多久，需另查记录。</small>':''}
    </section>
    <div class="rank-tools"><div>${controls}<span class="rank-count">${count}</span></div>
      <label class="rank-find">${rankIcon('search')}<input type="search" placeholder="搜索${target}" aria-label="搜索${target}" autocomplete="off"></label>
    </div>
    <div class="ranking"><div class="rank-head"><span>名次</span><span>${model?'模型':s?'产品 / 系统':'产品与底层模型'}</span>
      <button class="rank-order" aria-label="按${e(metric)}排序"><span class="metric-wide">${e(metric)}</span><span class="metric-compact">${e(shortMetric)}</span>${rankIcon('sort')}</button></div>
    <div class="rank-body">${list.join('')}</div>
    <div class="rank-empty" hidden>本组没有匹配项。<button>清空搜索</button></div></div>
    <div class="rank-end"><span>${s?(s.date?e(studyDate)+' · 仅展示原表节选。':'仅展示原表节选，未随产品版本更新。'):'快照 '+e(asOf)+' · 仅收录本组可比提交。'}</span>
    ${external(data[0].source,'查看原表')}</div>${rankNews(kind,c.id)}`);
  const select=main.querySelector('#group');
  if(select)select.onchange=()=>location.hash=url+(s?'&metric=':'&group=')+select.value;
  const toggle=main.querySelector('.method-toggle'),method=main.querySelector('#rank-method');
  toggle.onclick=()=>{method.hidden=!method.hidden;toggle.setAttribute('aria-expanded',String(!method.hidden));};
  bindRankList(data,metric,count);
  /*__RANK_SAMPLE__*/
}

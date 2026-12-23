function compareRecords(modelId, benchmark) {
  const groups = new Map();
  for (const row of models.get(modelId) || []) {
    if (row.benchmark !== benchmark) continue;
    // METR 的两个成功率档位共用一条记录标识，最后一段是指标。
    const id = benchmark === 'metr-horizon' ? row.entry.replace(/:p(?:50|80)$/, '') : row.entry;
    if (!groups.has(id)) groups.set(id, { id, sample: row, metrics: new Map() });
    groups.get(id).metrics.set(row.metric, row);
  }
  return [...groups.values()].sort((a, b) =>
    (b.sample.date || '').localeCompare(a.sample.date || '') || a.id.localeCompare(b.id)
  );
}

function compareKnown(value) {
  const text = value?.trim();
  return Boolean(text) && !/^(未注明|未披露|未知|待核实|unknown|n\/a)$/i.test(text);
}

function compareWarnings(left, right) {
  if (!left || !right) return ['至少一侧缺少这一指标的记录'];
  const fields = [
    ['version', '版本'], ['agent', '代理或配置'], ['conditions', '测试条件'], ['unit', '单位'],
  ];
  return fields.flatMap(([field, name]) => {
    if (!compareKnown(left[field]) || !compareKnown(right[field])) return [`${name}未完整披露`];
    return left[field] === right[field] ? [] : [`${name}不同`];
  });
}

function compare(params) {
  if (!models.size) return '<h1>跑分对比</h1><p>暂无可选模型。</p>';
  const preferred = ['gpt-5-2', 'claude-opus-4-5'];
  const requested = (params.get('models') || '').split(',');
  if (requested.some(id => id && !models.has(id))) {
    return '<h1>模型未收录</h1><p>链接里的模型已失效。<a href="#compare">重新选择</a></p>';
  }
  const available = [...models.keys()];
  const modelIds = preferred.map((id, index) => {
    if (models.has(requested[index])) return requested[index];
    return models.has(id) ? id : available[index] || available[0];
  });
  const benchmarks = ['metr-horizon', 'swe-verified'];
  const requestedBenchmark = params.get('benchmark');
  const benchmark = benchmarks.includes(requestedBenchmark) ? requestedBenchmark : (
    benchmarks.find(id => modelIds.every(mid => models.get(mid).some(row => row.benchmark === id))) || benchmarks[0]
  );
  const modelName = id => (models.get(id).find(row => row.benchmark === 'metr-horizon') || models.get(id)[0]).model;
  const option = (value, text, selected) => `<option value="${e(value)}"${selected ? ' selected' : ''}>${e(text)}</option>`;
  const benchmarkName = id => dict.find(item => item.id === id)?.name || id;
  const eligible = available.map(id => [id, modelName(id)]).sort((a, b) => a[1].localeCompare(b[1]));
  const selected = modelIds.map((id, index) => {
    const field = index ? 'right' : 'left';
    const records = compareRecords(id, benchmark);
    const chosen = params.has(field) ? records.find(item => item.id === params.get(field)) : records[0];
    return { field, id, records, chosen, name: modelName(id) };
  });
  // 把默认选中的两条记录也放进可复制的地址，避免快照更新后对应提交改变。
  if (selected.every(side => side.chosen)) {
    params.set('models', modelIds.join(','));
    params.set('benchmark', benchmark);
    selected.forEach(side => params.set(side.field, side.chosen.id));
    history.replaceState(null, '', '#compare?' + params);
  }
  const selectors = selected.map(({ field, id, records, chosen }, index) => {
    const recordOptions = records.map(({ id, sample }) => option(id,
      [sample.version, sample.agent, (benchmark === 'swe-verified' ? '榜单记录 ' : '发布 ') + (sample.date || '未披露'), benchmark === 'swe-verified' ? id : ''].filter(Boolean).join(' · ') || id,
      id === chosen?.id));
    if (!chosen) {
      const message = records.length ? '链接所选记录不可用，请重选' : '该榜暂无记录';
      recordOptions.unshift(`<option value="" selected disabled>${message}</option>`);
    }
    return `<div class="box line">
      <label>模型 ${index + 1} <select data-compare-field="${field}-model">${eligible.map(([mid, name]) => option(mid, name, mid === id)).join('')}</select></label>
      <label>记录 ${index + 1} <select data-compare-field="${field}"${records.length ? '' : ' disabled'}>${recordOptions.join('')}</select></label>
    </div>`;
  }).join('');
  const specs = benchmark === 'metr-horizon' ? [
    ['p50', '50% 成功率任务时长（p50）'], ['p80', '80% 成功率任务时长（p80）'],
  ] : [['resolved', '解决率']];
  const scores = specs.map(([metric, fallback]) => {
    const records = selected.map(({ chosen }) => chosen?.metrics.get(metric));
    const sample = records.find(Boolean);
    const warnings = compareWarnings(...records);
    const display = (value) => `<span>${e(compareKnown(value) ? value : '未披露')}</span>`;
    const details = records.map((row, index) => {
      if (!row) return `<div><h3>${e(selected[index].name)}</h3><p>这一指标暂无记录。</p></div>`;
      const source = row.source?.startsWith('https://') ? `<p><a href="${e(row.source)}" target="_blank" rel="noopener noreferrer">打开原始榜单</a></p>` : '';
      return `<div><h3>${label(row)}</h3>
        <p>版本 ${display(row.version)}</p>
        <p>代理或配置 ${display(row.agent)}</p>
        <p>测试条件 ${display(row.conditions)}</p>
        <p>${row.dateKind === 'model_release' ? '模型发布日期' : '榜单记录日期'} ${display(row.date)}</p>
        <p>榜单条目标识 ${e(row.entry)}</p>${source}
      </div>`;
    }).join('');
    return `<section class="box"><h2>${e(sample ? metricName(sample) : fallback)}</h2>
      <div class="grid">${records.map((row, index) => `<div><h3>${e(selected[index].name)}</h3>
        <p>${row ? `<strong>${fmt(row)}</strong>` : '暂无记录'}</p></div>`).join('')}</div>
      ${warnings.length ? `<p class="warn">${warnings.join('、')}，请按各自条件解读。</p>` : ''}
      <details><summary>查看版本和测试条件</summary><div class="grid">${details}</div></details>
    </section>`;
  }).join('');
  return `<section data-score-compare><h1>跑分对比</h1>
    <div class="line"><label>评测 <select data-compare-field="benchmark">${benchmarks.map(id => option(id, benchmarkName(id), id === benchmark)).join('')}</select></label></div>
    <div class="grid">${selectors}</div><div class="grid">${scores}</div>
  </section>`;
}

document.addEventListener('change', event => {
  const input = event.target;
  const comparePage = input.closest?.('[data-score-compare]');
  const field = input.dataset?.compareField;
  if (!comparePage || !field) return;
  const value = name => comparePage.querySelector(`[data-compare-field="${name}"]`).value;
  const params = new URLSearchParams();
  params.set('models', `${value('left-model')},${value('right-model')}`);
  params.set('benchmark', value('benchmark'));
  if (field !== 'benchmark') {
    for (const side of ['left', 'right']) {
      if (field !== `${side}-model` && value(side)) params.set(side, value(side));
    }
  }
  location.hash = `#compare?${params.toString()}`;
});

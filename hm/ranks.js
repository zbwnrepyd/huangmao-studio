(function () {
  const root = document.documentElement;
  const list = document.querySelector('.list');
  const rows = Array.from(document.querySelectorAll('.board'));
  const search = document.querySelector('#search');
  const category = document.querySelector('#category');
  const sort = document.querySelector('#sort');
  const empty = document.querySelector('.empty');
  const modes = document.querySelector('.browse-modes');
  const groups = document.querySelector('.groups');
  const trail = document.querySelector('.directory .breadcrumbs');
  const tools = document.querySelector('#tools');
  const find = document.querySelector('#find');
  const filter = document.querySelector('#filter');
  let mode = 'category', group = '';
  function showTools(show) {
    tools.hidden = !show;
    [find,filter].forEach(b => b.setAttribute('aria-expanded',String(show)));
    filter.textContent = show ? '收起' : '筛选';
  }
  find.onclick = () => { showTools(tools.hidden); if (!tools.hidden) search.focus(); };
  filter.onclick = () => { showTools(tools.hidden); if (!tools.hidden) modes.querySelector('[aria-pressed=true]').focus(); };
  tools.addEventListener('keydown', e => { if (e.key === 'Escape') { showTools(false); find.focus(); } });
  function directoryCrumbs() {
    trail.replaceChildren();
    const text = [group,category.value,search.value.trim()].filter(Boolean).join(' / ');
    if (!text) return;
    const button = document.createElement('button');
    button.type = 'button'; button.textContent = text + '  ×';
    button.setAttribute('aria-label', '取消筛选 ' + text);
    button.onclick = () => { group = category.value = search.value = ''; update(true); };
    trail.append(button);
  }
  function values(row, key) { return key === 'vendor' ? (row.dataset.vendors || '').split('|').filter(Boolean) : [row.dataset[key] || '未分类']; }
  function drawGroups() {
    category.hidden = mode === 'category';
    const counts = new Map();
    rows.forEach(row => values(row, mode).forEach(value => counts.set(value, (counts.get(value) || 0) + 1)));
    groups.replaceChildren();
    [['', rows.length], ...Array.from(counts).sort((a,b) => b[1] - a[1] || a[0].localeCompare(b[0], 'zh-Hans'))].forEach(([value, n]) => {
      const button = document.createElement('button'); button.type = 'button';
      button.textContent = (value || '全部') + ' ' + n; button.classList.toggle('active', value === group);
      button.setAttribute('aria-pressed', String(value === group));
      button.addEventListener('click', () => { group = value; update(true); }); groups.append(button);
    });
    modes.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.mode === mode)));
  }
  modes.querySelectorAll('button').forEach(button => button.addEventListener('click', () => { mode = button.dataset.mode; group = ''; category.value = ''; update(true); }));
  function restore() {
    const params = new URLSearchParams(location.protocol === 'file:' && history.state && typeof history.state.ranksQuery === 'string' ? history.state.ranksQuery : location.search);
    mode = ['category', 'publisher', 'vendor'].includes(params.get('mode')) ? params.get('mode') : 'category';
    group = params.get('group') || '';
    search.value = params.get('q') || '';
    category.value = params.get('category') || '';
    if (mode === 'category') {
      group = group || category.value;
      category.value = '';
    }
    sort.value = params.get('sort') || 'added';
    if (!sort.value) sort.value = 'added';
    showTools(!!(search.value || (mode !== 'category' && !group)));
  }
  restore();

  function update(write = false) {
    directoryCrumbs(); drawGroups();
    const query = search.value.trim().toLocaleLowerCase();
    const sortMode = sort.value;
    rows.sort((a, b) => {
      const key = sortMode === 'added' ? 'added' : 'updated';
      const x = a.dataset[key], y = b.dataset[key];
      return x === y ? 0 : !x ? 1 : !y ? -1 : (x < y ? 1 : -1);
    });
    let visible = 0;
    rows.forEach(row => {
      const show = (!query || row.dataset.search.toLocaleLowerCase().includes(query)) &&
        (!category.value || row.dataset.category === category.value) &&
        (!group || values(row, mode).includes(group)) &&
        (sortMode !== 'featured' || row.dataset.featured === 'true');
      row.hidden = !show;
      const preview = row.querySelector('.vendor-preview');
      const detail = document.getElementById(row.querySelector('.detail-link').hash.slice(1));
      const matches = detail && mode === 'vendor' && group ? Array.from(detail.querySelectorAll('tbody tr')).filter(tr => tr.dataset.vendor === group) : [];
      preview.replaceChildren(); preview.hidden = !matches.length;
      matches.slice(0, 3).forEach(tr => { const line = document.createElement('div'); line.textContent = '第 ' + tr.cells[0].textContent + ' 名　' + tr.cells[1].textContent + '　' + tr.cells[2].textContent; preview.append(line); });
      if (show) visible++;
      list.insertBefore(row, empty);
    });
    empty.hidden = visible > 0;
    empty.textContent = rows.length ? '没找到榜单' : '暂无榜单';
    if (write) save(false);
  }
  function save(replace) {
    const state = new URLSearchParams();
    if (search.value) state.set('q', search.value);
    if (mode !== 'category') state.set('mode', mode);
    if (group) state.set('group', group);
    if (new URLSearchParams(location.search).get('from') === 'reader') state.set('from', 'reader');
    if (category.value) state.set('category', category.value);
    if (sort.value !== 'added') state.set('sort', sort.value);
    const suffix = state.toString();
    try {
      const url = location.pathname + (suffix ? '?' + suffix : '') + location.hash;
      if (url !== location.pathname + location.search + location.hash) history[replace ? 'replaceState' : 'pushState'](history.state, '', url);
    } catch (error) {
      // Some browsers prohibit changing the query of a file: URL.
      if (location.protocol === 'file:') {
        try { history[replace ? 'replaceState' : 'pushState']({ ...(history.state || {}), ranksQuery: suffix }, '', location.href); } catch (ignored) {}
      }
    }
  }

  document.querySelectorAll('.standings input').forEach(input => {
    const within = input.closest('details');
    within.addEventListener('toggle', () => {
      if (within.open) input.focus({preventScroll:true});
      else { input.value = ''; input.dispatchEvent(new Event('input')); }
    });
    input.addEventListener('keydown', e => { if (e.key === 'Escape') { within.open = false; within.querySelector('summary').focus(); } });
    input.addEventListener('input', () => {
      const key = input.value.trim().toLowerCase();
      const panel = input.closest('.standings');
      let matches = 0;
      panel.querySelectorAll('tbody tr').forEach(row => {
        row.hidden = !row.cells[1].textContent.toLowerCase().includes(key);
        if (!row.hidden) matches++;
      });
      panel.querySelector('p').hidden = matches !== 0;
    });
  });

  let directoryScroll = null, wasDetail = false, lastCard, toolsOpen;
  function route() {
    let id = '';
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (error) {}
    const target = id ? document.getElementById(id) : null;
    const detail = target && target.classList.contains('detail') ? target : null;
    document.querySelectorAll('.detail').forEach(item => item.classList.toggle('active', item === detail));
    if (detail) {
      detail.querySelector('.path').textContent = [group, category.value].filter(Boolean).map(v => '/ ' + v).join(' ');
      document.title = detail.querySelector('h2').textContent + ' · 黄毛 Benchmark';
      detail.querySelectorAll('tbody tr').forEach(tr => tr.classList.toggle('focus', mode === 'vendor' && !!group && tr.dataset.vendor === group));
      const back = detail.querySelector('.reader-back');
      back.hidden = history.state?.ranksDirectory || new URLSearchParams(location.search).get('from') !== 'reader';
      detail.querySelector('.back').hidden = !back.hidden;
    } else {
      document.title = document.querySelector('.directory h1').textContent + ' · 黄毛 Benchmark';
    }
    root.classList.toggle('detail-open', !!detail);
    if (detail && !wasDetail) {
      window.scrollTo(0, 0);
      detail.querySelector('h2').focus({preventScroll:true});
    }
    if (!detail && wasDetail && lastCard) {
      showTools(toolsOpen);
      lastCard.focus({preventScroll:true});
    }
    if (!detail && wasDetail && directoryScroll !== null) {
      const top = directoryScroll;
      requestAnimationFrame(() => { if (!wasDetail) window.scrollTo(0, top); });
    }
    wasDetail = !!detail;
  }

  root.classList.add('js');
  document.querySelectorAll('.board a[href^="#"]').forEach(link => link.addEventListener('click', event => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    clearTimeout(searchTimer);
    // 重排或收起目录会改变滚动位置，先记录点击时的位置。
    lastCard = link; directoryScroll = window.scrollY; toolsOpen = !tools.hidden;
    save(true);
    try {
      history.pushState({ ranksDirectory: true, scroll: directoryScroll }, '', link.hash);
      event.preventDefault();
      route();
    } catch (error) {
      // Let the browser follow the hash if history updates are unavailable.
    }
  }));
  document.querySelectorAll('.detail .back').forEach(link => link.addEventListener('click', event => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    if (history.state && history.state.ranksDirectory === true) {
      directoryScroll = history.state.scroll;
      history.back();
    } else {
      try {
        history.replaceState(history.state, '', location.pathname + location.search);
        route();
      } catch (error) {
        location.replace('#');
      }
    }
  }));
  document.querySelectorAll('.reader-back').forEach(link => link.addEventListener('click', event => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    try { if (document.referrer && new URL(document.referrer).origin === location.origin && history.length > 1) { event.preventDefault(); history.back(); } } catch (error) {}
  }));
  let searchTimer;
  [category, sort].forEach(element => element.addEventListener('change', () => { clearTimeout(searchTimer); update(true); }));
  search.addEventListener('input', () => { update(false); clearTimeout(searchTimer); searchTimer = setTimeout(() => save(true), 300); });
  window.addEventListener('popstate', () => { clearTimeout(searchTimer); restore(); update(false); route(); });
  window.addEventListener('hashchange', route);
  update();
  route();
})();

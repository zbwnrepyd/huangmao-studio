(function () {
  const root = document.documentElement;
  const list = document.querySelector('.list');
  const rows = Array.from(document.querySelectorAll('.board'));
  const search = document.querySelector('#search');
  const category = document.querySelector('#category');
  const sort = document.querySelector('#sort');
  const count = document.querySelector('.count');
  const empty = document.querySelector('.empty');
  const modes = document.querySelector('.browse-modes');
  const groups = document.querySelector('.groups');
  const hint = document.querySelector('.group-hint');
  const trail = document.querySelector('.directory .breadcrumbs');
  const trailHome = trail.querySelector('a');
  const boardTitle = document.querySelector('.intro h1').textContent;
  const labels = { category: '按任务', publisher: '按发起机构', vendor: '按参评厂商' };
  let mode = 'category', group = '';
  function directoryCrumbs() {
    trail.replaceChildren(trailHome);
    function parent(title, nextMode) {
      const link = document.createElement('a');
      link.textContent = title;
      link.href = location.pathname + (nextMode === 'category' ? '' : '?mode=' + nextMode);
      link.addEventListener('click', event => {
        if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault(); clearTimeout(searchTimer);
        group = ''; mode = nextMode; category.value = ''; search.value = ''; update(true);
      });
      trail.append(' / ', link);
    }
    parent(boardTitle, 'category');
    if (group || category.value) parent(labels[mode], mode);
    else trail.append(' / ', labels[mode]);
    if (group) trail.append(' / ', group);
    if (category.value) trail.append(' / ', category.value);
  }
  function values(row, key) { return key === 'vendor' ? (row.dataset.vendors || '').split('|').filter(Boolean) : [row.dataset[key] || '未分类']; }
  function drawGroups() {
    category.hidden = mode === 'category';
    const counts = new Map();
    rows.forEach(row => values(row, mode).forEach(value => counts.set(value, (counts.get(value) || 0) + 1)));
    const previousScroll = groups.scrollLeft;
    groups.replaceChildren();
    [['', rows.length], ...Array.from(counts).sort((a,b) => b[1] - a[1] || a[0].localeCompare(b[0], 'zh-Hans'))].forEach(([value, n]) => {
      const button = document.createElement('button'); button.type = 'button';
      button.textContent = (value || '全部') + ' ' + n; button.classList.toggle('active', value === group);
      button.setAttribute('aria-pressed', String(value === group));
      button.addEventListener('click', () => { group = value; update(true); }); groups.append(button);
    });
    groups.scrollLeft = previousScroll;
    const active = groups.querySelector('.active');
    if (active && groups.scrollWidth > groups.clientWidth) {
      const offset = active.getBoundingClientRect().left - groups.getBoundingClientRect().left;
      if (offset < 0 || offset + active.offsetWidth > groups.clientWidth)
        groups.scrollLeft += offset - (groups.clientWidth - active.offsetWidth) / 2;
    }
    modes.querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.mode === mode)));
    hint.textContent = mode === 'category' ? '按要完成的任务查找评测' : mode === 'publisher' ? '按原榜列出的发起机构分组' : '只显示已识别的厂商，匹配项保留原名次';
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
  }
  restore();

  function update(write = false, replace = false) {
    directoryCrumbs(); drawGroups();
    const query = search.value.trim().toLocaleLowerCase();
    const sortMode = sort.value;
    list.classList.toggle('show-added', sortMode === 'added');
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
      const matches = detail ? Array.from(detail.querySelectorAll('tbody tr')).filter(tr => mode === 'vendor' && group && tr.dataset.vendor === group) : [];
      preview.replaceChildren(); preview.hidden = !matches.length;
      matches.slice(0, 3).forEach(tr => { const line = document.createElement('div'); line.textContent = '第 ' + tr.cells[0].textContent + ' 名　' + tr.cells[1].textContent + '　' + tr.cells[2].textContent; preview.append(line); });
      row.classList.toggle('vendor-selected', matches.length > 0);
      if (show) visible++;
      list.insertBefore(row, empty);
    });
    empty.hidden = visible > 0;
    empty.textContent = rows.length ? '没有找到符合条件的榜单。' : '暂无可展示的榜单。';
    const hint = sortMode === 'featured' ? ' · 优先选取方法公开、任务清晰的榜单' :
      sortMode === 'added' ? ' · 按黄毛收录日期排序' : '';
    count.textContent = '共 ' + visible + ' 个榜单' + hint;
    const state = new URLSearchParams();
    if (search.value) state.set('q', search.value);
    if (mode !== 'category') state.set('mode', mode);
    if (group) state.set('group', group);
    if (new URLSearchParams(location.search).get('from') === 'reader') state.set('from', 'reader');
    if (category.value) state.set('category', category.value);
    if (sortMode !== 'added') state.set('sort', sortMode);
    const suffix = state.toString();
    try {
      if (write) {
        const url = location.pathname + (suffix ? '?' + suffix : '') + location.hash;
        if (url !== location.pathname + location.search + location.hash) history[replace ? 'replaceState' : 'pushState'](history.state, '', url);
      }
    } catch (error) {
      // Some browsers prohibit changing the query of a file: URL.
      if (write && location.protocol === 'file:') {
        try { history[replace ? 'replaceState' : 'pushState']({ ...(history.state || {}), ranksQuery: suffix }, '', location.href); } catch (ignored) {}
      }
    }
  }

  document.querySelectorAll('.standings input').forEach(input => {
    input.addEventListener('input', () => {
      const key = input.value.trim().toLowerCase();
      const panel = input.closest('.standings');
      let matches = 0;
      panel.querySelectorAll('tbody tr').forEach(row => {
        row.hidden = !row.cells[1].textContent.toLowerCase().includes(key);
        if (!row.hidden) matches++;
      });
      panel.lastElementChild.hidden = matches !== 0;
    });
  });

  function detailCrumbs(detail) {
    const bar = detail.querySelector('.detail-crumbs');
    const first = bar.querySelector('a').cloneNode(true);
    const title = bar.dataset.title, task = bar.dataset.task;
    bar.replaceChildren(first);
    function crumb(label, nextMode, nextGroup, nextCategory) {
      bar.append(' / ');
      const link = document.createElement('a'); link.textContent = label;
      const params = new URLSearchParams();
      if (nextMode !== 'category') params.set('mode', nextMode);
      if (nextGroup) params.set('group', nextGroup);
      if (nextCategory) params.set('category', nextCategory);
      if (search.value) params.set('q', search.value);
      if (sort.value !== 'added') params.set('sort', sort.value);
      const suffix = params.toString();
      link.href = location.pathname + (suffix ? '?' + suffix : '');
      link.addEventListener('click', event => {
        if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault(); mode = nextMode; group = nextGroup; category.value = nextCategory;
        try { history.pushState({}, '', link.href); } catch (error) {
          try { history.pushState({ranksQuery: suffix}, '', location.pathname); } catch (ignored) {}
        }
        update(); route();
      });
      bar.append(link);
    }
    crumb(title, 'category', '', '');
    crumb(labels[mode], mode, '', '');
    if (group) crumb(group, mode, group, '');
    if (category.value && (mode !== 'category' || category.value !== group)) crumb(category.value, mode, group, category.value);
    bar.append(' / ');
    const current = document.createElement('span'); current.textContent = task; bar.append(current);
  }

  let directoryScroll = null, wasDetail = false;
  function route() {
    let id = '';
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (error) {}
    const target = id ? document.getElementById(id) : null;
    const detail = target && target.classList.contains('detail') ? target : null;
    document.querySelectorAll('.detail').forEach(item => item.classList.toggle('active', item === detail));
    if (detail) {
      detailCrumbs(detail);
      detail.querySelectorAll('tbody tr').forEach(tr => tr.classList.toggle('focus', mode === 'vendor' && !!group && tr.dataset.vendor === group));
      const back = detail.querySelector('.reader-back');
      back.hidden = new URLSearchParams(location.search).get('from') !== 'reader';
    }
    root.classList.toggle('detail-open', !!detail);
    if (detail && !wasDetail) window.scrollTo(0, 0);
    if (!detail && wasDetail && directoryScroll !== null) window.scrollTo(0, directoryScroll);
    wasDetail = !!detail;
  }

  root.classList.add('js');
  document.querySelectorAll('.board a[href^="#"]').forEach(link => link.addEventListener('click', event => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    clearTimeout(searchTimer);
    update(true, true);
    directoryScroll = window.scrollY;
    try {
      history.pushState({ ranksDirectory: true, scroll: directoryScroll }, '', link.hash);
      event.preventDefault();
      route();
    } catch (error) {
      // Let the browser follow the hash if history updates are unavailable.
    }
  }));
  document.querySelectorAll('.detail .back, .detail .crumb-back').forEach(link => link.addEventListener('click', event => {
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
  search.addEventListener('input', () => { update(false); clearTimeout(searchTimer); searchTimer = setTimeout(() => update(true, true), 300); });
  window.addEventListener('popstate', () => { clearTimeout(searchTimer); restore(); update(false); route(); });
  window.addEventListener('hashchange', route);
  update();
  route();
})();

(function () {
  const root = document.documentElement;
  const list = document.querySelector('.list');
  const rows = Array.from(document.querySelectorAll('.board'));
  const search = document.querySelector('#search');
  const category = document.querySelector('#category');
  const sort = document.querySelector('#sort');
  const count = document.querySelector('.count');
  const empty = document.querySelector('.empty');
  function restore() {
    const params = new URLSearchParams(location.protocol === 'file:' && history.state && typeof history.state.ranksQuery === 'string' ? history.state.ranksQuery : location.search);
    search.value = params.get('q') || '';
    category.value = params.get('category') || '';
    sort.value = params.get('sort') || 'updated';
    if (!sort.value) sort.value = 'updated';
  }
  restore();

  function update(write = false, replace = false) {
    const query = search.value.trim().toLocaleLowerCase();
    const mode = sort.value;
    list.classList.toggle('show-added', mode === 'added');
    rows.sort((a, b) => {
      const key = mode === 'added' ? 'added' : 'updated';
      const x = a.dataset[key], y = b.dataset[key];
      return x === y ? 0 : !x ? 1 : !y ? -1 : (x < y ? 1 : -1);
    });
    let visible = 0;
    rows.forEach(row => {
      const show = (!query || row.dataset.search.toLocaleLowerCase().includes(query)) &&
        (!category.value || row.dataset.category === category.value) &&
        (mode !== 'featured' || row.dataset.featured === 'true');
      row.hidden = !show;
      if (show) visible++;
      list.insertBefore(row, empty);
    });
    empty.hidden = visible > 0;
    empty.textContent = rows.length ? '没有找到符合条件的榜单。' : '暂无可展示的榜单。';
    const hint = mode === 'featured' ? ' · 优先选取方法公开、任务清晰的榜单' :
      mode === 'added' ? ' · 按黄毛收录日期排序' : '';
    count.textContent = '共 ' + visible + ' 个榜单' + hint;
    const state = new URLSearchParams();
    if (search.value) state.set('q', search.value);
    if (category.value) state.set('category', category.value);
    if (mode !== 'updated') state.set('sort', mode);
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

  let directoryScroll = null, wasDetail = false;
  function route() {
    let id = '';
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (error) {}
    const target = id ? document.getElementById(id) : null;
    const detail = target && target.classList.contains('detail') ? target : null;
    document.querySelectorAll('.detail').forEach(item => item.classList.toggle('active', item === detail));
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
  let searchTimer;
  [category, sort].forEach(element => element.addEventListener('change', () => { clearTimeout(searchTimer); update(true); }));
  search.addEventListener('input', () => { update(false); clearTimeout(searchTimer); searchTimer = setTimeout(() => update(true, true), 300); });
  window.addEventListener('popstate', () => { clearTimeout(searchTimer); restore(); update(false); route(); });
  window.addEventListener('hashchange', route);
  update();
  route();
})();

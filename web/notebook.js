(() => {
  const storageKey = "hm-research-v1";
  if (document.getElementById("hm-notebook")) return;

  const style = document.createElement("style");
  style.textContent = `
    .hm-compare-link {
      display:inline-flex; align-items:center; padding:6px 12px; border:1px solid var(--line);
      border-radius:6px; font-size:13px; font-weight:650; white-space:nowrap;
    }
    .hm-compare-link[aria-current] { border-color:var(--green); background:var(--soft); }
    .hm-related { margin:28px 0 0; border-top:1px solid var(--line); }
    .hm-related ul, #hm-notebook ul { margin:4px 0 0; padding-inline-start:22px; }
    .hm-related li, #hm-notebook li { padding-block:3px; }
    #hm-notebook-toggle {
      position:fixed; z-index:5; right:max(16px, env(safe-area-inset-right));
      bottom:calc(16px + env(safe-area-inset-bottom)); min-height:44px;
      border-radius:24px; box-shadow:0 3px 14px #11241d29;
    }
    #hm-notebook {
      width:min(480px, calc(100% - 28px)); max-height:calc(100dvh - 32px);
      max-height:calc(100dvh - 32px - env(safe-area-inset-top) - env(safe-area-inset-bottom));
      overflow:auto; color:var(--ink);
    }
    #hm-notebook::backdrop { background:#16282378; }
    #hm-notebook h2 { margin:0; }
    #hm-notebook h3 { font-size:16px; margin:0 0 8px; }
    .hm-note-header { display:flex; justify-content:space-between; align-items:center; gap:12px; }
    .hm-note-header button { min-height:44px; }
    .hm-note-form { margin-top:16px; }
    .hm-note-form textarea {
      display:block; width:100%; min-height:128px; margin:6px 0 12px; resize:vertical; font-size:16px;
    }
    .hm-note-actions { display:flex; gap:8px; flex-wrap:wrap; }
    .hm-note-index { border-top:1px solid var(--line); margin-top:14px; padding-top:12px; }
    .hm-note-index li a { display:inline-block; padding-block:5px; }
    #hm-note-status { color:var(--muted); margin-top:10px; }
    #hm-note-status:empty { margin:0; }
    #hm-note-status[data-error] { color:#8d2825; }
    .hm-archive-nav a:focus-visible, .hm-compare-link:focus-visible,
    #hm-notebook-toggle:focus-visible, #hm-notebook :focus-visible {
      outline:2px solid var(--green); outline-offset:2px;
    }
    @media(max-width:779px) {
      .wrap.hm-archive-wrap { flex-wrap:nowrap; padding-block:9px; }
      .hm-archive-wrap #asof { display:none; }
      nav.hm-archive-nav {
        position:fixed; inset:auto 0 0; z-index:6;
        display:grid; grid-template-columns:repeat(6,minmax(0,1fr)); gap:0;
        align-items:stretch; width:auto; background:white; border-top:1px solid var(--line);
        padding:0 env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
      }
      .hm-archive-nav a {
        display:grid; place-items:center; text-align:center; font-size:12px; white-space:nowrap;
        min-height:50px; padding:4px 2px; border-top:2px solid transparent; border-bottom:0;
      }
      .hm-archive-nav a.active { background:var(--soft); }
      #hm-notebook-toggle { bottom:calc(64px + env(safe-area-inset-bottom)); }
      footer.hm-archive-footer { padding-bottom:calc(135px + env(safe-area-inset-bottom)); }
    }
  `;
  document.head.append(style);

  function link(label, href) {
    const node = document.createElement("a");
    node.textContent = label;
    node.setAttribute("href", href);
    return node;
  }

  const nav = document.querySelector("header .wrap nav");
  const home = nav?.querySelector('a[href="#home"]');
  const models = nav?.querySelector('a[href="#models"]');
  const compare = nav?.querySelector('a[href="#compare"]');
  if (nav && home && models && compare) {
    nav.classList.add("hm-archive-nav");
    nav.setAttribute("aria-label", "工作室导航");
    nav.parentElement.classList.add("hm-archive-wrap");
    document.querySelector("footer")?.classList.add("hm-archive-footer");
    nav.after(compare);
    nav.prepend(nav.querySelector('a[href="#model-rank"]'));
    compare.classList.add("hm-compare-link");
    nav.prepend(link("读报", "index.html"));
    nav.append(link("今晚聊", "index.html#discussion"));

    function markCurrentPage() {
      const hash = location.hash;
      const active = !hash || /^#(model|product)-rank/.test(hash) ? null : hash.startsWith("#compare") ? compare
        : hash === "#models" || hash.startsWith("#model/") ? models : home;
      for (const item of nav.querySelectorAll('a[href$="-rank"]')) {
        const current = item.hash === (hash.split("?")[0] || "#product-rank");
        item.classList.toggle("active", current);
        if (current) item.setAttribute("aria-current", "page");
        else item.removeAttribute("aria-current");
      }
      for (const item of [home, models, compare]) {
        item.classList.toggle("active", item === active);
        if (item === active) item.setAttribute("aria-current", "page");
        else item.removeAttribute("aria-current");
      }
    }
    markCurrentPage();
    window.addEventListener("hashchange", markCurrentPage);
  }

  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.id = "hm-notebook-toggle";
  toggle.className = "solid";
  toggle.textContent = "私人笔记";
  toggle.setAttribute("aria-haspopup", "dialog");
  toggle.setAttribute("aria-controls", "hm-notebook");

  const dialog = document.createElement("dialog");
  dialog.id = "hm-notebook";
  dialog.setAttribute("aria-labelledby", "hm-note-heading");
  dialog.innerHTML = `
    <div class="hm-note-header">
      <h2 id="hm-note-heading">私人笔记</h2>
      <button type="button" id="hm-note-close">关闭</button>
    </div>
    <form class="hm-note-form" hidden>
      <label for="hm-note-draft" id="hm-note-subject"></label>
      <textarea id="hm-note-draft" rows="5" required></textarea>
      <div class="hm-note-actions">
        <button type="submit" class="solid">保存笔记</button>
        <button type="button" id="hm-note-delete" hidden>删除笔记</button>
      </div>
    </form>
    <p id="hm-note-status" role="status"></p>
    <section class="hm-note-index" aria-labelledby="hm-note-index-heading">
      <h3 id="hm-note-index-heading">本机笔记</h3>
      <p id="hm-note-empty" class="muted"></p>
      <ul id="hm-note-list"></ul>
    </section>
  `;
  document.body.append(toggle, dialog);

  const form = dialog.querySelector("form");
  const subject = dialog.querySelector("#hm-note-subject");
  const draft = dialog.querySelector("#hm-note-draft");
  const close = dialog.querySelector("#hm-note-close");
  const remove = dialog.querySelector("#hm-note-delete");
  const status = dialog.querySelector("#hm-note-status");
  const empty = dialog.querySelector("#hm-note-empty");
  const list = dialog.querySelector("#hm-note-list");
  let current = null;
  let related = null;

  function readNotes() {
    const stored = localStorage.getItem(storageKey);
    const parsed = stored === null ? {} : JSON.parse(stored);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      throw new Error("Invalid notebook");
    }
    return Object.assign(Object.create(null), parsed);
  }

  function archiveHref(value) {
    return typeof value === "string" && /^benchmarks\.html#(?:home|models|compare|model-rank|product-rank|(?:bench|model)\/[A-Za-z0-9._%-]+)(?:\?[A-Za-z0-9._~%+&=,*:-]*)?$/.test(value)
      ? value : "";
  }

  function report(text, error = false) {
    status.textContent = text;
    status.toggleAttribute("data-error", error);
  }

  function refreshIndex(notes) {
    list.replaceChildren();
    for (const value of Object.values(notes).reverse()) {
      if (typeof value?.note !== "string" || !value.note.trim()) continue;
      const row = document.createElement("li");
      const title = typeof value.title === "string" && value.title ? value.title : "研究笔记";
      const href = archiveHref(value.href);
      if (href) row.append(link(title, href));
      else row.textContent = title;
      list.append(row);
    }
    empty.hidden = list.childElementCount > 0;
    empty.textContent = "暂无笔记。打开一条评测或一个模型即可记录。";
  }

  function openNotebook() {
    if (dialog.open) return;
    form.hidden = true;
    remove.hidden = true;
    draft.value = "";
    report("");
    try {
      const notes = readNotes();
      if (current) {
        form.hidden = false;
        subject.textContent = current.title;
        draft.value = typeof notes[current.key]?.note === "string" ? notes[current.key].note : "";
        remove.hidden = !Object.hasOwn(notes, current.key);
      }
      refreshIndex(notes);
    } catch {
      list.replaceChildren();
      empty.hidden = true;
      report("无法读取本机笔记，请检查浏览器的本地存储设置。", true);
    }
    dialog.showModal();
    if (form.hidden) close.focus();
    else draft.focus();
  }

  function writeNote(note) {
    if (!current) return;
    try {
      const notes = readNotes();
      if (note) notes[current.key] = {title:current.title, note, href:current.href};
      else delete notes[current.key];
      localStorage.setItem(storageKey, JSON.stringify(notes));
      remove.hidden = !note;
      refreshIndex(notes);
      report(note ? "已保存到本机，可在「今晚聊 → 回看笔记」查看。" : "已删除笔记。");
      if (!note) {
        draft.value = "";
        draft.focus();
      }
    } catch {
      report("写入失败，请检查浏览器的本地存储设置。", true);
    }
  }

  toggle.addEventListener("click", openNotebook);
  close.addEventListener("click", () => dialog.close());
  list.addEventListener("click", event => {
    if (event.target.closest("a")) dialog.close();
  });
  form.addEventListener("submit", event => {
    event.preventDefault();
    const note = draft.value.trim();
    if (note) writeNote(note);
    else {
      report("请输入笔记内容。", true);
      draft.focus();
    }
  });
  remove.addEventListener("click", () => writeNote(""));

  window.attachNotes = ({key, title, href, bench, model} = {}) => {
    const safeHref = archiveHref(href);
    const next = typeof key === "string" && key && safeHref ? {
      key, title:typeof title === "string" && title ? title : "研究笔记", href:safeHref
    } : null;
    if (dialog.open && current?.href !== next?.href) dialog.close();
    current = next;
    related?.remove();
    related = null;

    const main = document.getElementById("main");
    if (!main || (!bench && !model) || !Array.isArray(window.HM_LINKS)) return;
    const rows = document.createElement("ul");
    const ids = new Set();
    for (const story of window.HM_LINKS) {
      if (typeof story?.id !== "string" || !story.id || ids.has(story.id)) continue;
      if (!(bench && story.benchmark === bench) && !(model && story.modelId === model)) continue;
      const row = document.createElement("li");
      const title = typeof story.title === "string" && story.title ? story.title : "未命名情报";
      let storyHash;
      try {
        storyHash = encodeURIComponent(story.id);
      } catch {
        continue;
      }
      row.append(link(title, "index.html#story/" + storyHash));
      rows.append(row);
      ids.add(story.id);
    }
    if (!rows.childElementCount) return;
    related = document.createElement("details");
    related.className = "hm-related";
    const label = document.createElement("summary");
    label.textContent = "相关情报（" + rows.childElementCount + "）";
    related.append(label, rows);
    main.append(related);
  };
})();

function attachCurrentNote({bench,model,id,route,path,params,active,title,query}) {
  if (route==='model-rank'||route==='product-rank') {
    const href=main.querySelector('.rank-tabs a[aria-current]')?.getAttribute('href');
    const key=href?.slice(1)||route;
    window.attachNotes({key,title,href:'benchmarks.html#'+(path||route)+(query?'?'+query:'')});
    return;
  }
  window.attachNotes({key:bench||model?path:route==='compare'?'compare?'+params:active,title:route==='compare'?title+' · '+[...main.querySelectorAll('select[data-compare-field$="-model"]')].map(s=>s.selectedOptions[0]?.textContent).join(' / '):title,href:'benchmarks.html#'+(path||'home')+(route==='compare'?'?'+params:query?'?'+query:''),bench:bench?id:'',model:model?id:''});
}

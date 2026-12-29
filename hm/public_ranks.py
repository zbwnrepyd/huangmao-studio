"""公开榜单目录：每个条目是一份可追溯的榜单。"""
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from . import directory, board_sync
from .board_profiles import profile, references

CSS = Path(__file__).with_name("ranks.css").read_text(encoding="utf-8")
JS = Path(__file__).with_name("ranks.js").read_text(encoding="utf-8")


def _esc(value):
    return escape(str(value or ""), quote=True)


def _link(url, label):
    try:
        parts = urlsplit(str(url))
        safe = parts.scheme == "https" and bool(parts.netloc) and not any(c in str(url) for c in "\r\n\t")
    except ValueError:
        safe = False
    return f'<a href="{_esc(url)}" target="_blank" rel="noopener noreferrer">{label} ↗</a>' if safe else '<span class="muted">未披露</span>'


def rank_html(kind, *, static=False, snapshot=None):
    if kind not in ("models", "products"):
        raise ValueError("未知榜单")
    title = "模型榜" if kind == "models" else "产品榜"
    intro = ("想选底层模型？按能力找测试，在相同条件下比较模型表现。"
             if kind == "models" else
             "想选现成工具？按任务找测试，看哪套方案能把工作做完、要花多少成本。")
    try:
        boards = directory.boards(kind)
    except (OSError, ValueError, KeyError, TypeError):
        boards = []
    try:
        current = board_sync.load(snapshot)
    except (ValueError, OSError, KeyError, TypeError):
        current = board_sync.baseline()
    boards = [b for b in boards if not current.get(b["id"], {}).get("disabled")]
    boards.extend(s["board"] for k,s in current.items()
                  if k.startswith("auto-") and s["board"]["kind"] == kind)
    nav = ("https://read.aistartups.cn/", "models.html", "products.html") if static else ("/", "/models", "/products")
    categories = sorted({str(b.get("category") or "未分类") for b in boards})
    options = ''.join(f'<option value="{_esc(c)}">{_esc(c)}</option>' for c in categories)
    rows, details = [], []
    for b in boards:
        def get(key):
            return _esc(b.get(key, ""))

        ident = get("id")
        category = _esc(b.get("category") or "未分类")
        ranking = get('ranking') if b.get('updated') and b.get('evidence') else ''
        ranking = ranking or '见官方榜单'
        update = get('updated') or '未披露'
        evidence = _link(b['evidence'], '依据') if b.get('evidence') else ''
        full, names, button = "", "", "查看详情"
        if item := current.get(ident):
            entries = item["rows"]
            ranking = "\n".join(f"第 {r} 名　{_esc(n)}　{_esc(v)}" for r,n,v in entries[:3])
            names = " ".join(_esc(n) for _,n,_ in entries)
            update = _esc(item["updated"]) or "原榜未披露"
            evidence = " · 核对于 " + _esc(item["checked"][:10])
            if item.get("fail"):
                evidence += " · 暂用上次数据"
            button = f"查看全部 {len(entries)} 项"
            body = "".join(f'<tr><td>{r}</td><td>{_esc(n)}</td><td>{_esc(v)}</td></tr>' for r,n,v in entries)
            full = (f'<section class="standings"><p>{len(entries)} 项 · {board_sync.note(ident)}</p>'
                    '<label>查找参评对象 <input type="search" placeholder="输入名称，保留原名次"></label>'
                    '<table><thead><tr><th>名次</th><th>参评对象</th><th>成绩</th></tr></thead>'
                    f'<tbody>{body}</tbody></table><p hidden>没有匹配的对象</p></section>')
        facts = f'''<dl class="board-facts">
        <div><dt>发起人</dt><dd>{get('publisher') or '未披露'}</dd></div>
        <div><dt>比较内容</dt><dd>{get('summary') or '未披露'}</dd></div>
        <div class="takeaway"><dt>排名</dt><dd>{ranking}</dd></div>
        <div><dt>更新时间</dt><dd>{update}  {evidence}</dd></div></dl>'''
        original = _link(b.get('url',''), '官方榜单')
        guide = ""
        if b.get("method") and b.get("limits"):
            paragraphs = "".join(f'<p><strong>{_esc(label)}</strong>　{_esc(text)}</p>'
                                 for label, text in profile(b).items())
            guide = f'<section class="board-guide" aria-label="如何使用这份榜单">{paragraphs}</section>'
        # 详情只补仓库已核实的公开出处，不从私有视图或抓取字段复制点评。
        if notes := references().get(b["id"]):
            citations = "".join(
                f'<p>{_esc(r["date"])}　<strong>{_esc(r["label"])}</strong>　{_esc(r["text"])} '
                f'{_link(r["url"], "原文")}</p>' for r in notes)
            guide += f'<details class="board-guide"><summary>采用与争议 · {len(notes)} 条原文</summary>{citations}</details>'
        rows.append(f'''<article class="board" data-category="{category}" data-search="{get('name')} {get('summary')} {get('publisher')} {ranking} {category} {names}" data-updated="{_esc(item['updated']) if item else get('updated')}" data-added="{get('added')}" data-featured="{'true' if b.get('featured') else 'false'}">
          <div class="board-main">
          <div class="board-title"><h2><a href="#{ident}">{get('name')}</a></h2></div>{facts}</div>
          <div class="actions">{original}
          <a class="detail-link" href="#{ident}">{button} <span aria-hidden="true">→</span></a></div>
        </article>''')
        details.append(f'''<article class="detail" id="{ident}">
          <a class="back" href="#">← 返回榜单目录</a>
          <div class="detail-head"><h2>{get('name')}</h2>{facts}{original}</div>{guide}{full}
        </article>''')
    archive = '<p><a href="archive.html">查看历史成绩快照</a></p>' if static else ''
    return f'''<!doctype html>
        <html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
        <title>{title} · 今日读报</title><style>{CSS}</style></head>
        <body><header><p>黄毛 Benchmark / AI Startups</p>
        <nav aria-label="主导航">
        <a href="{nav[0]}">读报</a>
        <a href="{nav[1]}"{' aria-current="page"' if kind == 'models' else ''}>模型榜</a>
        <a href="{nav[2]}"{' aria-current="page"' if kind == 'products' else ''}>产品榜</a></nav></header>
        <main><div class="directory">
        <section class="intro"><span class="eyebrow">黄毛 BENCHMARK · 榜单目录</span><h1>{title}</h1><p>{intro} 点开查看全部名次与成绩，原榜日期和核对日期分开标注。</p></section>
        <div class="toolbar">
        <input id="search" type="search" placeholder="搜索模型、产品或任务" aria-label="搜索榜单">
        <select id="category" aria-label="分类"><option value="">全部分类</option>{options}</select>
        <select id="sort" aria-label="排序或筛选"><option value="updated">最近更新</option>
        <option value="featured">只看黄毛精选</option>
        <option value="added">最新收录</option></select></div>
        <p class="count" aria-live="polite"></p>
        <div class="list">{''.join(rows)}<div class="empty" {'hidden' if rows else ''}>暂无可展示的榜单。</div></div>{archive}</div>{''.join(details)}</main>
        <script>{JS}</script></body></html>'''


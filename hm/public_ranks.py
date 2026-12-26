"""公开榜单目录：每个条目是一份可追溯的榜单。"""
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from . import directory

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


def rank_html(kind, *, static=False):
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
    nav = ("https://read.aistartups.cn/", "models.html", "products.html") if static else ("/", "/models", "/products")
    categories = sorted({str(b.get("category") or "未分类") for b in boards})
    options = ''.join(f'<option value="{_esc(c)}">{_esc(c)}</option>' for c in categories)
    rows, details = [], []
    for b in boards:
        def get(key):
            return _esc(b.get(key, ""))

        ident = get("id")
        category = _esc(b.get("category") or "未分类")
        update = "尚无可核实的更新"
        if b.get("change") and b.get("evidence"):
            when = get("updated") or "日期未披露"
            update = f'{get("change")} <span class="update-ref">{when} · {_link(b["evidence"], "依据")}</span>'
        rows.append(f'''<article class="board" data-category="{category}" data-search="{get('name')} {get('summary')} {get('publisher')} {get('meaning')} {get('takeaway')} {get('change')} {category}" data-updated="{get('updated')}" data-added="{get('added')}" data-featured="{'true' if b.get('featured') else 'false'}">
          <div class="board-main">
        <div class="board-title"><h2><a href="#{ident}">{get('name')}</a></h2>{'<span class="pick">黄毛精选</span>' if b.get('featured') else ''}</div><p>{get('summary') or '测评内容未披露'}</p>
        <dl class="board-facts"><div><dt>用途</dt><dd>{get('meaning') or '未披露'}</dd></div>
        <div class="takeaway"><dt>看结论</dt><dd>{get('takeaway') or '未披露'}</dd></div>
        <div><dt>{'最新更新' if b.get('updated') else '已知进展'}</dt><dd>{update}</dd></div></dl>
        <div class="meta"><span>{get('publisher') or '机构未披露'}</span><span>{category}</span>
        <span class="added">收录 {get('added') or '未披露'}</span></div></div>
        <div class="actions">{_link(b.get('url', ''), '官方榜单')}
        <a class="detail-link" href="#{ident}">查看详情 <span aria-hidden="true">→</span></a></div>
        </article>''')
        fields = (("测试对象", "subjects"), ("评测方法", "method"), ("用途", "meaning"), ("能得出什么结论", "takeaway"), ("局限", "limits"), ("最新更新" if b.get("updated") else "已知进展", "change"))
        sections = ''.join(f'<section><h3>{label}</h3><p>{get(key) or "未披露"}</p></section>' for label, key in fields)
        details.append(f'''<article class="detail" id="{ident}">
        <a class="back" href="#">← 返回榜单目录</a>
        <div class="detail-head"><span class="eyebrow">{category} · {get('publisher') or '机构未披露'}</span><h2>{get('name')}</h2><p>{get('summary') or '测评内容未披露'}</p>
        <div class="meta"><span>有效更新 {get('updated') or '未披露'}</span><span>入库 {get('added') or '未披露'}</span></div></div>
        <div class="detail-body">{sections}<section><h3>来源</h3><p>官方榜单 · {_link(b.get('url', ''), '打开来源')}</p><p>更新依据 · {_link(b.get('evidence', ''), '查看依据')}</p></section></div>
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
        <section class="intro"><span class="eyebrow">黄毛 BENCHMARK · 榜单目录</span><h1>{title}</h1><p>{intro}</p></section>
        <div class="toolbar">
        <input id="search" type="search" placeholder="搜索榜单、用途、模型或更新" aria-label="搜索榜单">
        <select id="category" aria-label="分类"><option value="">全部分类</option>{options}</select>
        <select id="sort" aria-label="排序与筛选"><option value="updated">最近更新</option>
        <option value="featured">黄毛精选</option>
        <option value="added">最新收录</option></select></div>
        <p class="count" aria-live="polite"></p>
        <div class="list">{''.join(rows)}<div class="empty" {'hidden' if rows else ''}>暂无可展示的榜单。</div></div>{archive}</div>{''.join(details)}</main>
        <script>{JS}</script></body></html>'''

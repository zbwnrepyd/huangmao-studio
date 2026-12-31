"""读报和双榜共用导航，公开榜单只取经过校验的快照。"""
from html import escape
from pathlib import Path
from urllib.parse import urlsplit, urlencode

from . import directory, board_sync
from .board_profiles import display_board, enrich, profile, references, PUBLISHERS
from .rank_vendors import TASKS, vendor

CSS = Path(__file__).with_name("ranks.css").read_text(encoding="utf-8")
JS = Path(__file__).with_name("ranks.js").read_text(encoding="utf-8")
NAV = ("/", "/models", "/products")


def _esc(value):
    return escape(str(value or ""), quote=True)


def _link(url, label):
    try:
        parts = urlsplit(str(url))
        safe = parts.scheme == "https" and bool(parts.netloc) and not any(c in str(url) for c in "\r\n\t")
    except ValueError:
        safe = False
    return f'<a href="{_esc(url)}" target="_blank" rel="noopener noreferrer">{label} ↗</a>' if safe else ''


def masthead(title, nav=NAV):
    links = ''.join(f'<a href="{url}"' + (' aria-current="page"' if title == name else '') +
                    f'>{name}</a>' for name, url in zip(('读报', '模型榜', '产品榜'), nav))
    return f'''<header><div class="mast">
        <a class="name" href="{nav[0]}" aria-label="黄毛 Benchmark"><i aria-hidden="true"></i>黄毛<span>Benchmark</span></a>
        <nav aria-label="主导航">{links}</nav>
        <button id="find" aria-label="搜索与筛选" aria-controls="tools" aria-expanded="false"></button>
    </div></header>'''


def _intro(b):
    """任务解释与目录共用一份，具体例子来自对应榜单的测试说明。"""
    if b.get('id') == 'auto-aac-bench':
        return '环境声对语音助手回应的影响。'
    if b.get('id') == 'auto-f77821c3a27bb9345123':
        return '机械、电路等 130 项制图任务。'
    return (enrich(b) if b.get('source_id') else b).get('summary', '')


def latest_boards(boards):
    """最近一次收录的榜。只传公开短说明，跳转沿用现有详情页。"""
    dated = [b for b in boards if b.get('added') and b.get('kind') in ('models', 'products')]
    if not dated:
        return ''
    day = max(b['added'] for b in dated)
    items = []
    for b in dated:
        if b['added'] != day:
            continue
        name = _esc(b['name'])
        about = _esc(_intro(b))
        items.append(f'''<a href="/{b['kind']}?from=reader#{_esc(b['id'])}" referrerpolicy="same-origin">
            <strong>{name}</strong><span>{about}</span></a>''')
        if len(items) == 3:
            break
    return '<aside id="fresh" aria-label="新收录的榜单"><h2>新榜</h2>' + ''.join(items) + '</aside>'


def _guide(b, related, home):
    publisher = b.get("publisher", "")
    guide = ''
    if b.get('method') and b.get('limits'):
        paragraphs = ''.join(f'<p><strong>{label}</strong>　{_esc(b[key])}</p>'
                             for key, label in (('method', '评测方法'), ('meaning', '选型参考'), ('limits', '适用局限'))
                             if b.get(key) and not b[key].startswith('当你的任务与此榜接近'))
        guide = f'<details class="board-guide"><summary>评测方法与适用范围</summary>{paragraphs}</details>'
    org_url = PUBLISHERS.get(publisher, ('', ''))[1]
    if org_url or publisher == "Terminal-Bench / Vals AI":
        org = profile(b)['机构简介']
        guide += f'<details class="board-guide"><summary>机构简介 · {_esc(publisher)}</summary><p>{_esc(org)} {_link(org_url, "机构资料")}</p></details>'
    if notes := references().get(b['id']):
        citations = ''.join(f'<p>{_esc(r["date"])}　<strong>{_esc(r["label"])}</strong>　{_esc(r["text"])} '
                            f'{_link(r["url"], "原文")}</p>' for r in notes)
        guide += f'<details class="board-guide"><summary>采用与争议 · {len(notes)} 条原文</summary>{citations}</details>'
    stories = (related or {}).get(b['id'], [])
    if isinstance(stories, list):
        links = ''.join(f'<p>{_link(s.get("url", ""), _esc(s["title"]))}</p>'
                        for s in stories[:3] if isinstance(s, dict) and s.get("title"))
        if links:
            search = home + '?' + urlencode({'q': str(b.get('name') or '')})
            guide += f'<details class="board-guide"><summary>相关新闻</summary>{links}<p><a href="{_esc(search)}">读报</a></p></details>'
    return guide


def rank_html(kind, *, static=False, snapshot=None, related=None):
    if kind not in ("models", "products"):
        raise ValueError("未知榜单")
    title = "模型榜" if kind == "models" else "产品榜"
    subject = title[:-1]
    try:
        boards = directory.boards(kind)
    except (OSError, ValueError, KeyError, TypeError):
        boards = []
    try:
        current = board_sync.load(snapshot)
    except (ValueError, OSError, KeyError, TypeError):
        current = board_sync.baseline()
    boards = [b for b in boards if not current.get(b["id"], {}).get("disabled")]
    boards.extend(display_board(s["board"]) for k,s in current.items()
                  if k.startswith("auto-") and s["board"]["kind"] == kind and not s.get('disabled'))
    nav = ("https://read.aistartups.cn/", "models.html", "products.html") if static else NAV
    categories = sorted({str(b.get("category") or "未分类") for b in boards})
    options = ''.join(f'<option value="{_esc(c)}">{_esc(c)}</option>' for c in categories)
    rows, details = [], []
    for b in boards:
        raw_id = b["id"]
        ident = _esc(raw_id)
        cat = _esc(b.get('category', ''))
        name = _esc(b['name'])
        task = _esc(TASKS.get(raw_id) or b['name'])
        publisher = _esc(b.get('publisher', ''))
        label = publisher if name == task else name
        if publisher and publisher not in label:
            label += ' · ' + publisher
        item = current.get(raw_id) or {}
        entries = item.get("rows", [])
        vendor_set = '|'.join(sorted({v for _, n, _ in entries if (v := vendor(kind, raw_id, n))}))
        names = ' '.join(_esc(n) for _,n,_ in entries)
        added = _esc(b.get('added'))
        update = _esc(item['updated'] if item else b.get('updated'))
        checked = _esc(item.get('checked', '')[:10])
        date = f'{update} 更新' if update else (f'{checked} 核对' if checked else '')
        if raw_id == 'metr-horizon' and update:
            date = f'{update} 停更'
        elif item.get('fail'):
            date = f'{checked} 快照'
        about = _esc(_intro(b))
        description = f'<p class="dek">{about}</p>' if about else ''
        rows.append(f'''<article class="board" data-category="{cat}" data-publisher="{publisher}" data-vendors="{_esc(vendor_set)}"
          data-search="{name} {about} {publisher} {cat} {task} {_esc(vendor_set)} {names}" data-updated="{update}" data-added="{added}" data-featured="{'true' if b.get('featured') else 'false'}">
          <h2><a class="detail-link" href="#{ident}">{task}</a></h2>{description}
          <div class="vendor-preview" hidden></div>
          <div class="card-meta">{label}</div>
        </article>''')
        full = ''
        if entries:
            body = ''.join(f'<tr data-vendor="{_esc(vendor(kind, raw_id, n))}"><td>{_esc(r)}</td><td>{_esc(n)}</td><td>{_esc(v)}</td></tr>' for r,n,v in entries)
            score = '分钟' if raw_id == 'metr-horizon' else 'AAC-F1' if raw_id == 'auto-aac-bench' else '成绩'
            note = _esc(board_sync.note(raw_id, b))
            full = f'''<section class="standings" aria-label="全部排名">
              <div class="rank-bar"><h3>排名（{len(entries)}）</h3>
              <details class="within"><summary aria-label="查找{subject}"></summary><input type="search" aria-label="查找{subject}" placeholder="{subject}名"></details></div>
              <table><thead><tr><th scope="col">名次</th><th scope="col">{subject}</th><th scope="col">{score}</th></tr></thead>
              <tbody>{body}</tbody></table><p hidden>没有匹配的{subject}</p></section>
              <p class="basis">{note}</p>'''
        elif b.get('ranking') and b.get('updated') and b.get('evidence'):
            full = '<p>' + _esc(b['ranking']) + '</p>'
        urls = {}
        research = b.get('source_id') == 'public-research'
        urls[b.get('url', '')] = '项目主页' if raw_id == 'auto-aac-bench' else '官方榜单'
        if b.get('official_url'):
            urls[b['official_url']] = '官方原始成绩表'
        if b.get('evidence') and (research or not entries):
            urls[b['evidence']] = '论文出处' if research else '依据'
        sources = ' '.join(_link(url, text) for url, text in urls.items())
        by = publisher if publisher not in name else ''
        meta = ' · '.join(x for x in (name if name != task else publisher, by if name != task else '', date) if x)
        fallback = nav[0] + '?' + urlencode({'q': b['name']})
        details.append(f'''<article class="detail" id="{ident}">
          <div class="breadcrumbs detail-crumbs" aria-label="面包屑">
            <a class="reader-back" href="{_esc(fallback)}" hidden>← 读报</a><a class="back" href="#" aria-label="返回榜单目录">← {title}</a>
            <span class="path"></span></div>
          <div class="detail-head"><h2 tabindex="-1">{task}</h2>{description}<p class="byline">{meta}</p></div>
          {full}<div class="source-links">{sources}</div>{_guide(b, related, nav[0])}
        </article>''')
    archive = '<p><a href="archive.html">历史成绩</a></p>' if static else ''
    return f'''<!doctype html>
        <html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
        <title>{title} · 黄毛 Benchmark</title><style>{CSS}</style></head>
        <body>{masthead(title,nav)}
        <main><div class="directory"><h1 class="sr">{title}</h1>
        <div id="tools" hidden>
          <input id="search" type="search" placeholder="搜{subject}、任务或榜名" aria-label="搜索榜单">
          <div class="browse-modes" role="group" aria-label="浏览方式"><button type="button" data-mode="category">任务</button><button type="button" data-mode="publisher">发起机构</button><button type="button" data-mode="vendor">参评厂商</button></div>
          <div class="groups" aria-label="分组"></div>
          <select id="category" aria-label="分类"><option value="">全部分类</option>{options}</select>
        </div>
        <div class="shelf"><select id="sort" aria-label="排序或筛选"><option value="added">最新收录</option>
        <option value="updated">最近更新</option><option value="featured">黄毛精选</option></select>
        <div class="breadcrumbs"></div><button type="button" id="filter" aria-controls="tools" aria-expanded="false">筛选</button></div>
        <div class="list">{''.join(rows)}<div class="empty" {'hidden' if rows else ''}>暂无可展示的榜单</div></div>{archive}</div>{''.join(details)}</main>
        <script>{JS}</script></body></html>'''

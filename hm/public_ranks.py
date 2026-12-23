"""只读榜单：仅展示仓库中已审核的公开综合评测摘录。"""
from html import escape

from . import site


def rank_html(kind):
    if kind not in ("models", "products"):
        raise ValueError("未知榜单")
    key = "model" if kind == "models" else "product"
    title = "模型榜" if key == "model" else "产品榜"
    try:
        board = site.public_overall()[key]
    except (OSError, ValueError, KeyError, TypeError):
        board = None
    esc = lambda value: escape(str(value), quote=True)
    if board:
        rows = []
        previous = None
        rank = 0
        for position, (name, condition, score) in enumerate(board["entries"], 1):
            if score != previous:
                rank = position
            previous = score
            rows.append(f'<li><span class="number">{rank:02d}</span><span class="name">{esc(name)}<small>{esc(condition)}</small></span><strong>{esc(score)}{("%" if board["metric"] == "任务完成率" else "")}</strong></li>')
        content = f'''<section class="intro"><span class="eyebrow">公开评测摘录 · {esc(board["date"])}</span><h1>{title}</h1><p>{esc(board["benchmark"])} · {esc(board["metric"])}</p></section>
        <section class="card"><div class="cardhead"><div><h2>{esc(board["benchmark"])}</h2><p>{esc(board["metric"])} · 按原始成绩排序，同分并列</p></div></div><ol>{''.join(rows)}</ol></section>
        <section class="method"><h2>测试条件与来源</h2><p>{esc(board["note"])}</p><p>来源 · <a target="_blank" href="{esc(board["url"])}" rel="noopener noreferrer">{esc(board["source"])} ↗</a> · {esc(board["date"])}</p><p>单项评测只反映特定条件下的表现。完整榜单和方法见原始出处。</p></section>'''
    else:
        content = f'''<section class="intro"><span class="eyebrow">公开评测摘录</span><h1>{title}</h1><p>暂无可展示的公开评测数据。</p></section><section class="method"><h2>收录条件</h2><p>需要有可核验的公开来源、评测日期、指标、测试条件，以及至少两个可比较的对象。数据通过校验后才会显示。</p></section>'''
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{title} · 今日读报</title><style>
    *{{box-sizing:border-box}}body{{margin:0;background:#f6f5ef;overflow-wrap:anywhere;color:#183c32;font-family:system-ui,-apple-system,"Microsoft YaHei",sans-serif;line-height:1.6}}a{{color:inherit}}header{{background:#fbfbf7;border-bottom:1px solid #e4ece7}}header>p{{max-width:760px;margin:auto;padding:17px 22px 0;font-size:11px;color:#41634e;font-weight:750;letter-spacing:.06em}}nav{{max-width:760px;margin:auto;display:flex;align-items:center;gap:28px;padding:13px 22px 0;white-space:nowrap}}nav a{{padding-bottom:10px;text-decoration:none;font-size:14px;color:#64786e}}nav a[aria-current]{{border-bottom:2px solid #315c41;color:#164b39;font-weight:700}}main{{max-width:760px;margin:auto;padding:34px 22px 80px}}.eyebrow{{font-size:12px;letter-spacing:.1em;color:#71877b}}h1{{font-size:38px;line-height:1.2;margin:12px 0}}.intro p,.cardhead p{{color:#718077;margin:8px 0}}.card{{background:#fff;margin-top:26px;border:1px solid #e3ebe5;border-radius:14px;overflow:hidden}}.cardhead{{padding:22px 24px;border-bottom:1px solid #e9efeb}}h2{{font-size:18px;margin:0}}ol{{list-style:none;margin:0;padding:0}}li{{display:flex;align-items:center;gap:20px;padding:17px 24px;border-bottom:1px solid #edf2ee}}li:last-child{{border:0}}.number{{width:28px;color:#90a398;font-size:13px}}.name{{flex:1;font-weight:650;min-width:0}}small{{display:block;color:#788a80;font-size:12px;font-weight:400}}strong{{font-size:19px;white-space:nowrap}}.method{{margin-top:32px;padding:24px;background:#f5f8f5;border-radius:14px;color:#52695c;font-size:14px}}.method h2{{color:#183c32}}.method p:last-child{{margin-bottom:0}}.method a{{color:#236348}}@media(max-width:600px){{nav{{gap:27px}}main{{padding:36px 20px 60px}}h1{{font-size:32px}}li{{padding:16px;gap:12px}}.cardhead{{padding:20px 16px}}}}
    </style></head><body><header><p>黄毛 Benchmark / AI Startups</p><nav aria-label="主导航"><a href="/">读报</a><a href="/models"{' aria-current="page"' if kind == 'models' else ''}>模型榜</a><a href="/products"{' aria-current="page"' if kind == 'products' else ''}>产品榜</a></nav></header><main>{content}</main></body></html>'''

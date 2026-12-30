"""公开榜单和自动新闻之间的可追溯关联，不生成编辑观点。"""
import re
from collections import Counter
from urllib.parse import parse_qsl, urlencode, urlsplit

from . import digest, intel, mobile, news_policy, public_feed, reading

_VERSION = re.compile(r'(?<!\w)(?:v\s*)?\d+(?:\.\d+)+(?!\w)', re.I)
_NAMED_NEW = re.compile(r'\b[a-z0-9_-]+(?:bench|eval)\b|(?:发布|推出|提出|上线)\s*[A-Za-z][A-Za-z0-9_-]{2,}|(?:发布|推出|提出|上线).{0,5}[《“][^》”]{2,40}[》”]', re.I)
_ADOPTION = re.compile(r'(?:我们|本团队|研究团队|研究人员|作者|团队).{0,16}(?:使用|采用|选用|复测|实测)|(?:使用|采用|选用).{0,35}(?:进行|开展|作为|测试|评测|复测)|(?:独立实测|自行测试|自行复测)')
_EVENT = re.compile(r'复测|复现|质疑|争议|回应|更正|撤回|纠错|独立.{0,8}测试')
_OWN_TEST = re.compile(r'我们.{0,12}(?:独立|自行).{0,8}(?:测试|复测|复现)|(?:we|our team)\s+(?:independently\s+)?(?:tested|retested|replicated)', re.I)
_MAJOR = re.compile(r'(?:发布|推出|上线|升级|更新|引入).{0,25}(?:版本|题集|任务集|评分规则)|(?:版本|题集|任务集|评分规则).{0,25}(?:发布|推出|升级|更新|调整)|\b(?:release|launch|introduc|updat)\w*.{0,50}(?:version|dataset|scoring|tasks?)', re.I)
_ROUTINE = re.compile(r'例行|常规更新|日常更新|新增.{0,10}模型|更新.{0,10}(?:成绩|分数|排名)|文档|界面|配色|修复链接', re.I)


def _normal(value):
    return re.sub(r'\s+', ' ', str(value or '').casefold()).strip()


def _contains(text, name):
    if not name or len(name) < 4:
        return False
    # 不让 Bench 匹配 BenchPro，也不从厂商名推导榜单。
    pattern = re.sub(r'(?:\\ |\\-)+', lambda _: r'[\s-]+', re.escape(name))
    # 版本号不能匹配其更长的小版本。
    return bool(re.search(r'(?<![a-z0-9])' + pattern + r'(?![a-z0-9]|\.\d)', text, re.I))


def _url_key(url):
    try:
        p = urlsplit(url)
        return (p.hostname or '').lower(), p.path.rstrip('/'), p.query
    except (ValueError, TypeError):
        return '', '', ''


def _board_url_key(url):
    """仅忽略常见推广参数；保留可能决定榜单或分榜的查询参数。"""
    host, path, query = _url_key(url)
    params = [(k, v) for k, v in parse_qsl(query, keep_blank_values=True)
              if not k.casefold().startswith('utm_') and k.casefold() not in {'gclid', 'fbclid'}]
    return host, path, urlencode(sorted(params))


def _explicit_aliases(board):
    # 只映射明确对应的榜单，不以机构名或可能有歧义的缩写推断。
    name = _normal(board['name'])
    aliases = {
        'vals ai · claim bench': ('claimbench',),
        'vals ai · claimbench': ('claim bench',),
        "scale ai · humanity's sixth sense": ('humanity’s sixth sense',),
        'scale ai · humanity’s sixth sense': ("humanity's sixth sense",),
        'arena · 文本对话': ('chatbot arena',),
    }
    return aliases.get(name, ())


def _unversioned_match(text, name):
    if not _contains(text, name):
        return False
    pattern = re.sub(r'(?:\\ |\\-)+', lambda _: r'[\s-]+', re.escape(name))
    return not re.search(r'(?<![a-z0-9])' + pattern + r'[\s-]+v?\d+(?:\.\d+)*(?![a-z0-9])', text, re.I)


def _explicit_match(text, board):
    for alias in _explicit_aliases(board):
        if not _unversioned_match(text, alias):
            continue
        if alias == 'chatbot arena':
            # Chatbot Arena 也被用作多个模态和任务榜的统称。
            qualifiers = r'(?<![a-z])(?:image|vision|video|search|document|webdev|web development)(?![a-z])|图片|图像|视觉|视频|搜索|文档|网页'
            if re.search(r'(?:' + qualifiers + r').{0,20}chatbot[\s-]+arena|chatbot[\s-]+arena.{0,20}(?:' + qualifiers + r')', text, re.I):
                continue
        return True
    return False


def _public_row(row):
    """复用公开站完整校验，避免私人字段或未经授权的改写进入输出。"""
    if not isinstance(row, dict) or not row.get('编号'):
        return None
    if not row.get('中文摘要') and not digest.chinese(row.get('摘要') or '') and not reading._reading_note(row):
        return None
    snapshot = mobile.export([row], comparisons_only=True)
    events = public_feed.public_feed(snapshot)['events']
    if not events:
        return None
    item = events[0]['sources'][0]
    decision = reading.news_decision(row)
    if decision['decision'] != 'ready':
        return None
    return item, decision


def _alias(board):
    name = _normal(board["name"])
    base, _, short = name.partition(" · ")
    if base in ("vals ai", "scale ai") and short:
        base = short.split(" · ", 1)[0]
    return name, base


def _pending_clue(row, aliases, known):
    # 待译线索只在情报表原记录打标，不写入榜单证据或公开读报。
    if (row.get("采集方式") != "自动" or row.get("收件编号") or not row.get("编号")
            or row.get("筛选反馈") == "不相关" or row.get("状态") in ("合并", "忽略")
            or _board_url_key(row.get("原始链接")) in known):
        return False
    event = " ".join(str(row.get(k) or "") for k in ("标题","摘要"))
    if not _NAMED_NEW.search(event) or _ROUTINE.search(event):
        return False
    decision = reading.news_decision(row)
    if decision["decision"] != "ready" or decision["code"] not in ("B01", "B02"):
        return False
    if decision["code"] == "B02" and not _MAJOR.search(event):
        return False
    if any(_contains(_normal(row.get("标题")), name) for name,_ in aliases):
        return False
    return bool(mobile.export([row])["events"])


def build(boards, rows, *, associations=None):
    """返回 (榜单编号到证据, 情报编号到关联)。输入只读，不调用外部服务。"""
    boards = [b for b in boards if isinstance(b, dict) and b.get('id')
              and public_feed._text(b.get('name'), 220)]
    by_board = {b['id']: {'相关新闻': '', '采用与争议': ''} for b in boards}
    by_news = {}
    aliases = [_alias(board) for board in boards]
    counts = Counter(base for _, base in aliases)
    url_counts = Counter(url for board in boards for url in {
        _board_url_key(board.get('url', '')), _board_url_key(board.get('evidence', ''))}
        if url[0])
    accepted = []
    for row in rows:
        result = _public_row(row)
        if not result:
            if isinstance(row, dict) and _pending_clue(row, aliases, url_counts):
                by_news[row["编号"]] = {"关联榜单":"", "各方回应":"", "选型参考":"", "新榜线索":True}
            continue
        item, decision = result
        title, summary = item['title'], item['summary']
        paper = re.fullmatch(r'https://arxiv\.org/abs/(\d{4}\.\d{4,5})(v\d+)?', item['url'])
        refs = row.get('引用链接') or []
        refs = refs.split() if isinstance(refs, str) else refs
        cited_papers = [re.fullmatch(r'https://arxiv\.org/(?:abs|html)/(\d{4}\.\d{4,5})(v\d+)?', u)
                        for u in refs if isinstance(u, str)] if isinstance(refs, list) else []
        # 中文展示内容和原始标题仅用于精确匹配；不输出英文正文。
        text = _normal(' '.join((title, summary, str(row.get('标题') or ''), str(row.get('摘要') or '')[:2000])))
        matches = []
        found_versions = set(_VERSION.findall(text))
        # 公开链接可能已去掉查询参数；匹配时保留原始链接中的分榜参数。
        link_key = _board_url_key(row.get('原始链接') or item['url'])
        for board, (name, base) in zip(boards, aliases):
            versions = set(_VERSION.findall(name))
            exact = (_contains(text, name) if versions else _unversioned_match(text, name)) or (
                _explicit_match(text, board)
                and not any(other is not board and any(
                    _contains(_normal(other['name']), alias) or alias in _explicit_aliases(other)
                    for alias in _explicit_aliases(board)) for other in boards))
            # 较短名称是另一榜名称的前缀时，长名称不能自动代表短榜。
            extended = any(other != name and other.startswith(name + ' ')
                           and _contains(text, other) for other, _ in aliases)
            if extended:
                exact = False
            # 完整名称以外，只有无歧义、无缺失版本的名称可匹配。
            short = (not extended and counts[base] == 1 and base != _normal(board.get('publisher'))
                     and base not in {'metr', 'arena', 'artificial analysis', 'vals', 'matharena'}
                     and (_contains(text, base) if versions else _unversioned_match(text, base))
                     and (not versions or versions <= found_versions))
            linked = (url_counts[link_key] == 1 and link_key in
                      {_board_url_key(board.get('url', '')), _board_url_key(board.get('evidence', ''))})
            # 论文摘要页与同一篇文章的明确版本结果表可以直接关联。
            cited = (board.get('source_id') == 'public-research' and any(
                ref and re.fullmatch(r'https://arxiv\.org/html/' + re.escape(ref[1])
                                     + (ref[2] or r'v\d+') + r'#[A-Za-z0-9.]+', board.get('evidence', ''))
                for ref in (paper, *cited_papers)))
            if cited or exact or short or (linked and (not versions or not found_versions or versions <= found_versions)):
                matches.append(board)
        if associations is not None:
            associations[row['编号']] = [b['id'] for b in matches]
        names = '、'.join(b['name'] for b in matches)
        hints = []
        for board in matches:
            for field in ('meaning', 'limits'):
                hint = public_feed._text(board.get(field), 220)
                if hint and digest.chinese(hint) and hint not in hints:
                    hints.append(hint)
        # 只使用正文已经明确写出的限制句，不拼接英文原文。
        for sentence in re.split(r'(?<=[。！？])', summary):
            if re.search(r'仅|不代表|不能|局限|限制|不包括|不宜|不可', sentence) and mobile.clean(sentence, 180):
                if sentence not in hints:
                    hints.append(sentence)
                break
        event_text = ' '.join((str(row.get('标题') or ''), str(row.get('摘要') or ''), title, summary))
        # 标题若指向同一评测的未收录版本，不能因旧版本在正文中出现而丢失线索。
        title_text = _normal(str(row.get('标题') or '') + ' ' + title)
        new_version = False
        for _, name in aliases:
            version = _VERSION.search(name)
            if not version:
                continue
            stem = name[:version.start()].rstrip(' -v')
            if len(stem) < 4 or stem in {'metr', 'arena', 'vals'}:
                continue
            target = re.search(r'(?<![a-z0-9])' + re.escape(stem) +
                               r'\s*[- ]?v?\s*(\d+(?:\.\d+)+)(?![a-z0-9])', title_text, re.I)
            if target and not any(_contains(_normal(b['name']), stem + ' ' + target.group(1))
                                  or _contains(_normal(b['name']), stem + ' v' + target.group(1))
                                  for b in boards):
                new_version = True
                break
        clue = ((not matches or new_version) and decision['code'] in ('B01', 'B02')
                and not _ROUTINE.search(event_text)
                and ((decision['code'] == 'B01' and _NAMED_NEW.search(event_text))
                     or (decision['code'] == 'B02' and _MAJOR.search(event_text))))
        by_news[row['编号']] = {'关联榜单': names, '各方回应': '', '选型参考': ' '.join(hints[:2]), '新榜线索': bool(clue)}
        accepted.append((row, item, decision, matches))

    # 将同一文章视为一个来源；每个榜最多展示三篇代表文章。
    for board in boards:
        candidates = [(r, i, d) for r, i, d, matches in accepted if board in matches]
        unique = {}
        for row, item, decision in candidates:
            key = _url_key(intel.article_key({**row, '原始链接': item['url']}))
            unique.setdefault(key, []).append((row, item, decision))
        chosen = []
        for group in unique.values():
            rep = intel.representative([x[0] for x in group])
            chosen.append(next(x for x in group if x[0] is rep))
        chosen.sort(key=lambda x: x[1].get('published', ''), reverse=True)
        by_board[board['id']]['相关新闻'] = '\n'.join(f"{i['title']} {i['url']}" for _, i, _ in chosen[:3])
        # 一手有日期的报道可归属争议；绝不将猜测或转载写成事实。
        reports = []
        for row, item, decision in chosen:
            date = str(item.get('published') or '')[:10]
            if (decision['code'] in ('B05', 'B06', 'B07') and decision['basis'] not in ('转述', '待核实')
                    and not row.get('引用链接')
                    and not news_policy._REPOST_ROLE.search(str(news_policy._SOURCES.get(row.get('信源编号'), {}).get('role') or ''))
                    and re.fullmatch(r'\d{4}-\d{2}-\d{2}', date) and _EVENT.search(item['title'])):
                reports.append(f"{date} {item['source']}：{item['title']} {item['url']}")
        for row, item, decision in chosen:
            date = str(item.get('published') or '')[:10]
            if (not re.fullmatch(r'\d{4}-\d{2}-\d{2}', date) or row.get('引用链接')
                    or decision['basis'] != '独立实测'
                    or news_policy._REPOST_ROLE.search(str(news_policy._SOURCES.get(row.get('信源编号'), {}).get('role') or ''))
                    or not _OWN_TEST.search(str(row.get('标题') or '') + ' ' + str(row.get('摘要') or ''))):
                continue
            name, base = _alias(board)
            for sentence in re.split(r'(?<=[。！？])', item['summary']):
                sentence = re.sub(r'^\s*【(?:背景|过程|结果)】', '', sentence).strip()
                if (_ADOPTION.search(sentence) and (_contains(_normal(sentence), name)
                        or (counts[base] == 1 and base != _normal(board.get('publisher'))
                            and base not in {'metr', 'arena', 'artificial analysis', 'vals', 'matharena'}
                            and _contains(_normal(sentence), base))) and public_feed._text(sentence, 180)):
                    reports.append(f"{date} {item['source']}：{sentence} {item['url']}")
                    break
        by_board[board['id']]['采用与争议'] = '\n'.join(dict.fromkeys(reports[:3]))

    # 仅在既有事件聚类认定同题、另一方明确独立实测时展示其原始标题。
    if accepted:
        lookup = {id(row): (item, decision) for row, item, decision, _ in accepted}
        for group in intel.clusters([x[0] for x in accepted]):
            for row in group:
                other = []
                for peer in group:
                    item, decision = lookup[id(peer)]
                    if (peer is row or intel.origin(peer) == intel.origin(row)
                            or _url_key(item['url']) == _url_key(lookup[id(row)][0]['url'])
                            or _url_key(item['url'])[0] == _url_key(lookup[id(row)][0]['url'])[0]
                            or peer.get('引用链接')
                            or news_policy._REPOST_ROLE.search(str(news_policy._SOURCES.get(peer.get('信源编号'), {}).get('role') or ''))
                            or decision['basis'] != '独立实测'
                            or not _OWN_TEST.search(str(peer.get('标题') or '') + ' ' + str(peer.get('摘要') or ''))
                            or not _EVENT.search(item['title'])):
                        continue
                    other.append(f"{item['source']}：{item['title']} {item['url']}")
                by_news[row['编号']]['各方回应'] = '\n'.join(dict.fromkeys(other))
    return by_board, by_news

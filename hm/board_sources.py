"""公开论文中的可定位结果表；只读取固定主机，不执行页面内容。"""
import csv
import io
import json
import hashlib
import re
from html import unescape
from urllib.parse import urljoin, urlsplit
from urllib.error import HTTPError
from urllib.request import Request, build_opener
from . import board_feed

SOURCE = 'public-research'
# 官方新闻中的作者身份可由论文扉页复核，不把网页脚本视为可信输入。
CAD_PAPER = 'https://arxiv.org/html/2612.41332v1#S5.T1'
CAD_TEAM = '香港中文大学 MMLab、Alibaba Token Foundry 等'
AAC_URL = 'https://hieugiaosu.github.io/AAC-Bench/'
AAC_RAW = 'https://raw.githubusercontent.com/hieugiaosu/AAC-Bench/main/docs/leaderboard.md'
AAC_PAPER = 'https://arxiv.org/html/2612.40235v1#S4.T3'
_PAPER = re.compile(r'https://arxiv\.org/html/(\d{4}\.\d{4,5}v\d+)#(S\d+(?:\.S\d+)*\.T\d+)\Z')
_ARXIV = re.compile(r'https://arxiv\.org/(?:abs|html)/(\d{4}\.\d{4,5}(?:v\d+)?)(?:#[A-Za-z0-9.]+)?\Z')
_PROJECT = re.compile(r'https://[A-Za-z0-9-]+\.github\.io/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]*\Z')
_RAW = re.compile(r'https://raw\.githubusercontent\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/(?:main|master)/[A-Za-z0-9_./-]+\.(?:md|csv|json|html)\Z')


def _id(url):
    return 'auto-' + hashlib.sha256(url.encode()).hexdigest()[:20]


def _safe(url):
    return (url == AAC_RAW or bool(_PAPER.fullmatch(url)) or
            bool(_PROJECT.fullmatch(url)) and '..' not in url or
            bool(_RAW.fullmatch(url)) and '..' not in url and '//' not in url.split('.com/', 1)[1])


def get(url):
    from .board_discovery import _NoRedirect
    if not _safe(url) and not re.fullmatch(r'https://arxiv\.org/(?:abs|html)/\d{4}\.\d{4,5}(?:v\d+)?', url):
        raise ValueError('不允许访问该地址')
    try:
        with build_opener(_NoRedirect).open(Request(url.split('#')[0], headers={'User-Agent': 'Huangmao-Reader/1.0'}), timeout=15) as r:
            data = r.read(10_000_001)
        if len(data) > 10_000_000:
            raise ValueError('页面过大')
        return data.decode('utf-8-sig')
    except HTTPError as exc:
        raise OSError('公开页面无法读取') from exc


def trusted(c):
    if not isinstance(c, dict) or c.get('source_id') != SOURCE or c.get('kind') not in ('models', 'products'):
        return False
    url, evidence = c.get('url'), c.get('evidence')
    official = c.get('official_url', '')
    if official and (not isinstance(official, str) or not (_RAW.fullmatch(official) or _PROJECT.fullmatch(official)) or not _safe(official)):
        return False
    if url == AAC_URL:
        return c.get('id') == 'auto-aac-bench' and c.get('kind') == 'models' and evidence == AAC_PAPER and c.get('publisher') == 'AAC-Bench' and official in ('', AAC_RAW)
    return (isinstance(url, str) and bool(_PAPER.fullmatch(url)) and evidence == url
            and c.get('id') == _id(url) and c.get('publisher') == (CAD_TEAM if url == CAD_PAPER else '论文作者'))


def _aac_candidate(origin):
    return dict(id='auto-aac-bench', kind='models', name='AAC-Bench', publisher='AAC-Bench',
                url=AAC_URL, evidence=AAC_PAPER, source_id=SOURCE, origin_id=origin,
                category='音频与语音', summary='比较模型在语音场景中的主动响应表现。')


def _figure(page, fragment):
    match = re.search(r'<figure\b[^>]*\bid=["\']' + re.escape(fragment) + r'["\'][^>]*>.*?</figure\s*>', page, re.I | re.S)
    if not match:
        raise ValueError('未找到论文结果表')
    return match.group()


def _plain(s):
    s = re.sub(r'<annotation\b[^>]*>.*?</annotation\s*>', '', s, flags=re.I | re.S)
    return ' '.join(unescape(re.sub(r'<[^>]*>', ' ', s)).split())


def _html_rows(fragment):
    tables = re.findall(r'<table\b[^>]*>.*?</table\s*>', fragment, re.I | re.S)
    if len(tables) != 1:
        raise ValueError('结果表不唯一')
    return [[_plain(c) for c in re.findall(r'<t[dh]\b[^>]*>(.*?)</t[dh]\s*>', row, re.I | re.S)]
            for row in re.findall(r'<tr\b[^>]*>(.*?)</tr\s*>', tables[0], re.I | re.S)]


def _pairs(pairs):
    seen = set()
    for name, score in pairs:
        if not isinstance(name, str) or not name.strip() or name.strip().casefold() in seen:
            raise ValueError('对象缺失或重复')
        seen.add(name.strip().casefold())
        if not isinstance(score, str) or not re.fullmatch(r'\d+(?:\.\d+)?%?', score.strip()):
            raise ValueError('成绩缺失或模糊')
    if len({score.strip().endswith('%') for _, score in pairs}) != 1:
        raise ValueError('成绩单位不一致')
    return board_feed.check({'rows': board_feed._sort([(n.strip(), s.strip()) for n, s in pairs]), 'updated': ''})


def _ranked(pairs, ranks):
    # Validate names, scores, units and row count using the same rules as unranked data.
    _pairs(pairs)
    if any(not re.fullmatch(r'[1-9]\d*', str(rank).strip()) for rank in ranks):
        raise ValueError('名次不明确')
    rows = [[int(rank), name.strip(), score.strip()] for rank, (name, score) in zip(ranks, pairs)]
    return board_feed.check({'rows': rows, 'updated': ''})


def _aac_markdown(page):
    if 'condition A' not in page or 'every clip (2254)' not in page or 'five policies' not in page:
        raise ValueError('AAC 条件不符')
    tables = [line for line in page.splitlines() if line.strip().startswith('|')]
    rows = [[x.strip() for x in line.strip().strip('|').split('|')] for line in tables]
    if len(rows) < 5 or rows[0] != ['Model','Open','Params','F1','R','P','FAR ↓','F1','R','P','FAR ↓'] or len(rows[2]) != 11 or rows[2][7] != '*all*':
        raise ValueError('AAC 表头异常')
    pairs = []
    for r in rows[3:]:
        if len(r) != 11:
            raise ValueError('AAC 表格不完整')
        if r[0] in ('Human (majority)', 'Human (at least 1)'):
            if r[7:] != ['-'] * 4:
                raise ValueError('AAC 参照组异常')
            continue
        pairs.append((r[0], r[7]))
    if any(not re.fullmatch(r'\d+(?:\.\d+)?', score) or float(score) > 100 for _, score in pairs):
        raise ValueError('AAC-F1 超出范围')
    return _pairs(pairs)


def _aac_paper(page):
    figure = _figure(page, 'S4.T3')
    visible = _plain(figure)
    if not all(x in visible for x in ('2254', '523', 'Main results with audio input (A)', 'macro action F1 over five policies')):
        raise ValueError('论文条件不符')
    rows = _html_rows(figure)
    if len(rows) < 5 or len(rows[1]) != 11 or rows[1][0] != 'Model' or not rows[1][7].startswith('F1 ↑'):
        raise ValueError('论文表头异常')
    pairs = []
    for r in rows[2:]:
        if len(r) != 11:
            raise ValueError('论文表不完整')
        if r[0] in ('Human (majority)', 'Human (at least 1)'):
            if any(x not in ('–', '-') for x in r[7:]):
                raise ValueError('论文参照组异常')
            continue
        pairs.append((re.sub(r'\s*\([^()]*\d{4}[^()]*\)\s*$', '', r[0]), r[7]))
    if any(not re.fullmatch(r'\d+(?:\.\d+)?', score) or float(score) > 100 for _, score in pairs):
        raise ValueError('AAC-F1 超出范围')
    return _pairs(pairs)


def _named_overall(page, text):
    """用论文标题、主表标题和总分列互证。论文版本和表号共同限定数据范围。"""
    title = re.search(r'<title\b[^>]*>\s*([A-Za-z][A-Za-z0-9-]{2,64})\s*:', page, re.I)
    if (title and re.search(r'\b' + re.escape(title[1]) + r'\s+benchmark\b', text, re.I)
            and re.search(r'\boverall score\b', text, re.I)
            and not re.search(r'\b(?:subset|ablation|per.domain|per.task|example|pilot)\b', text, re.I)):
        return title[1]
    return ''


def _generic(page, fragment):
    figure = _figure(page, fragment)
    caption = re.search(r'<figcaption\b[^>]*>(.*?)</figcaption\s*>', figure, re.I | re.S)
    text = _plain(caption.group(1)) if caption else ''
    named = _named_overall(page, text)
    if not named and (not re.search(r'\b(?:benchmark|leaderboard)\b', text, re.I)
                      or not re.search(r'\bversion\s+v?\d+(?:\.\d+)*\b', text, re.I)):
        raise ValueError('缺少明确评测与版本')
    rows = _html_rows(figure)
    if named and rows and rows[0] in (['', 'Evaluation', 'Rollout Statistics'], ['', 'Evaluation']):
        rows = rows[1:]
    ranked = bool(rows and rows[0] and rows[0][0].casefold() == 'rank')
    if ranked and any(not r for r in rows[1:]):
        raise ValueError('结果表结构不完整')
    ranks = [r[0] for r in rows[1:]] if ranked else []
    if ranked:
        rows = [r[1:] for r in rows]
    if len(rows) < 3 or not rows[0] or rows[0][0] not in ('Model', 'Product'):
        raise ValueError('结果表对象不明确')
    head = rows[0]
    metrics = ('Score ↑', 'Accuracy ↑', 'F1 ↑')
    if named:
        if head.count('Overall ↑') != 1 or any(
                h not in ('Turns', 'Tokens (M) †', 'Tool calls')
                and not re.fullmatch(r'[A-Za-z][A-Za-z0-9 @._%/-]*(?: ↑| ↓)', h) for h in head[1:]):
            raise ValueError('总分、指标或配置不明确')
        idx = head.index('Overall ↑')
    elif len(head) == 2 and head[1] in metrics:
        idx = 1
    else:
        primary = re.search(r'\bprimary metric (?:is|:)\s*(score|accuracy|f1)\b', text, re.I)
        eligible = [i for i, h in enumerate(head) if primary and h.casefold() == primary.group(1).casefold() + ' ↑']
        # Extra columns must themselves be numeric metrics, never configuration or grouping fields.
        if len(eligible) != 1 or any(not re.fullmatch(r'[A-Za-z][A-Za-z0-9 @._%/-]*(?: ↑| ↓)', h) for h in head[1:]):
            raise ValueError('结果表主指标不明确')
        idx = eligible[0]
    if any(len(r) != len(head) for r in rows[1:]):
        raise ValueError('结果表结构不完整')
    if any(not re.fullmatch(r'\d+(?:\.\d+)?%?', cell) for r in rows[1:] for cell in r[1:]):
        raise ValueError('结果表存在缺失或混合分组')
    if any(len({r[i].endswith('%') for r in rows[1:]}) != 1 for i in range(1, len(head))):
        raise ValueError('成绩单位不一致')
    pairs = [(r[0], r[idx]) for r in rows[1:]]
    return (_ranked(pairs, ranks) if ranked else _pairs(pairs)), head[idx], text, head[0]


def _matching_project(page, read, paper, scores):
    """在论文所链接的项目中查同表。只解码静态 JSON 数据，绝不运行网站脚本。"""
    sites = {u for u, label in re.findall(
        r'<a\b[^>]*\bhref=["\'](https://[A-Za-z0-9-]+\.github\.io/[A-Za-z0-9_./-]*)["\'][^>]*>(.*?)</a\s*>',
        page, re.I | re.S) if _safe(u) and re.search('project', _plain(label), re.I)}
    if len(sites) != 1:
        return None
    site = sites.pop()
    project = read(site)
    work = _PAPER.fullmatch(paper)[1].split('v')[0]
    if ('https://arxiv.org/abs/' + work not in project or 'data-rank-key="overall"' not in project
            or not re.search(r'<script\b[^>]*\bsrc=["\']results\.js["\']', project)):
        return None
    source = read(urljoin(site, 'results.js'))
    table = re.search(r'\bconst\s+models\s*=\s*(\[.*?\])\s*;', source, re.S)
    if not table or not re.search(r'overall:\s*\{\s*index:\s*1,\s*name:\s*"Overall score"', source):
        return None
    rows = json.loads(table[1], parse_float=str, parse_int=str)
    if not isinstance(rows, list) or any(not isinstance(r, list) or len(r) < 2 for r in rows):
        raise ValueError('原榜格式已变化')
    data = _pairs([(r[0], r[1]) for r in rows])
    if data['rows'] != scores['rows']:
        raise ValueError('项目总分与论文同组成绩不一致')
    return data, site


def _official(page, read, metric, caption, subject):
    # Only a project link explicitly labelled by the paper can authorize a repository.
    links = re.findall(r'<a\b[^>]*\bhref=["\'](https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/?["\'][^>]*>(.*?)</a\s*>', page, re.I | re.S)
    repos = {url.rstrip('/') for url, label in links if re.search(r'official|project', _plain(label), re.I)}
    project_links = re.findall(r'<a\b[^>]*\bhref=["\'](https://[A-Za-z0-9-]+\.github\.io/[A-Za-z0-9_./-]*)["\'][^>]*>(.*?)</a\s*>', page, re.I | re.S)
    sites = {url for url, label in project_links if _safe(url) and re.search(r'official|project', _plain(label), re.I)}
    if not repos and not sites:
        return None
    if not repos:
        if len(sites) != 1:
            raise ValueError('论文项目来源不唯一')
        address = sites.pop()
        content = read(address)
        version = re.search(r'\bversion\s+(v?\d+(?:\.\d+)*)\b', caption, re.I).group(1).lower().lstrip('v')
        if not re.search(r'\bleaderboard\b', _plain(content), re.I) or not re.search(r'\bversion\s+v?' + re.escape(version) + r'(?![\d.])', _plain(content), re.I):
            raise ValueError('官方榜的版本不明确')
        links = re.findall(r'<a\b[^>]*\bhref=["\']([^"\']+)["\'][^>]*>(.*?)</a\s*>', content, re.I | re.S)
        paths = [path for path, label in links if re.fullmatch(r'leaderboard', _plain(label), re.I)]
        if len(paths) > 1:
            raise ValueError('官方榜不唯一')
        if paths:
            path = paths[0]
            if not re.fullmatch(r'[A-Za-z0-9_./-]+\.(?:csv|json|html)', path, re.I) or '..' in path or path.startswith('/'):
                raise ValueError('官方榜地址不安全')
            target = urljoin(address if address.endswith('/') else address + '/', path)
            if not _safe(target) or urlsplit(target).hostname != urlsplit(address).hostname:
                raise ValueError('官方榜地址不安全')
            address, content = target, read(target)
            ext = path.rsplit('.', 1)[-1].lower()
        else:
            ext = 'html'
        return _official_rows(content, ext, address, subject, metric)
    if len(repos) != 1:
        raise ValueError('论文项目来源不唯一')
    repo = repos.pop().replace('https://github.com/', 'https://raw.githubusercontent.com/')
    try:
        readme = read(repo + '/main/README.md')
    except OSError:
        return None
    version = re.search(r'\bversion\s+(v?\d+(?:\.\d+)*)\b', caption, re.I).group(1).lower().lstrip('v')
    if not re.search(r'\bleaderboard\b', readme, re.I) or not re.search(r'\bversion\s+v?' + re.escape(version) + r'(?![\d.])', readme, re.I):
        raise ValueError('官方榜的版本不明确')
    paths = re.findall(r'\[leaderboard\]\(([^)]+)\)', readme, re.I)
    if len(paths) > 1:
        raise ValueError('官方榜不唯一')
    if paths:
        path = paths[0]
        if not re.fullmatch(r'[A-Za-z0-9_./-]+\.(?:md|csv|json|html)', path, re.I) or '..' in path or path.startswith('/'):
            raise ValueError('官方榜地址不安全')
        address = repo + '/main/' + path
        if not _safe(address):
            raise ValueError('官方榜地址不安全')
        content = read(address)
        ext = path.rsplit('.', 1)[-1].lower()
    else:
        content, ext = readme, 'md'
        address = repo + '/main/README.md'
    return _official_rows(content, ext, address, subject, metric)


def _official_rows(content, ext, address, subject, metric):
    if ext == 'json':
        obj = json.loads(content)
        if not isinstance(obj, list) or not obj or any(not isinstance(x, dict) for x in obj):
            raise ValueError('官方 JSON 分组不明确')
        if any(len({str(k).lower() for k in x}) != len(x) for x in obj):
            raise ValueError('官方 JSON 字段重复')
        obj = [{str(k).lower(): v for k, v in x.items()} for x in obj]
        keys = set(obj[0])
        if keys not in ({subject.lower(), 'score'}, {'rank', subject.lower(), 'score'}) or any(set(x) != keys for x in obj):
            raise ValueError('官方 JSON 分组不明确')
        if any(not isinstance(x[subject.lower()], str) for x in obj):
            raise ValueError('对象缺失')
        fields = (['rank'] if 'rank' in keys else []) + [subject.lower(), 'score']
        rows = [[('Rank' if f == 'rank' else subject if f == subject.lower() else metric) for f in fields]] + [[str(x[f]) if x[f] is not None else '' for f in fields] for x in obj]
    elif ext == 'csv':
        rows = list(csv.reader(io.StringIO(content)))
    elif ext == 'html':
        rows = _html_rows(content)
    else:
        lines = [line for line in content.splitlines() if line.strip().startswith('|')]
        rows = [[x.strip() for x in line.strip().strip('|').split('|')] for line in lines]
        if len(rows) > 1 and all(re.fullmatch(r':?-{3,}:?', x) for x in rows[1]):
            rows.pop(1)
    ranked = bool(rows and rows[0] and rows[0][0].strip().casefold() == 'rank')
    if ranked:
        ranks = [r[0] for r in rows[1:] if r]
        rows = [r[1:] for r in rows]
    if (len(rows) < 3 or len(rows[0]) != 2 or rows[0][0].strip().casefold() != subject.casefold()
            or rows[0][1].strip().casefold().removesuffix(' ↑') != metric.casefold().removesuffix(' ↑')
            or any(len(r) != 2 for r in rows[1:])):
        raise ValueError('官方榜指标或分组不明确')
    pairs = [(r[0], r[1]) for r in rows[1:]]
    return (_ranked(pairs, ranks) if ranked else _pairs(pairs)), address


def discover_source(source, *, get=None):
    if not isinstance(source, dict):
        return []
    links = []
    for k in ('原始链接', '引用链接'):
        value = source.get(k)
        links.extend(value if isinstance(value, list) else [value])
    origin = source.get('信源编号') or ''
    for link in links:
        if not isinstance(link, str):
            continue
        if link.rstrip('/') == AAC_URL.rstrip('/') or re.fullmatch(r'https://arxiv\.org/(?:abs|html)/2612\.40235(?:v1)?(?:#S\d+\.T\d+)?', link):
            return [_aac_candidate(origin)]
        m = _ARXIV.fullmatch(link)
        if not m:
            continue
        paper_id = m.group(1)
        if not re.search(r'v\d+$', paper_id):
            try:
                abstract = (get or globals()['get'])('https://arxiv.org/abs/' + paper_id)
            except (OSError, ValueError, UnicodeError):
                continue
            # arXiv history lists only prior versions as links. Its og:url identifies
            # the current version, including the common single-version case.
            versions = re.findall(r'<meta\s+property=["\']og:url["\']\s+content=["\']https://arxiv\.org/abs/' + re.escape(paper_id) + r'v(\d+)["\']', abstract, re.I)
            if len(versions) != 1:
                continue
            history = [int(v) for v in re.findall(r'href=["\'](?:https://arxiv\.org)?/abs/' + re.escape(paper_id) + r'v(\d+)["\']', abstract)]
            if history and max(history) > int(versions[0]):
                continue
            paper_id += 'v' + versions[0]
        url = 'https://arxiv.org/html/' + paper_id
        try:
            page = (get or globals()['get'])(url)
        except (OSError, ValueError, UnicodeError):
            continue
        found = []
        title_match = re.search(r'<title\b[^>]*>(.*?)</title\s*>', page, re.I | re.S)
        title = _plain(title_match.group(1)) if title_match else ''
        name_match = re.match(r'([A-Za-z][A-Za-z0-9_-]*(?:[ -]+[A-Za-z0-9_-]+){0,3})\s*:', title)
        board_name = name_match.group(1) if name_match and re.search(r'bench|eval', name_match.group(1), re.I) else '论文评测 · ' + paper_id
        for fragment in re.findall(r'<figure\b[^>]*\bid=["\'](S\d+(?:\.S\d+)*\.T\d+)["\']', page, re.I):
            try:
                _, _, caption, subject = _generic(page, fragment)
            except (ValueError, KeyError, IndexError):
                continue
            evidence = url + '#' + fragment
            found.append(dict(id=_id(evidence), kind='products' if subject == 'Product' else 'models', name=_named_overall(page, caption) or board_name,
                              publisher=CAD_TEAM if evidence == CAD_PAPER else '论文作者',
                              url=evidence, evidence=evidence, source_id=SOURCE, origin_id=origin,
                              category='前沿与其他', summary='比较论文中同一评测版本下的' + ('产品' if subject == 'Product' else '模型') + '成绩。'))
        if len(found) == 1:
            return found
    return []


def fetch(candidate, *, get=None):
    if not trusted(candidate):
        raise ValueError('候选来源不可信')
    read = get or globals()['get']
    if candidate['id'] == 'auto-aac-bench':
        try:
            page = read(AAC_RAW)
        except (OSError, UnicodeError):
            if candidate.get('official_url'):
                raise
            data = _aac_paper(read(AAC_PAPER))
            basis = '论文快照：按全量 AAC-F1 降序，同分并列'
            official_url = ''
        else:
            data = _aac_markdown(page)
            basis = '按全量 AAC-F1 降序，同分并列'
            official_url = AAC_RAW
        return dict(candidate, official_url=official_url, rank_basis=basis,
                    method='在 2254 段音频的条件 A 下，以五类应答行为的平均 AAC-F1 排名。',
                    meaning='F1 综合衡量应答动作的召回与准确程度。',
                    limits='仅比较该条件和测试样本；人工参照及人工标注子集未计入排名。'), data
    page = read(candidate['url'])
    data, metric, caption, subject = _generic(page, _PAPER.fullmatch(candidate['url']).group(2))
    if candidate['kind'] != ('products' if subject == 'Product' else 'models'):
        raise ValueError('评测对象类型不符')
    if _named_overall(page, caption):
        try:
            official = _matching_project(page, read, candidate['url'], data)
        except OSError:
            if candidate.get('official_url'):
                raise
            official = None
    else:
        official = _official(page, read, metric, caption, subject)
    if candidate.get('official_url') and (not official or official[1] != candidate['official_url']):
        raise ValueError('官方榜不可用或来源已变更')
    basis = '论文快照：按原表名次或分数排列，同分可能并列'
    if official is not None:
        data, official_url = official
        basis = '按官方榜名次或分数排列，同分可能并列'
    else:
        official_url = ''
    if metric == 'Overall ↑':
        basis = ('作者项目与论文一致' if official else '论文快照') + ' · 按总分降序，同分并列'
    if candidate['url'] == CAD_PAPER:
        if (len(data['rows']) != 12 or '130 professional CAD assignments' not in _plain(page)
                or candidate['name'] != 'CADFlow' or metric != 'Overall ↑' or subject != 'Model'):
            raise ValueError('CADFlow 主表样本、对象或指标改变')
        return dict(candidate, official_url=official_url, rank_basis=basis, category='专业领域',
                    summary='比较模型完成 130 项专业计算机辅助设计任务的表现。',
                    method='模型在 FreeCAD 或 KiCad 中完成设计，作者按全部任务的平均总分排名，满分 100 分。',
                    meaning='总分综合功能正确性、工程质量与视觉质量。',
                    limits='分项成绩、工具调用次数和单独领域的成绩不参与本页排序。'), data
    return dict(candidate, official_url=official_url, rank_basis=basis,
                method=f'按论文指定的 {metric} 指标排列，数据与评测设置见论文结果表。',
                meaning='用于比较论文中同一版本的' + ('产品' if subject == 'Product' else '模型') + '成绩。',
                limits='仅反映论文的任务、样本和配置，不能直接比较其他版本。'), data

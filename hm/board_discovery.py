"""从 Vals AI 和 Scale Labs 官方目录发现候选榜，详情必须重新验证后才能发布。"""
import hashlib
import json
import re
from datetime import datetime
from html import unescape
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from . import board_feed, directory, board_sources

BASE = 'https://www.vals.ai/benchmarks'
SOURCE = 'vals-benchmarks'
SCALE_SOURCE = 'scale-leaderboards'
SCALE_BASE = 'https://labs.scale.com/leaderboard'
SCALE_PSI = SCALE_BASE + '/psi-bench'
SOURCES = frozenset({SOURCE, SCALE_SOURCE})
_PRODUCT_PATHS = frozenset({'harness-benchmark'})
_SCALE_PATH = re.compile(r'https://labs\.scale\.com/leaderboard/([a-z0-9][a-z0-9-]{0,79})\Z')
_PATH = re.compile(r'https://www\.vals\.ai/benchmarks/([a-z0-9][a-z0-9_-]{0,79})\Z')


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('不接受榜单重定向')


def _get(url):
    if url not in (BASE, SCALE_BASE) and not _PATH.fullmatch(url) and not _SCALE_PATH.fullmatch(url):
        raise ValueError('不允许访问该地址')
    try:
        with build_opener(_NoRedirect).open(Request(url, headers={'User-Agent': 'Huangmao-Reader/1.0'}), timeout=15) as response:
            raw = response.read(10_000_001)
        if len(raw) > 10_000_000:
            raise ValueError('页面过大')
        return raw.decode('utf-8-sig')
    except HTTPError as exc:
        raise OSError('公开页面无法读取') from exc


def _id(url):
    return 'auto-' + hashlib.sha256(url.encode()).hexdigest()[:20]


def _category(text):
    s = text.lower()
    for words, category in [
        (('voice', 'audio', 'speech', 'tts'), '音频与语音'),
        (('image', 'visual', 'multimodal'), '图像与设计'),
        (('video',), '视频生成'),
        (('search', 'research bench'), '搜索与深度研究'),
        (('computer', 'cua', 'office', 'excel'), '办公与电脑操作'),
        (('code', 'coding', 'terminal', 'harness', 'software'), '编程开发'),
        (('math', 'reasoning'), '数学与推理'),
        (('legal', 'law', 'finance', 'health', 'medical', 'tax', 'science'), '专业领域'),
        (('agent', 'swarm'), '智能体与长任务'),
        (('index',), '综合能力'),
    ]:
        if any(w in s for w in words):
            return category
    return '前沿与其他'


def _text(s):
    return ' '.join(unescape(re.sub(r'<[^>]*>', ' ', s)).split())


def _candidate(url, name):
    return {'id': _id(url), 'kind': _kind(url), 'name': 'Vals AI · ' + name[:140],
            'publisher': 'Vals AI', 'url': url,
            'summary': 'Vals AI 公布的公开评测，任务设置与成绩以原榜为准。',
            'category': _category(name + ' ' + url), 'source_id': SOURCE}


def _kind(url):
    return 'products' if url.rsplit('/', 1)[-1] in _PRODUCT_PATHS else 'models'


def _scale_candidate(url=SCALE_PSI, name='PSI Bench'):
    return {'id': _id(url), 'kind': 'models', 'name': 'Scale AI · ' + name[:140],
            'publisher': 'Scale AI', 'url': url, 'source_id': SCALE_SOURCE,
            'summary': 'Scale AI 公布的公开评测，任务设置与成绩以原榜为准。',
            'category': _category(name + ' ' + url)}


def trusted(candidate):
    if isinstance(candidate, dict) and candidate.get('source_id') == board_sources.SOURCE:
        return board_sources.trusted(candidate)
    if not isinstance(candidate, dict):
        return False
    url = candidate.get('url')
    if isinstance(url, str) and _SCALE_PATH.fullmatch(url):
        return (candidate.get('id') == _id(url) and candidate.get('source_id') == SCALE_SOURCE
                and candidate.get('publisher') == 'Scale AI' and candidate.get('kind') == 'models')
    return (isinstance(url, str) and bool(_PATH.fullmatch(url))
            and candidate.get('id') == _id(url)
            and candidate.get('source_id') == SOURCE
            and candidate.get('publisher') == 'Vals AI'
            and candidate.get('kind') in ('models', 'products'))


def candidates(enabled, articles=(), *, get=None):
    if not SOURCES.intersection(enabled):
        return []
    get = get or _get
    known = {r['url'].rstrip('/') for r in json.loads(directory.REGISTRY.read_text('utf8'))}
    found = {}
    try:
        page = get(BASE) if SOURCE in enabled else ''
        # 卡片内的 h3 包含榜名和版本，导航和其他页面链接不作为目录卡片。
        for href, body in re.findall(r'<a\b[^>]*\bhref=["\']([^"\']+)["\'][^>]*>(.*?)</a\s*>', page, re.I | re.S):
            url = 'https://www.vals.ai' + href if href.startswith('/') else href
            match = _PATH.fullmatch(url)
            title = re.search(r'<h3\b[^>]*>(.*?)</h3\s*>', body, re.I | re.S)
            if match and title and url not in known:
                name = _text(title.group(1))
                if name:
                    found[url] = _candidate(url, name)
    except (OSError, ValueError, UnicodeError) as exc:
        print("榜单目录暂不可用", SOURCE, type(exc).__name__)
    # 文章链接不改变目录的在用状态：未出现在官方在用目录的链接
    # 留给上游情报保留为线索，避免把归档版本重新激活。
    if SCALE_SOURCE in enabled:
        try:
            scale_page = get(SCALE_BASE)
            for href, body in re.findall(r'<a\b[^>]*\bhref=["\']([^"\']+)["\'][^>]*>(.*?)</a\s*>', scale_page, re.I | re.S):
                url = 'https://labs.scale.com' + href if href.startswith('/') else href
                title = re.search(r'<h3\b[^>]*>(.*?)</h3\s*>', body, re.I | re.S)
                if _SCALE_PATH.fullmatch(url) and title and url not in known:
                    name = _text(title.group(1))
                    if name:
                        found[url] = _scale_candidate(url, name)
        except (OSError, ValueError, UnicodeError) as exc:
            print("榜单目录暂不可用", SCALE_SOURCE, type(exc).__name__)
    # 先核实新闻中直接引用的官方在用榜，始终只访问目录白名单中的 URL。
    mentioned = set()
    for item in articles:
        for key in ('原始链接', '引用链接'):
            link = item.get(key)
            if isinstance(link, str) and link.rstrip('/') in found:
                mentioned.add(link.rstrip('/'))
    return sorted(found.values(), key=lambda b:b["url"] not in mentioned)


def _scale_board(candidate, page):
    # 自动解析唯一数据组，指标必须由页面正文明确说明。
    visible = _text(re.sub(r'<script\b[^>]*>.*?</script\s*>', '', page, flags=re.I | re.S))
    low = visible.lower()
    if 'performance comparison' not in low:
        raise ValueError('缺少原榜排名标题')
    if candidate['url'] == SCALE_PSI and 'how the benchmark was built' in low and 'pass@1 averaged over 3 trials' in low:
        metric = 'pass@1'
        method = '在模拟个人事务中使用 psi-always-on 工具框架，按三次试验的 pass@1 排名，通过须满足全部强制标准。'
        limits = '模拟环境和评分规则不能代表真实用户体验，榜页也披露其他稳定性指标。'
        suffix = '%'
    elif 'pass@1 is the primary metric' in low and 'pass@1 averaged over three attempts per task' in low:
        metric = 'pass@1'
        method = '每个任务尝试三次，原榜以单次通过率 pass@1 排名，测试集与评分标准见原榜。'
        limits = '仅反映原榜任务与评分规则，不代表所有场景。'
        suffix = '%'
    elif (candidate['url'] == SCALE_BASE + '/distressbench'
          and 'final metric used to derive the ranking is the weighted rubric score' in low
          and 'evaluation methodology' in low):
        metric = '加权评分'
        method = '原榜按临床专家评分标准的加权满足比例排名，取各任务及三次运行的平均。'
        limits = '评分反映测试对话和评审标准，不代表实际临床效果。'
        suffix = '%'
    elif 'normalized score measures the fraction of the gap closed' in low and 'evaluation methodology' in low and 'theoretical best' in low:
        metric = '归一化分数（满分 100）'
        method = '原榜用归一化分数衡量结果从基线向理论最优值缩小的差距，任务和多次试验设置见原榜。'
        limits = '分数取决于选定基线和理论最优值，并非任务通过率。'
        suffix = '/100'
    else:
        raise ValueError('缺少明确的单一排名指标或评测方法')
    groups = []
    for encoded in re.findall(r'self\.__next_f\.push\((\[.*?\])\)</script>', page, re.S):
        try:
            payload = json.loads(encoded)[1]
            for m in re.finditer(r'"entries":', payload):
                group = json.JSONDecoder().raw_decode(payload[m.end():].lstrip())[0]
                if isinstance(group, list):
                    groups.append(group)
        except (ValueError, IndexError, TypeError):
            continue
    if len(groups) != 1:
        raise ValueError('排名数据组不唯一')
    rows = []
    for item in groups[0]:
        rank, score, name = item.get('rank'), item.get('score'), item.get('model')
        version = item.get('version') or ''
        if (type(rank) is not int or type(score) not in (int, float) or
                not 0 <= score <= 100 or not isinstance(name, str) or not name.strip() or
                not isinstance(version, str)):
            raise ValueError('榜单配置或成绩异常')
        if candidate['url'] == SCALE_PSI and '(psi-always-on)' not in name:
            raise ValueError('PSI 工具配置不一致')
        label = name.strip()
        if version and not label.casefold().endswith(' ' + version.casefold()):
            label += ' ' + version
        if item.get('deprecated') is True:
            label += '（原榜标记为旧版）'
        if item.get('contaminationMessage'):
            label += '（原榜有污染提示）'
        rows.append([rank, label, f'{score:g}{suffix}'])
    if len({r[1].casefold() for r in rows}) != len(rows):
        raise ValueError('榜单对象重复')
    data = board_feed.check({'rows': rows, 'updated': ''})
    title = re.search(r'<h1\b[^>]*>(.*?)</h1\s*>', page, re.I | re.S)
    if not title or not _text(title.group(1)):
        raise ValueError('原榜名称缺失')
    name = _text(title.group(1))
    result = dict(candidate, name='Scale AI · ' + name,
                  summary=f'比较模型在 {name} 任务中的表现，排名指标为{metric}。',
                  method=method, meaning='用于比较原榜所列模型及配置的成绩。', limits=limits)
    return result, data


def discover_source(source, *, get=None):
    return board_sources.discover_source(source, get=get)


def fetch_board(candidate, *, get=None):
    if isinstance(candidate, dict) and candidate.get('source_id') == board_sources.SOURCE:
        return board_sources.fetch(candidate, get=get)
    if not trusted(candidate):
        raise ValueError('候选来源不可信')
    try:
        page = (get or _get)(candidate['url'])
        if candidate['source_id'] == SCALE_SOURCE:
            return _scale_board(candidate, page)
        # 检查的是页面正文中的章节，而不是导航栏中的方法链接。
        headings = [(m.start(), m.end(), _text(m.group(2)).lower(), m.group(1).lower()) for m in
                    re.finditer(r'<(h[2-4])\b[^>]*>(.*?)</\1\s*>', page, re.I | re.S)]
        method = next((x for x in headings if x[2] in ('methodology', 'dataset and context', 'evaluation methodology')), None)
        if not method:
            raise ValueError('未找到公开评测方法')
        end = next((x[0] for x in headings if x[0] > method[1] and x[3] <= method[3]), len(page))
        if len(_text(page[method[1]:end])) < 80:
            raise ValueError('评测方法不完整')
        rows = None
        metric = ''
        product = False
        for table in re.findall(r'<table\b[^>]*>.*?</table\s*>', page, re.I | re.S):
            parsed = board_feed._table(table)
            if not parsed or len(parsed[0]) < 3 or parsed[0][:2] != ['Rank', 'Model']:
                continue
            head = parsed[0]
            idx = 3 if head[2] in ('Harness', 'Provider', 'Search Tool') else 2
            if len(head) <= idx or head[idx] not in ('Score', 'Accuracy', 'All-Pass', 'Term Pass Rate (%)'):
                continue
            metric = head[idx]
            rows = []
            product = head[2] in ('Harness', 'Search Tool', 'Provider')
            for r in parsed[1:]:
                if (len(r) <= idx or not all(r[1:idx]) or not re.fullmatch(r'\d+', r[0])
                        or not re.fullmatch(r'\d+(?:\.\d+)?%?', r[idx])):
                    raise ValueError('原榜名次或成绩不完整')
                rows.append([int(r[0]), ' · '.join(r[1:idx]), r[idx]])
            break
        if product and rows:
            models = {r[1].split(' · ', 1)[0] for r in rows}
            if len(models) != 1:
                raise ValueError('工具榜混合了不同底层模型')
            model = models.pop()
            rows = [[rank, name.split(' · ', 1)[1] + ' · ' + model, score] for rank, name, score in rows]
        if rows is None or len({r[1].casefold() for r in rows}) != len(rows):
            raise ValueError('缺少可比较的模型排名')
        updated = ''
        if match := re.search(r'Updated\s+(\d{1,2}/\d{1,2}/\d{4})', _text(page)):
            updated = datetime.strptime(match.group(1), '%m/%d/%Y').date().isoformat()
        data = board_feed.check({'rows': rows, 'updated': updated})
        result = dict(candidate, kind='products' if product else 'models')
        title = re.search(r'<h1\b[^>]*>(.*?)</h1\s*>', page, re.I | re.S)
        if not title:
            raise ValueError('原榜缺少名称')
        title_text = _text(title.group(1))
        if not title_text or len(title_text) > 140 or not title_text.isprintable():
            raise ValueError('原榜名称异常')
        intro = page[title.end():page.find('<table', title.end())]
        intro = re.sub(r'<script\b[^>]*>.*?</script\s*>', '', intro, flags=re.I | re.S)
        if version := re.search(r'\bVersion\s+(\d+(?:\.\d+)+)\b', _text(intro)[:500], re.I):
            if not re.search(r'\bv' + re.escape(version.group(1)) + r'\b', title_text, re.I):
                title_text += ' v' + version.group(1)
        result['name'] = 'Vals AI · ' + title_text + (f' · {model}' if product else '')
        subject = f'同一底层模型 {model} 下的工具配置' if product else '原榜所列模型及配置'
        task = {'fabv2-1': '金融分析师任务', 'science_index': '科学研究任务', 'harness-benchmark': '编程智能体任务'}.get(candidate['url'].rsplit('/', 1)[-1], title_text + ' 的任务')
        method_text = f'原榜按 {metric} 列出名次，评测任务与方法见原页面。'
        if product:
            method_text = f'在同一底层模型 {model} 下比较工具配置，仅展示原榜第一组，任务、成绩和方法见原榜。'
            if 'equal-weight mean of the five benchmark scores' in page:
                method_text = f'在 {model} 下按相同任务与评分设置比较工具，成绩是五项编程评测分数的等权平均。仅展示原榜第一组模型。'
        result.update(summary=f'比较{subject}在{task}中的表现，成绩指标为 {metric}。',
                      method=method_text,
                      meaning=f'用于比较{subject}的成绩。',
                      limits='仅反映该榜的任务和配置，不代表所有场景，版本之间不能直接比较。')
        return result, data
    except (KeyError, IndexError, TypeError, AttributeError, AssertionError, UnicodeError) as exc:
        raise ValueError('榜单页面结构异常') from exc

"""只抓登记过的公开原榜。名次来自原榜，未给名次时才按公开分值排序。"""
import json
import math
import re
from collections import defaultdict
from datetime import date, datetime
from html import unescape
from urllib.request import Request, urlopen

from . import directory

SEED = directory.REGISTRY.with_name("standings.json")
DERIVED = {"metr-horizon", "osworld", "aa-index", "aider", "deepresearch", "swe-verified"}


def catalog():
    return directory.validate(json.loads(directory.REGISTRY.read_text("utf8")))


def fetch(url):
    with urlopen(Request(url, headers={"User-Agent": "Huangmao-Reader/1.0 (+https://read.aistartups.cn/)"}), timeout=15) as reply:
        data = reply.read(10_000_001)
        if len(data) > 10_000_000 or not reply.url.startswith("https://"):
            raise ValueError("榜单响应异常")
        return data.decode("utf-8-sig")


def check(data):
    rows = data["rows"]
    if not 2 <= len(rows) <= 1500:
        raise ValueError("排名条数异常")
    if data["updated"]:
        date.fromisoformat(data["updated"])
    prev = 1
    for i, (rank, name, score) in enumerate(rows, 1):
        if type(rank) is not int or not prev <= rank <= i:
            raise ValueError("名次缺失或乱序")
        prev = rank
        if not all(isinstance(x, str) and x.strip() and x.isprintable() and len(x) < 280 for x in (name, score)):
            raise ValueError("名称或分值异常")
        if not re.search(r"\d", score) or len(score) > 54:
            raise ValueError("成绩缺失")
    return data


def _arena(key, get):
    config = "text_to_image" if key == "arena-image" else key[6:].replace("-", "_")
    url = ("https://datasets-server.huggingface.co/filter?dataset=lmarena-ai%2Fleaderboard-dataset"
           f"&config={config}&split=latest&where=%22category%22%3D%27overall%27")
    rows, total, published = [], None, set()
    for start in range(0, 1500, 100):
        page = json.loads(get(url + f"&offset={start}&length=100"))
        if page.get("partial") or not page["rows"] or total not in (None, page["num_rows_total"]):
            raise ValueError("榜单分页不完整")
        total = page["num_rows_total"]
        for item in page["rows"]:
            r = item["row"]
            if item.get("truncated_cells") or r["category"] != "overall" or not math.isfinite(r["rating"]):
                raise ValueError("榜单分组异常")
            published.add(r["leaderboard_publish_date"])
            rows.append([int(r["rank"]), r["model_name"], f'{r["rating"]:.2f}'])
        if len(rows) >= total:
            break
    if len(rows) != total or len(published) != 1 or len(set(tuple(r) for r in rows)) != total:
        raise ValueError("榜单版本或条数不符")
    return sorted(rows, key=lambda x: x[0]), published.pop()


def _table(html):
    table = html.split("<table", 1)[1].split("</table>", 1)
    if len(table) != 2:
        raise ValueError("表格不完整")
    def text(value):
        return " ".join(unescape(re.sub("<[^>]+>", "", value)).split())
    return [[text(v) for v in re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, re.S)]
            for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", table[0], re.S)]


def _sort(pairs):
    rows, last = [], None
    for name, score in sorted(pairs, key=lambda x: -float(x[1].rstrip("%"))):
        number = float(score.rstrip("%"))
        if not math.isfinite(number):
            raise ValueError("无有效成绩")
        rank = rows[-1][0] if last == number else len(rows) + 1
        rows.append([rank, name, score])
        last = number
    return rows


def _arc(page):
    data = json.loads(page.split('id="leaderboard-chart-data" type="application/json">')[1].split('</script>')[0])
    ranked = {r["groupKey"]: r for r in data["summaries"] if r["benchmark"] == "v3_Semi_Private" and r.get("rank")}
    rows = []
    for block in page.split('data-model-key="')[1:]:
        r = ranked.pop(unescape(block.split('"')[0]), None)
        if r:
            cell = block.split('data-effort-column="v3_Semi_Private"', 1)[1].split("</td>")[0]
            score = re.search(r'aria-label="([\d.]+%)', cell).group(1)
            rows.append([r["rank"], (r["name"] + " " + (r.get("effort") or "")).strip(), score])
    if ranked:
        raise ValueError("缺失参赛者")
    return sorted(rows)


def _live(data):
    marks = sorted(data["date_marks"])
    start, end = marks[15 if len(marks) > 12 else 4], marks[-1]
    results = defaultdict(list)
    for item in data["performances"]:
        if start <= item["date"] <= end:
            results[item["model"]].append(item["pass@1"])
    pairs = []
    for model in data["models"]:
        if model["release_date"] and model["release_date"] < start:
            name = model["model_repr"]
            scores = results[name]
            pairs.append((name, sum(scores)/len(scores)))
    return [[i, name, f"{score:.1f}%"] for i, (name, score) in
            enumerate(sorted(pairs, key=lambda p: -round(p[1], 1)), 1)]


def parse(board, get=fetch):
    key, url = board["id"], board["url"]
    updated = ""
    if key.startswith("arena-"):
        rows, updated = _arena(key, get)
    elif key == "personal-agent":
        data = json.loads(get("https://personalagenteval.com/assets/pae-current/shared/vj3/data/leaderboard.json"))
        updated = data["generated"]
        rows = [[r["rank"], r["name"], f'{r["resolved"]:.2%}'] for r in data["views"]["overall"]["assistants"]]
    elif key == "osworld":
        data = json.loads(get(url + "static/data/leaderboard/official-results.json"))
        updated = data["updatedAt"]
        rows = _sort((" · ".join(filter(None, [r["model"], r.get("reasoning"), r.get("toolSetting"),
                     r.get("releaseVersion") or data["defaultResultReleaseVersion"]])), str(r["binaryAccuracy"])+"%")
                     for r in data["results"] if r["stepBudget"] == 500 and r.get("modelType","e2e") == "e2e"
                     and (r.get("datasetScope","full") == "full" or "full" in r.get("availableScopes", [])))
    elif key == "livecodebench":
        rows = _live(json.loads(get("https://livecodebench.github.io/performances_generation.json")))
    elif key == "matharena":
        head, *items = _table(json.loads(get(url+"competition_tables/aime--aime_2026"))["table"])
        assert_headers(head, "Rank", "Model Name", "Provider", "Accuracy")
        rows = [[int(r[0]), r[1], r[3].split(" Includes estimated")[0]+"（含估算）" if " Includes estimated" in r[3] else r[3]] for r in items]
    else:
        page = get(url)
        if key == "arc-agi":
            rows = _arc(page)
        elif key == "swe-verified":
            data = json.loads(page.split('id="leaderboard-data">')[1].split("</script>")[0])
            items = next(b["results"] for b in data if b["name"] == "Verified")
            rows = _sort((r["name"] + " · " + r["date"], str(r["resolved"]) + "%") for r in items)
        elif key == "metr-horizon":
            if match := re.search(r'LAST UPDATED</h5>\s*<span class="post-date">([^<]+)</span>', page, re.I):
                updated = datetime.strptime(match.group(1).strip(), "%B %d, %Y").date().isoformat()
            data = json.JSONDecoder().raw_decode(page.split("const benchmarkDataV1_1 = ")[1])[0]
            rows = _sort((name.replace("_", " "), str(r["metrics"]["p50_horizon_length"]["estimate"]))
                         for name, r in data["results"].items())
        elif key == "aa-index":
            table = _table(page)
            assert_headers(table[1], "Model", "Artificial Analysis Intelligence Index")
            rows = _sort((r[0], r[1]) for r in table[2:] if r[1] not in ("--", "—", ""))
        elif key == "aider":
            head, *items = _table(page)
            assert_headers(head, "", "Model", "Percent correct")
            rows = _sort((r[1], r[2]) for r in items if len(r) > 1)
        elif key == "deepresearch":
            head, metrics, *items = _table(page)
            assert_headers(head, "Model", "RACE")
            assert_headers(metrics, "Overall")
            rows = _sort((r[0], r[1]) for r in items if len(r) > 1)
        elif key == "music-listeners":
            head, *items = _table(page)
            assert_headers(head, "Rank", "System", "Score")
            rows = [[int(r[0]), r[1], r[2]] for r in items]
        elif url.startswith("https://www.vals.ai/benchmarks/"):
            head, *items = _table(page)
            assert_headers(head, "Rank", "Model")
            idx = 3 if head[2] in ("Harness", "Provider", "Search Tool") else 2
            if head[idx] not in ("Score", "Accuracy", "All-Pass", "Term Pass Rate (%)"):
                raise ValueError("指标变化")
            rows = [[int(r[0]), " · ".join(r[1:idx]), r[idx]] for r in items]
            if match := re.search(r"Updated (\d+/\d+/\d{4})", page):
                updated = datetime.strptime(match.group(1), "%m/%d/%Y").date().isoformat()
        else:
            raise ValueError("缺少原榜解析规则")
    return check({"rows": rows, "updated": updated})


def assert_headers(head, *expected):
    if len(head) < len(expected) or not all(v.startswith(k) for v, k in zip(head, expected)):
        raise ValueError("原榜表头已变更")

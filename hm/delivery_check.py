"""只读交付检查；输出不包含远端内容。"""
import argparse
import json
from datetime import datetime, timedelta, timezone
from urllib.request import build_opener, HTTPRedirectHandler
from urllib.parse import urlsplit

from . import desk, handoff, layout
from .digest import ready
from .feishu import Feishu
from .public_reader import validate
from .public_feed import _text, valid_ids
from .reading import _time
from .store import Store

# 检查登记与预览索引真正使用的字段，避免把可选字段视为故障。
KEY_FIELDS = {
    "情报库": "编号 标题 中文标题 备注 状态 晚上聊 我的想法 筛选反馈 采集方式 信源编号 评测".split(),
    "选题库": "编号 题目 状态 情报编号 栏目 平台 载体平台 排期 行文大纲 单一主线 素材编号 评测 已核实 创建时间 下一步 当前稿件 云稿链接 记录类型".split(),
    "选题素材": "编号 情报编号 选题编号 栏目归属 素材类型 takeaways 记录类型".split(),
    "作品库": "编号 选题编号 平台 标题 栏目 制作模式 状态 栏目版本 栏目指纹 载体平台 记录类型 正文 文案 出处 插图 插图位置 是否发布 创建时间".split(),
    "信源库": ["编号", "名称"],
    "知识库": ["编号", "标题", "启用"],
    "发布记录": "编号 记录类型 作品编号 账号 平台 稿件标题 链接 实际时间 24小时阅读 7天阅读".split(),
    "跑分档案": ["编号"],
    "工作台": ["编号"],
}


def feishu():
    api = Feishu()
    tables = api.tables()
    print("已连接飞书并读取表目录。")
    for logical, keys in KEY_FIELDS.items():
        physical = layout.ACTIVE[logical]
        if physical not in tables:
            print("缺少业务表", logical)
            raise ValueError
        fields = api._fields(api._table_path(physical))
        if logical == "作品库":
            from scripts.setup_v2_fields import NEW_FIELDS
            for item in NEW_FIELDS:
                if fields.get(item["field_name"], {}).get("type") != item["type"]:
                    print("请核对成稿库字段及类型", item["field_name"])
                    raise ValueError
            print("创作交接和两平台图文字段已核验。自动短编号", "可用" if
                  fields.get("短编号", {}).get("type") == 1005 else "未配置，使用作品编号")
        for key in keys:
            if key not in fields or fields[key].get("type") != layout.FIELDS[logical][key]:
                print("请核对字段及类型", logical, key)
                raise ValueError
    print("单篇登记、成稿与回填所需关键字段通过。")
    db = Store(remote=layout.Remote(api))
    snapshot = desk.today(db, with_columns=True)
    if snapshot.get("数据来源") != "飞书" or not snapshot.get("启用栏目"):
        raise ValueError
    handoff.handoff(snapshot, [])
    print("飞书只读开工与接续通过。")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _get(path):
    url = "https://read.aistartups.cn" + path
    with build_opener(_NoRedirect()).open(url, timeout=20) as response:
        target = urlsplit(response.geturl())
        if target.scheme != "https" or target.netloc != "read.aistartups.cn" or target.path != path:
            raise ValueError
        return response.read(10_000_001)


def _check_links(source):
    """网页用已核实的榜单摘要代替快照里的内部索引。校验后交由原有新闻校验器复核。"""
    if not isinstance(source, dict) or "board_ids" in source:
        raise ValueError("公开接口不可返回内部索引")
    if "boards" not in source:
        return
    boards = source.pop("boards")
    if not isinstance(boards, list) or not 1 <= len(boards) <= 40:
        raise ValueError("榜单链接数量错误")
    ids = []
    for item in boards:
        if (not isinstance(item, dict) or set(item) != {"id", "kind", "name", "count"}
                or item["kind"] not in ("models", "products")
                or not item["name"] or _text(item["name"], 220) != item["name"]
                or type(item["count"]) is not int or not 2 <= item["count"] <= 1500):
            raise ValueError("榜单链接字段错误")
        ids.append(item["id"])
    if not valid_ids(ids) or len(ids) != len(set(ids)):
        raise ValueError("榜单链接编号错误")
    source["board_ids"] = ids


def public():
    for path in ("/", "/models", "/products"):
        page = _get(path)
        if not page or len(page) > 10_000_000 or b"<html" not in page.lower():
            raise ValueError
    print("已访问读报、模型榜和产品榜。")
    raw = _get("/api/data")
    if len(raw) > 10_000_000:
        raise ValueError
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {"generated", "events", "categories", "total", "next"}:
        raise ValueError
    if (not isinstance(data["events"], list) or not data["events"] or
            not isinstance(data["categories"], list) or any(not isinstance(x, str) for x in data["categories"]) or
            type(data["total"]) is not int or not isinstance(data["next"], str)):
        raise ValueError
    for event in data["events"]:
        for source in event["sources"]:
            _check_links(source)
    validate({"events": data["events"], "generated": data["generated"]})
    for event in data["events"]:
        for source in event["sources"]:
            if not ready(source["title"], source["summary"]):
                raise ValueError
    generated = _time(data["generated"])
    if generated is None:
        raise ValueError
    return datetime.now(timezone.utc) - generated > timedelta(days=2)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("feishu", "public"))
    args = parser.parse_args(argv)
    try:
        stale = public() if args.target == "public" else feishu()
    except Exception:
        if args.target == "feishu":
            print("失败：请检查飞书连接、授权、工作室数据表及关键字段，再重试。")
        else:
            print("失败：请检查公开页面、公开数据格式和中文标题摘要，再重试。")
        return 1
    print("通过：只读检查完成。")
    if stale:
        print("警告：公开快照较旧，请检查刷新任务。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""从仓库登记栏目版本，从知识库读取启停状态。"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from .store import uid

ROOT = Path(__file__).resolve().parents[1]
TABLE = "知识库"
CATEGORY = "栏目"
BRANDS = {"黄毛 Benchmark": "xhs", "AI Startups": "wx"}
PILOT = "13-benchmark-explained"
PLATFORMS = {"小红书": "xhs", "公众号": "wx"}


@dataclass(frozen=True)
class Column:
    slug: str
    name: str
    platforms: tuple[str, ...]
    brand: str
    version: str
    default: bool
    path: Path

    @property
    def key(self):
        return uid("COL", self.slug, self.version)


def _header(stream, path):
    if stream.readline().strip() != "---":
        raise ValueError(f"栏目缺少元数据 {path}")
    fields = {}
    for line in stream:
        if line.strip() == "---":
            return fields
        key, sep, value = line.partition(":")
        key = key.strip()
        if not sep or key in fields:
            raise ValueError(f"栏目元数据格式错误 {path}")
        fields[key] = value.strip()
    raise ValueError(f"栏目元数据未结束 {path}")


def _mode(body, path):
    modes = re.findall(r"^[ \t]*协作方式[ \t]*[=＝][ \t]*(.*?)[ \t]*$", body, flags=re.MULTILINE)
    if len(modes) > 1 or (modes and modes[0] not in _MODES):
        raise ValueError(f"协作方式无效或重复 {path}")
    return modes[0] if modes else ""


def _catalog():
    folder = ROOT / "columns"
    paths = sorted(set(folder.glob("*.md")) | set(folder.rglob("SKILL.md")))
    entries = {}
    names = {}
    for path in paths:
        if path == folder / "README.md":
            continue
        with path.open(encoding="utf-8") as stream:
            fields = _header(stream, path)
            stream_body = stream.read()
        platforms = tuple(part.strip() for part in fields.get("platform", "").split(","))
        brand = fields.get("brand", "黄毛 Benchmark" if platforms[0] == "小红书" else "AI Startups")
        if (
            set(fields) - {"brand"} != {"id", "name", "platform", "version", "enabled"}
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", fields["id"])
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", fields["version"])
            or not fields["name"]
            or brand not in BRANDS or len(set(platforms)) != len(platforms)
            or any(p not in PLATFORMS for p in platforms)
            or fields["enabled"] not in {"true", "false"}
        ):
            raise ValueError(f"栏目元数据无效 {path}")
        _mode(stream_body, path)
        entry = Column(
            fields["id"],
            fields["name"],
            platforms, brand,
            fields["version"],
            fields["enabled"] == "true",
            path,
        )
        identity = entry.name
        if entry.key in entries or names.get(identity, entry.slug) != entry.slug:
            raise ValueError(f"栏目重名或版本重复 {path}")
        names[identity] = entry.slug
        entries[entry.key] = entry
    return list(entries.values())


def seed_pilot(db):
    """上线仅新增缺失的评测拆解，不覆盖同名、自定义或停用记录。"""
    entry = next(c for c in _catalog() if c.slug == PILOT and c.version == "1")
    if db.get(TABLE, entry.key) or any(
        r.get("分类") == CATEGORY and (
            r.get("关联编号") == PILOT or r.get("标题") == entry.name
        ) for r in db.rows(TABLE)
    ):
        return
    db.put(TABLE, entry.key, 标题=entry.name, 分类=CATEGORY, 版本=entry.version,
           链接=entry.path.relative_to(ROOT).as_posix(), 关联编号=PILOT, 启用=True)


def seed(db):
    """登记新版本，保留飞书中每个已有版本的启停状态。"""
    entries = _catalog()
    rows = [row for row in db.rows(TABLE) if row.get("分类") == CATEGORY]
    slugs = {row.get("关联编号") for row in rows}
    names = {row.get("标题") for row in rows}
    for entry in sorted(entries, key=lambda item: not item.default):
        fields = {
            "标题": entry.name,
            "分类": CATEGORY,
            "版本": entry.version,
            "链接": entry.path.relative_to(ROOT).as_posix(),
            "关联编号": entry.slug,
        }
        if db.get(TABLE, entry.key) is None:
            fields["启用"] = (
                entry.default and entry.slug not in slugs and entry.name not in names
            )
        db.put(TABLE, entry.key, **fields)
        slugs.add(entry.slug)
        names.add(entry.name)


def _enabled(db, platform):
    if platform not in PLATFORMS:
        raise ValueError(f"未知平台 {platform}")
    enabled = {}
    for entry in _catalog():
        if platform not in entry.platforms:
            continue
        row = db.get(TABLE, entry.key)
        if row is None or row.get("启用") is not True:
            continue
        if entry.name in enabled:
            raise ValueError(
                f"栏目「{entry.name}」启用了多个版本，请在知识库只保留一个"
            )
        enabled[entry.name] = entry
    return enabled


def active(db, platform):
    return list(_enabled(db, platform))


def active_versions(db):
    """只提供桌面开工时的版本号，不传规范或库记录。"""
    return [{"品牌": col.brand, "栏目": name, "平台": platform, "版本": col.version}
            for platform in PLATFORMS for name, col in _enabled(db, platform).items()]


def by_brand(db):
    result = {}
    for platform in PLATFORMS:
        for name, col in _enabled(db, platform).items():
            result.setdefault(col.brand, {}).setdefault(name, []).append(platform)
    return result


def load(db, name, platform, account, *, brand=None):
    if account not in {"xhs", "wx", "mirror"}:
        raise ValueError(f"未知账号 {account}")
    platform_key = PLATFORMS.get(platform)
    if platform_key is None:
        raise ValueError(f"未知平台 {platform}")
    expected_platform = "xhs" if account == "mirror" else account
    if platform_key != expected_platform:
        raise ValueError(f"账号 {account} 与平台 {platform} 不匹配")
    entry = _enabled(db, platform).get(name)
    if entry is None:
        raise ValueError(f"栏目「{name}」在 {platform} 未登记或未启用")
    if brand is not None and entry.brand != brand:
        raise ValueError("品牌与栏目不匹配，请先查看已启用栏目")
    # 品牌决定编辑规范，平台决定形式，不改写调用者的发布账号。
    guide = BRANDS[entry.brand] if account != "mirror" else account
    with entry.path.open(encoding="utf-8") as stream:
        _header(stream, entry.path)
        body = stream.read().strip()
    if not body:
        raise ValueError(f"栏目「{name}」缺少规范正文")
    common = ROOT / "platforms" / "common.md"
    platform_path = ROOT / "platforms" / f"{platform_key}.md"
    account_path = ROOT / "accounts" / f"{guide}.md"
    sections = [
        path.read_text(encoding="utf-8").strip()
        for path in (common, platform_path, account_path)
    ]
    guidance = "\n\n".join([*sections, body])
    return {
        "栏目": entry.name,
        "品牌": entry.brand,
        "栏目编号": entry.slug,
        "版本": entry.version,
        "平台": platform,
        "账号": account,
        "规范": guidance,
        "规范哈希": hashlib.sha256(guidance.encode("utf-8")).hexdigest(),
        "规范路径": entry.path.relative_to(ROOT).as_posix(),
    }


_SNAPSHOT_FIELDS = {"栏目", "品牌", "栏目编号", "版本", "平台", "账号", "规范", "规范哈希", "协作方式", "规范路径"}
_MODES = {"解释型", "数据型", "判断型"}


def _desktop_entry(entry, platform, account):
    platform_key = PLATFORMS.get(platform)
    if account not in {"xhs", "wx", "mirror"} or platform_key is None:
        raise ValueError("未知账号或平台")
    if platform_key != ("xhs" if account == "mirror" else account):
        raise ValueError(f"账号 {account} 与平台 {platform} 不匹配")
    if platform not in entry.platforms:
        raise ValueError("栏目与平台不匹配")
    with entry.path.open(encoding="utf-8") as stream:
        _header(stream, entry.path)
        body = stream.read().strip()
    if not body:
        raise ValueError(f"栏目「{entry.name}」缺少规范正文")
    mode = _mode(body, entry.path)
    guide = BRANDS[entry.brand] if account != "mirror" else account
    paths = [ROOT / "desktop_rules" / "common.md", ROOT / "desktop_rules" / f"{platform_key}.md",
             ROOT / "desktop_rules" / f"brand-{guide}.md"]
    guidance = "\n\n".join([*(p.read_text(encoding="utf-8").strip() for p in paths), body])
    return {"栏目": entry.name, "品牌": entry.brand, "栏目编号": entry.slug, "版本": entry.version,
            "平台": platform, "账号": account, "规范": guidance,
            "规范哈希": hashlib.sha256(guidance.encode("utf-8")).hexdigest(),
            "协作方式": mode, "格式版本": 1,
            "规范路径": entry.path.relative_to(ROOT).as_posix()}


def load_desktop(db, name, platform, account, *, brand=None):
    """查询启用版并从可信本地规则生成桌面创作快照。"""
    entry = _enabled(db, platform).get(name)
    if entry is None:
        raise ValueError(f"栏目「{name}」在 {platform} 未登记或未启用")
    if brand is not None and entry.brand != brand:
        raise ValueError("品牌与栏目不匹配，请先查看已启用栏目")
    return _desktop_entry(entry, platform, account)


def validate_snapshot(snapshot, brand, name, platform):
    """离线检查保存的完整快照，不查询活动版本或读取本地规则。"""
    if not isinstance(snapshot, dict) or set(snapshot) not in (_SNAPSHOT_FIELDS, _SNAPSHOT_FIELDS | {"格式版本"}):
        raise ValueError("规则快照字段无效")
    if "格式版本" in snapshot and (type(snapshot["格式版本"]) is not int or snapshot["格式版本"] != 1):
        raise ValueError("规则快照格式版本无效")
    if any(not isinstance(snapshot[k], str) for k in _SNAPSHOT_FIELDS):
        raise ValueError("规则快照字段类型无效")
    if snapshot["品牌"] != brand or snapshot["栏目"] != name or snapshot["平台"] != platform:
        raise ValueError("规则快照与作品品牌、栏目或平台不匹配")
    if (brand not in BRANDS or platform not in PLATFORMS or not name.strip()
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", snapshot["栏目编号"])
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", snapshot["版本"])
            or snapshot["账号"] not in {"xhs", "wx", "mirror"}
            or PLATFORMS[platform] != ("xhs" if snapshot["账号"] == "mirror" else snapshot["账号"])
            or snapshot["协作方式"] not in _MODES | {""} or not snapshot["规范"].strip()
            or not snapshot["规范路径"].startswith("columns/")
            or ".." in Path(snapshot["规范路径"]).parts):
        raise ValueError("规则快照内容无效")
    if snapshot["协作方式"] != _mode(snapshot["规范"], snapshot["规范路径"]):
        raise ValueError("规则快照协作方式不匹配")
    digest = hashlib.sha256(snapshot["规范"].encode("utf-8")).hexdigest()
    if snapshot["规范哈希"] != digest:
        raise ValueError("规则快照哈希不匹配")
    return dict(snapshot)


def resolve_snapshot(snapshot, brand, name, platform):
    """按编号和版本重新解析可信本地文件，拒绝任意不一致。"""
    checked = validate_snapshot(snapshot, brand, name, platform)
    entries = [e for e in _catalog() if e.slug == checked["栏目编号"] and e.version == checked["版本"]]
    if len(entries) != 1 or entries[0].name != name or entries[0].brand != brand:
        raise ValueError("规则快照对应的本地栏目版本不存在或不匹配")
    local = _desktop_entry(entries[0], platform, checked["账号"])
    if any(checked[k] != local[k] for k in _SNAPSHOT_FIELDS):
        raise ValueError("规则快照与本地栏目规范不匹配")
    if "格式版本" in checked:
        local["格式版本"] = checked["格式版本"]
    return local

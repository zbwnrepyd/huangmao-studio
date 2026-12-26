"""栏目启停由本地目录决定，飞书旧开关仅供迁移核对。"""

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
    paths = sorted(folder.glob("active/*/column.md")) + sorted(folder.glob("archive/*.md")) + sorted(folder.glob("archive/*/column.md"))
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
            set(fields) - {"brand", "enabled"} != {"id", "name", "platform", "version"}
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", fields["id"])
            or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", fields["version"])
            or not fields["name"]
            or brand not in BRANDS or len(set(platforms)) != len(platforms)
            or any(p not in PLATFORMS for p in platforms)
            or fields.get("enabled", "false") not in {"true", "false"}
        ):
            raise ValueError(f"栏目元数据无效 {path}")
        _mode(stream_body, path)
        entry = Column(
            fields["id"],
            fields["name"],
            platforms, brand,
            fields["version"],
            path.parent.parent.name == "active",
            path,
        )
        identity = entry.name
        if entry.key in entries:
            raise ValueError(f"栏目版本重复 {path}")
        if names.get(identity, entry.slug) != entry.slug:
            raise ValueError(f"栏目重名 {path}")
        names[identity] = entry.slug
        entries[entry.key] = entry
    return list(entries.values())


def seed_pilot(db):
    """兼容旧入口；栏目由文件夹管理，不再写入知识库。"""


def seed(db):
    """兼容旧入口；不改变旧飞书记录。"""


def migration_diff(db):
    """只读列出旧开关与本地启用状态，供核对或恢复旧配置。"""
    entries = {e.key: e for e in _catalog()}
    rows = [r for r in db.rows(TABLE) if r.get("分类") == CATEGORY]
    result = []
    seen = set()
    for row in rows:
        key = row.get("编号")
        entry = entries.get(key)
        seen.add(key)
        result.append({"编号": key, "栏目": row.get("标题"), "版本": row.get("版本"),
                       "旧开关": row.get("启用") is True,
                       "本地启用": bool(entry and entry.default),
                       "本地路径": entry.path.relative_to(ROOT).as_posix() if entry else None})
    for entry in entries.values():
        if entry.default and entry.key not in seen:
            result.append({"编号": entry.key, "栏目": entry.name, "版本": entry.version,
                           "旧开关": None, "本地启用": True,
                           "本地路径": entry.path.relative_to(ROOT).as_posix()})
    return result


def _enabled(db, platform):
    if platform not in PLATFORMS:
        raise ValueError(f"未知平台 {platform}")
    enabled = {}
    for entry in _catalog():
        if platform not in entry.platforms or not entry.default:
            continue
        if entry.name in enabled:
            raise ValueError(f"栏目「{entry.name}」有多个活动版本")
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
    expected_platform = "wx" if account == "mirror" else account
    if platform_key != expected_platform:
        raise ValueError(f"账号 {account} 与平台 {platform} 不匹配")
    entry = _enabled(db, platform).get(name)
    if entry is None:
        raise ValueError(f"栏目「{name}」在 {platform} 未登记或未启用")
    if brand is not None and entry.brand != brand:
        raise ValueError("品牌与栏目不匹配，请先查看已启用栏目")
    if account != ("xhs" if platform == "小红书" else ("wx" if entry.brand == "AI Startups" else "mirror")):
        raise ValueError("账号与栏目品牌不匹配")
    result = _desktop_entry(entry, platform, account)
    return {k: v for k, v in result.items() if k not in {"协作方式", "格式版本"}}


def legacy_rules(name, platform, account, brand, version):
    """重建旧版非快照规则，供持有版本和指纹的历史稿核对。"""
    platform_key = PLATFORMS.get(platform)
    if platform_key is None or account not in {"xhs", "wx", "mirror"} or platform_key != ("xhs" if account == "mirror" else account):
        raise ValueError("账号与平台不匹配")
    matches = [e for e in _catalog() if e.name == name and e.brand == brand and e.version == version and platform in e.platforms]
    if len(matches) != 1:
        raise ValueError("历史栏目版本不存在或不唯一")
    entry = matches[0]
    with entry.path.open(encoding="utf-8") as stream:
        _header(stream, entry.path)
        body = stream.read().strip()
    guide = BRANDS[brand] if account != "mirror" else account
    paths = (ROOT / "profiles" / "legacy" / "platforms" / "common.md", ROOT / "profiles" / "legacy" / "platforms" / f"{platform_key}.md", ROOT / "profiles" / "legacy" / "accounts" / f"{guide}.md")
    return {"版本": version, "规范": "\n\n".join([*(p.read_text(encoding="utf-8").strip() for p in paths), body])}


_SNAPSHOT_FIELDS = {"栏目", "品牌", "栏目编号", "版本", "平台", "账号", "规范", "规范哈希", "协作方式", "规范路径"}
_MODES = {"解释型", "数据型", "判断型"}


def _desktop_entry(entry, platform, account, *, legacy=False):
    platform_key = PLATFORMS.get(platform)
    if account not in {"xhs", "wx", "mirror"} or platform_key is None:
        raise ValueError("未知账号或平台")
    if platform_key != account and not (account == "mirror" and platform_key in {"xhs", "wx"}):
        raise ValueError(f"账号 {account} 与平台 {platform} 不匹配")
    if platform not in entry.platforms:
        raise ValueError("栏目与平台不匹配")
    with entry.path.open(encoding="utf-8") as stream:
        _header(stream, entry.path)
        body = stream.read().strip()
    if not body:
        raise ValueError(f"栏目「{entry.name}」缺少规范正文")
    mode = _mode(body, entry.path)
    guide = BRANDS[entry.brand] if account != "mirror" else ("mirror-current" if platform_key == "wx" else "mirror")
    paths = [ROOT / "profiles" / "platforms" / "common.md", ROOT / "profiles" / "platforms" / f"{platform_key}.md",
             ROOT / "profiles" / "brands" / f"{guide}.md"]
    if legacy:
        paths = [ROOT / "profiles" / "legacy" / "desktop_rules" / "common.md", ROOT / "profiles" / "legacy" / "desktop_rules" / f"{platform_key}.md",
                 ROOT / "profiles" / "legacy" / "desktop_rules" / f"brand-{guide}.md"]
    guidance = "\n\n".join([*(p.read_text(encoding="utf-8").strip() for p in paths), body])
    return {"栏目": entry.name, "品牌": entry.brand, "栏目编号": entry.slug, "版本": entry.version,
            "平台": platform, "账号": account, "规范": guidance,
            "规范哈希": hashlib.sha256(guidance.encode("utf-8")).hexdigest(),
            "协作方式": mode, "格式版本": 1,
            "规范路径": entry.path.relative_to(ROOT).as_posix()}


def load_desktop(db, name, platform, account, *, brand=None):
    """查询启用版并从可信本地规则生成桌面创作快照。"""
    if PLATFORMS.get(platform) != ("wx" if account == "mirror" else account):
        raise ValueError(f"账号 {account} 与平台 {platform} 不匹配")
    entry = _enabled(db, platform).get(name)
    if entry is None:
        raise ValueError(f"栏目「{name}」在 {platform} 未登记或未启用")
    if brand is not None and entry.brand != brand:
        raise ValueError("品牌与栏目不匹配，请先查看已启用栏目")
    if account != ("xhs" if platform == "小红书" else ("wx" if entry.brand == "AI Startups" else "mirror")):
        raise ValueError("账号与栏目品牌不匹配")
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
            or (PLATFORMS[platform] != snapshot["账号"] and not (snapshot["账号"] == "mirror" and PLATFORMS[platform] in {"xhs", "wx"}))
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
    local = _desktop_entry(entries[0], platform, checked["账号"], legacy=not checked["规范路径"].startswith(("columns/active/", "columns/archive/")))
    # 文件移动不会改变已保存快照；以编号、版本和规范内容核对，保留原路径。
    if any(checked[k] != local[k] for k in _SNAPSHOT_FIELDS - {"规范路径"}):
        raise ValueError("规则快照与本地栏目规范不匹配")
    local["规范路径"] = checked["规范路径"]
    if "格式版本" in checked:
        local["格式版本"] = checked["格式版本"]
    return local

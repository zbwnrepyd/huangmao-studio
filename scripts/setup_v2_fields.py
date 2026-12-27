#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""为飞书「作品库」幂等补齐 V2.1 字段（只增不删、不重命名现有列）。

定位作品库：优先 FEISHU_TABLE_WORKS，否则按表名匹配「02 成稿库 / 成稿库 / 作品库」。
复用 hm/feishu.py 与 scripts/env_loader.py；已存在的字段一律跳过，类型不符立即报错。
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


env_loader = _load("hm_env_loader", ROOT / "scripts" / "env_loader.py")
sync_mod = _load(
    "hm_sync",
    ROOT / ".agents" / "skills" / "feishu-sync" / "scripts" / "sync.py",
)

from hm.feishu import Feishu, FeishuError  # noqa: E402

# V2.1 需要补齐的字段（与「纯飞书工作台」冻结规格一致；只增不删）
NEW_FIELDS: list[dict] = [
    {
        "field_name": "目标平台",
        "type": 3,
        "property": {"options": [{"name": "小红书"}, {"name": "公众号"}]},
    },
    {"field_name": "来源情报", "type": 1},
    {"field_name": "关联母稿", "type": 1},
    {"field_name": "实体标签", "type": 4},
    {"field_name": "创作交接", "type": 1},
    {"field_name": "下一步", "type": 1},
    {"field_name": "缺口自白", "type": 1},
    {
        "field_name": "图片状态",
        "type": 3,
        "property": {"options": [{"name": "已同步"}, {"name": "图片需更新"}]},
    },
]


def resolve_works(client) -> tuple[str, str | None]:
    """返回 (table_id, 物理表名或 None)。"""
    override = os.environ.get("FEISHU_TABLE_WORKS", "").strip()
    tables = client.tables()
    if override:
        name = next((n for n, tid in tables.items() if tid == override), None)
        return override, name
    for cand in sync_mod.TABLE_NAMES["works"]:
        for name, tid in tables.items():
            if name == cand or cand in name or name in cand:
                return tid, name
    raise FeishuError(
        "未找到「作品库」数据表（可用表：%s）" % ", ".join(sorted(tables))
    )


def main() -> int:
    env_loader.load(setenv=True)
    client = Feishu()
    table_id, table_name = resolve_works(client)
    if table_name:
        path = client._table_path(table_name)
    else:
        path = client._tables_path + "/" + quote(table_id, safe="")
    fields = client._fields(path)

    report = []
    for desired in NEW_FIELDS:
        name = desired["field_name"]
        if name in fields:
            existing = fields[name]
            if existing.get("type") != desired["type"]:
                raise FeishuError(
                    f"字段「{name}」已存在但类型为 {existing.get('type')}，期望 {desired['type']}；"
                    f"为保护现有数据，本次未做任何修改，请在飞书中人工核对"
                )
            report.append({"field": name, "action": "skip", "detail": "已存在，类型一致"})
        else:
            client._call("POST", path + "/fields", desired)
            report.append(
                {
                    "field": name,
                    "action": "created",
                    "detail": f"type {desired['type']}"
                    + ("（含预置选项）" if desired.get("property") else ""),
                }
            )

    # 回读复核：补列后必须真实出现在表头
    after = client._fields(path)
    missing = [d["field_name"] for d in NEW_FIELDS if d["field_name"] not in after]
    if missing:
        raise FeishuError("补列后回读复核失败，仍缺字段：" + "、".join(missing))

    print(
        json.dumps(
            {"table": table_name or table_id, "report": report, "ok": True},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (FeishuError, sync_mod.SyncError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)

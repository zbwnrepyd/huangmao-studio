import shutil

import pytest

from hm import columns
from hm.store import Store


def test_builtin_columns_and_scoped_guidance():
    db = Store()
    columns.seed(db)
    assert len(columns.active(db, "小红书")) == 8
    assert len(columns.active(db, "公众号")) == 5
    guidance = columns.load(db, "黄毛实测", "小红书", "mirror")
    assert guidance["版本"] == "1"
    assert "公共编辑规范" in guidance["规范"]
    assert "黄毛 Benchmark 镜像" in guidance["规范"]
    assert "失败样例" in guidance["规范"]
    assert "本周跑分热议" not in guidance["规范"]
    assert "AI Startups" not in guidance["规范"]
    with pytest.raises(ValueError, match="未启用"):
        columns.load(db, "AI公司介绍", "公众号", "wx")
    with pytest.raises(ValueError, match="不匹配"):
        columns.load(db, "黄毛实测", "小红书", "wx")


def test_register_version_and_preserve_switches(tmp_path, monkeypatch):
    original = columns.ROOT
    for name in ("columns", "platforms", "accounts"):
        shutil.copytree(original / name, tmp_path / name)
    monkeypatch.setattr(columns, "ROOT", tmp_path)
    db = Store()
    columns.seed(db)
    first = columns.load(db, "黄毛实测", "小红书", "xhs")
    old = next(row for row in db.rows("知识库") if row["标题"] == "黄毛实测")
    db.put("知识库", old["编号"], 启用=False)
    new_dir = tmp_path / "columns" / "test-v2"
    new_dir.mkdir()
    new_file = new_dir / "SKILL.md"
    new_file.write_text(
        """---
id: 03-huangmao-test
name: 黄毛实测
platform: 小红书
version: 2
enabled: true
---
第二版测试规范。
""",
        encoding="utf-8",
    )
    columns.seed(db)
    versions = [row for row in db.rows("知识库") if row["标题"] == "黄毛实测"]
    assert {row["版本"]: row["启用"] for row in versions} == {"1": False, "2": False}
    assert "黄毛实测" not in columns.active(db, "小红书")
    new = next(row for row in versions if row["版本"] == "2")
    db.put("知识库", new["编号"], 启用=True)
    db.save()
    columns.seed(db)
    assert not db.changes
    result = columns.load(db, "黄毛实测", "小红书", "xhs")
    assert result["版本"] == "2"
    assert "第二版测试规范" in result["规范"]
    assert result["规范哈希"] != first["规范哈希"]
    db.put("知识库", old["编号"], 启用=True)
    with pytest.raises(ValueError, match="启用了多个版本"):
        columns.active(db, "小红书")


def test_pilot_additive_and_brand_first():
    db = Store()
    columns.seed_pilot(db)
    db.save()
    assert columns.by_brand(db) == {"黄毛 Benchmark": {"评测拆解": ["小红书", "公众号"]}}
    item = columns.load(db, "评测拆解", "公众号", "wx", brand="黄毛 Benchmark")
    assert "黄毛 Benchmark" in item["规范"] and "AI Startups" not in item["规范"]
    with pytest.raises(ValueError, match="品牌"):
        columns.load(db, "评测拆解", "公众号", "wx", brand="AI Startups")
    db.put("知识库", db.rows("知识库")[0]["编号"], 启用=False, 链接="我的路径")
    db.save()
    columns.seed_pilot(db)
    assert not db.changes and columns.by_brand(db) == {}


def test_custom_pilot_not_replaced():
    db = Store()
    db.put("知识库", "custom", 分类="栏目", 标题="评测拆解", 启用=False)
    db.save()
    columns.seed_pilot(db)
    assert not db.changes

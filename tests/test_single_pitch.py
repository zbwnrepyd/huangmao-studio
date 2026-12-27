import pytest
from PIL import Image
from hm import layout, pitch, register
from hm.store import Store
from tests.test_workspace import API


def payload(**changes):
    return {"栏目": "AI选型指导", "选题编号": "t", "题目": "新题", "单一主线": "选择成本",
            "行文大纲": "先任务再比较", "判断": "重试影响成本", "主编定题": True, **changes}


def test_single_reuses_material_and_protects_decisions():
    db = Store()
    db.put("情报库", "i", 标题="一条公开线索")
    db.put("选题库", "t", 状态="待处理", 题目="旧题", 情报编号="i")
    db.put("选题库", "u", 状态="待处理", 题目="其他")
    db.save()
    point = pitch.apply(db, "takeaways", {"栏目": "AI选型指导", "条目": {"t": ["重试影响成本", "限制"], "u": ["甲", "乙"]}})[0]
    db.save()
    assert pitch.apply(db, "single", payload()) == "t"
    assert db.require("选题库", "t")["素材编号"] == point
    db.save()
    assert pitch.apply(db, "single", payload()) == "t"
    assert not db.changes
    with pytest.raises(ValueError):
        pitch.apply(db, "single", payload(判断="新判断"))
    assert not db.changes
    assert db.require("选题库", "u")["状态"] == "待处理"
    with pytest.raises(SystemExit):
        register.main(["single"])


@pytest.mark.parametrize("extra", [dict(栏目="其他栏目"), dict(单一主线="旧决定"), dict(行文大纲="旧提纲"),
                                  dict(素材编号="旧素材"), dict(当前稿件="稿"), dict(题目="保密")])
def test_single_rejects_conflicts(extra):
    db = Store()
    db.put("选题库", "t", **({"状态": "待处理", "题目": "旧题"} | extra))
    db.save()
    with pytest.raises(ValueError):
        pitch.apply(db, "single", payload())
    assert not db.changes


def test_single_image_placement_and_approvals(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    api = API()
    api.write(layout.NAMES["选题库"], [{"编号": "t", "状态": "待处理", "题目": "旧题"}])
    api.upload_illustration = lambda b: "image"
    api._call = lambda method, path, body: api.write(layout.NAMES["作品库"], [body["fields"]])
    def stage(action, **fields):
        db = Store(remote=layout.Remote(api))
        result = pitch.apply(db, action, {"栏目": "AI选型指导", **fields})
        db.save()
        return result
    stage("single", **{k: v for k, v in payload().items() if k != "栏目"})
    with pytest.raises(ValueError):
        stage("schedule", 选题编号="t", 载体平台="公众号", 排期="2027-01-03 10:30")
    stage("schedule", 选题编号="t", 载体平台="公众号", 排期="2027-01-03 10:30", 主编确认排期=True)
    (tmp_path / "runtime").mkdir()
    image = tmp_path / "runtime" / "p.png"
    Image.new("RGB", (10, 10)).save(image)
    args = dict(选题编号="t", 标题="题", 文案="文", 正文="字" * 800, 出处="来源", 插图=[str(image)], 插图位置=[20])
    with pytest.raises(ValueError):
        stage("final", **args)
    for bad in ([0], [801], [True], []):
        with pytest.raises(ValueError):
            stage("final", **(args | {"插图位置": bad, "主编审定图文": True}))
    assert stage("final", **args, 主编审定图文=True)

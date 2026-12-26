import pytest
from hm import layout, pitch, register
from hm.store import Store
from tests.test_workspace import API
from PIL import Image


def test_pending_minimum_and_confirmation():
    db = Store()
    for k in ["t","u"]:
        db.put("选题库", k, 状态="待处理", 情报编号="i")
    db.save()
    def step(stage, **data):
        return pitch.apply(db,stage,{"栏目":"AI选型指导",**data})
    assert len(pitch.pending(db)) == 2
    for invalid in [["a"],["b","b"]]:
        with pytest.raises(ValueError):
            step("takeaways", 条目={"t":["a","b"],"u":invalid})
        assert not db.changes
    points = step("takeaways", 条目={"t":["a","b"],"u":["c","d"]})
    assert len(set(points)) == 4
    assert points == step("takeaways", 条目={"t":["a","b"],"u":["c","d"]})
    ex = step("example", 原始链接="https://example.org", 低粉爆文拆解="限定读者", 情绪钩子="困惑",
              爆点="误区", 行文范式="案例对比")
    args = dict(判断编号=points[0],爆文编号=ex,H=3,K=2,R=2,匹配理由="读者一致",理由="各项解释")
    with pytest.raises(ValueError):
        step("match", **(args | {"R": 4}))
    match = step("match", **args)
    assert len(db.rows("选题素材")) == 6
    args = dict(匹配编号=match,题目="对比",单一主线="质量",行文大纲="对照",载体平台="公众号",排期="2027-01-03 10:30")
    with pytest.raises(ValueError):
        step("meeting", **args)
    assert len(pitch.pending(db)) == 2
    assert step("meeting", **args, 主编定题=True) == "t"
    assert [r["编号"] for r in pitch.pending(db)] == ["u"]
    assert not db.rows("作品库") and not db.rows("发布记录")
    with pytest.raises(SystemExit):
        register.main(["final"])


def test_final_upload_and_isolation(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    api = API()
    table = layout.NAMES["选题库"]
    api.write(table,[{"编号":"t","记录类型":"选题","栏目":"AI选型指导","状态":"已选","单一主线":"质量",
                       "载体平台":"公众号","行文大纲":"对比","素材编号":"m","排期":"2027-01-03 10:30"},
                     {"编号":"m","记录类型":"素材","takeaways":"判断"}])
    db = Store(remote=layout.Remote(api))
    assert len(db.rows("选题素材")) == len(db.rows("选题库")) == 1
    folder = tmp_path / "runtime"
    folder.mkdir()
    image = folder / "1.png"
    Image.new("RGB",(20,20)).save(image)
    api.upload_illustration = lambda b: "demo"
    def create(method, path, body):
        assert method == "POST" and path.endswith("/records")
        api.write(table,[body["fields"]])
    api._call = create
    data = dict(栏目="AI选型指导",选题编号="t",文案="文案",标题="标题",正文="一"*260,出处="来源",插图=[str(image)])
    with pytest.raises(ValueError):
        pitch.apply(db,"final",data)
    data["主编审定图文"] = True
    key = pitch.apply(db,"final",data)
    assert pitch.apply(db,"final",data) == key
    assert len(db.rows("作品库")) == 1
    assert not db.require("作品库",key)["是否发布"]
    assert db.require("作品库",key)["插图"] == [{"file_token":"demo"}]
    assert not db.rows("发布记录")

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
    with pytest.raises(ValueError):
        step("takeaways", 条目={"t":["a","b"]})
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
    assert db.require("选题库", "t")["状态"] == "选题会"
    with pytest.raises(ValueError):
        step("schedule", 选题编号="t", 载体平台="公众号", 排期="2027-01-03 10:30")
    db.put("选题库", "t", 载体平台="公众号", 排期="2027-01-03 10:30")
    assert step("schedule", 选题编号="t", 主编确认排期=True) == "t"
    assert step("schedule", 选题编号="t", 主编确认排期=True) == "t"
    with pytest.raises(ValueError):
        step("schedule", 选题编号="t", 主编确认排期=True, 排期="2027-01-04 10:30")
    with pytest.raises(ValueError):
        step("meeting", **args, 主编定题=True)
    assert [r["编号"] for r in pitch.pending(db)] == ["u"]
    assert not db.rows("作品库") and not db.rows("发布记录")
    with pytest.raises(SystemExit):
        register.main(["final"])


def test_final_upload_and_isolation(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    api = API()
    table = layout.NAMES["选题库"]
    api.write(table,[{"编号":"t","记录类型":"选题","栏目":"AI选型指导","状态":"已选","单一主线":"质量",
                       "载体平台":"公众号","行文大纲":"对比","素材编号":"m","排期":"2027-01-03 10:30"}])
    api.write(layout.NAMES["选题素材"], [{"编号":"m","记录类型":"素材","takeaways":"判断"}])
    db = Store(remote=layout.Remote(api))
    assert len(db.rows("选题素材")) == len(db.rows("选题库")) == 1
    folder = tmp_path / "runtime"
    folder.mkdir()
    image = folder / "1.png"
    Image.new("RGB",(20,20)).save(image)
    api.upload_illustration = lambda b: "demo"
    def create(method, path, body):
        assert method == "POST" and path.endswith("/records")
        assert path == "/" + layout.NAMES["作品库"] + "/records"
        api.write(layout.NAMES["作品库"],[body["fields"]])
    api._call = create
    data = dict(栏目="AI选型指导",选题编号="t",文案="文案",标题="标题",正文="一"*260,出处="来源",插图=[str(image)],插图位置=[250])
    with pytest.raises(ValueError):
        pitch.apply(db,"final",data)
    data["主编审定图文"] = True
    for positions in ([199], [261], [250, 260], [True], []):
        with pytest.raises(ValueError):
            pitch.apply(db, "final", data | {"插图位置": positions})
    with pytest.raises(ValueError):
        pitch.apply(db, "final", data | {"正文": "一" * 551})
    key = pitch.apply(db,"final",data)
    assert pitch.apply(db,"final",data) == key
    assert len(db.rows("作品库")) == 1
    assert db.require("作品库",key)["插图位置"] == "[250]"
    assert not db.require("作品库",key)["是否发布"]
    assert db.require("作品库",key)["插图"] == [{"file_token":"demo"}]
    assert not db.rows("发布记录")


def test_remote_complete_flow(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    api = API()
    api.write(layout.NAMES["选题库"], [{"编号": "t", "状态": "待处理", "题目": "比较", "情报编号": "i"}])
    api.upload_illustration = lambda content: "picture-token"
    def create(method, path, body):
        assert method == "POST" and path == "/" + layout.NAMES["作品库"] + "/records"
        api.write(layout.NAMES["作品库"], [body["fields"]])
    api._call = create
    def step(stage, **values):
        db = Store(remote=layout.Remote(api))
        result = pitch.apply(db, stage, {"栏目": "AI选型指导", **values})
        db.save()
        return result
    points = step("takeaways", 条目={"t": ["成本", "限制"]})
    ex = step("example", 原始链接="https://example.org", 低粉爆文拆解="拆解", 情绪钩子="疑问", 爆点="代价", 行文范式="对比")
    match = step("match", 判断编号=points[0], 爆文编号=ex, H=3, K=2, R=2, 匹配理由="相关", 理由="逐项解释")
    step("meeting", 匹配编号=match, 题目="成本", 单一主线="计算成本", 行文大纲="先条件再比较", 主编定题=True)
    db = Store(remote=layout.Remote(api))
    db.put("选题库", "t", 载体平台="公众号", 排期="2027-01-03 10:30")
    db.save()
    step("schedule", 选题编号="t", 主编确认排期=True)
    (tmp_path / "runtime").mkdir()
    image = tmp_path / "runtime" / "illustration.png"
    Image.new("RGB", (20, 20)).save(image)
    key = step("final", 选题编号="t", 标题="成本", 文案="摘要", 正文="字" * 260,
               出处="https://example.org", 插图=[str(image)], 插图位置=[250], 主编审定图文=True)
    remote = Store(remote=layout.Remote(api))
    assert remote.require("作品库", key)["插图位置"] == "[250]"
    assert remote.require("作品库", key)["插图"] == [{"file_token": "picture-token"}]
    assert remote.require("选题库", "t")["当前稿件"] == key
    assert len(remote.rows("选题素材")) == 4


def test_schedule_rejects_conflict_with_manually_entered_values():
    db = Store()
    db.put("选题库", "t", 状态="选题会", 栏目="AI选型指导", 题目="题", 单一主线="线", 行文大纲="纲", 素材编号="m", 载体平台="公众号", 排期="2027-01-03 10:30")
    db.save()
    with pytest.raises(ValueError, match="已有人工填写"):
        pitch.apply(db, "schedule", {"栏目": "AI选型指导", "选题编号": "t", "主编确认排期": True, "排期": "2027-01-04 10:30"})
    assert not db.changes


def test_editorial_round_trip_across_fresh_sessions(tmp_path, monkeypatch):
    """跨进程恢复、重复交稿、发布、两次累计回填。只用模拟飞书。"""
    from datetime import timedelta
    from hm import desk, intake, operations, reading, studio, work

    monkeypatch.chdir(tmp_path)
    api = API()
    uploads = {}

    def upload(content):
        token = f"img{len(uploads)}"
        uploads[token] = content
        return token

    def create(method, path, body):
        assert method == "POST" and path == "/" + layout.NAMES["作品库"] + "/records"
        api.write(layout.NAMES["作品库"], [body["fields"]])

    def fresh():
        return Store(remote=layout.Remote(api))

    def stage(action, **fields):
        store = fresh()
        key = pitch.apply(store, action, dict(栏目="AI选型指导", **fields))
        store.save()
        return key

    api.upload_illustration = upload
    api.download_illustration = uploads.__getitem__
    api._call = create
    url = "https://example.org/article"
    stamp = work.local(intake.now()) - timedelta(days=9)
    db = fresh()
    db.put("情报库", "i", 采集方式="自动", 标题="模型性能公布", 摘要="研究人员发布了新一轮评估结果。",
           原始链接=url, 晚上聊=True, 采集时间=intake.now(), 信源编号="metr-blog")
    reading.refresh(db)
    db.put("选题库", "t", 状态="待处理", 题目="选择哪一个", 情报编号="i", 评测="模型对比")
    db.save()
    assert studio.brief(desk.today(fresh()))["晚上聊"][0]["中文摘要"]
    points = stage("takeaways", 条目={"t": ["效果需控制工具", "价格要计重试"]})
    example = stage("example", 原始链接="https://example.org/ref", 低粉爆文拆解="误区",
                    情绪钩子="焦虑", 爆点="反差", 行文范式="对比")
    match = stage("match", 判断编号=points[0], 爆文编号=example, H=2, K=2, R=3, 匹配理由="样例", 理由="样例")
    stage("meeting", 匹配编号=match, 题目="哪个更省", 单一主线="重试成本", 行文大纲="案例", 主编定题=True)
    assert studio.brief(desk.today(fresh()))["选题会"][0]["题目"] == "哪个更省"
    assert "哪个更省" in work.board(fresh(), intake.now()[:10])
    stage("schedule", 选题编号="t", 主编确认排期=True, 排期=stamp.strftime("%Y-%m-%d %H:%M"), 载体平台="公众号")
    assert studio.brief(desk.today(fresh()))["已定题"][0]["排期"]

    image = tmp_path / "runtime" / "p.png"
    image.parent.mkdir()
    Image.new("RGB", (21, 21)).save(image)
    args = dict(选题编号="t", 标题="对比", 文案="费用", 正文="样例" * 130, 出处=url,
                插图=[str(image)], 插图位置=[250], 主编审定图文=True)
    wid = stage("final", **args)
    assert wid == stage("final", **args) and len(uploads) == 1
    db = fresh()
    work.approve(db, wid)
    db.save()
    folder = work.export(fresh(), wid, tmp_path)
    assert (folder / "插图01.png").read_bytes() == image.read_bytes()

    db = fresh()
    pid = work.schedule(db, wid, "mirror")
    db.save()
    db = fresh()
    work.published(db, pid, "https://example.org/published", stamp.isoformat())
    db.save()
    db = fresh()
    assert db.require("作品库", wid)["是否发布"]
    post = db.require("发布记录", pid)
    assert len(operations.due(post, {}, work.local(intake.now()))) == 2
    for period in ("24小时", "7天"):
        db.put("运营快照", pid + "-" + period, 发布编号=pid, 观察期=period, 阅读=120, 分享=0, 涨粉=0)
    db.save()
    db = fresh()
    snapshots = {r["观察期"]: r for r in db.rows("运营快照")}
    assert len(snapshots) == 2 and not operations.due(post, snapshots, work.local(intake.now()))
    assert "AI选型指导" in work.recap(db, intake.now()[:10])
    db.save()
    assert all(len(fresh().rows(table)) == 1 for table in ("复盘", "作品库", "发布记录"))

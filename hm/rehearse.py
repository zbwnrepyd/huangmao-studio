"""隔离暂存表的合成流程演练；只在完整核验后清除本轮记录。"""
import secrets
import tempfile
from pathlib import Path
from urllib.parse import quote

from PIL import Image

from . import layout, pitch
from .store import Store

_KEYS = ("选题库", "选题素材", "作品库")


def _normalized(row):
    def norm(key, value):
        if key == "插图" and isinstance(value, list):
            return [item.get("file_token") for item in value]
        return value
    return {k: norm(k, v) for k, v in row.items() if v not in (None, "", []) and v is not False}


class _Isolated:
    def __init__(self, api, names):
        self.api, self.names = api, names
        tables = api.tables()
        if (set(names) != set(_KEYS) or len(set(names.values())) != 3
                or any(not isinstance(n, str) or not n.startswith("98 演练 · ") for n in names.values())
                or any(n not in tables for n in names.values())
                or len({tables[n] for n in names.values()}) != 3):
            raise ValueError("演练表不合法")
        self.paths = {layout.NAMES[k]: api._table_path(names[k]) for k in _KEYS}
        if len(set(self.paths.values())) != 3:
            raise ValueError("演练表标识冲突")
        self.map = {layout.NAMES[k]: names[k] for k in _KEYS}
        self.expected = {table: {} for table in self.map}
        for logical in self.map:
            if api.read(self.map[logical]):
                raise ValueError("演练表必须为空")
            fields = api._fields(self.paths[logical])
            if any(fields.get(k, {}).get("type") != v for k, v in layout.FIELDS[next(x for x in _KEYS if layout.NAMES[x] == logical)].items()):
                raise ValueError("演练表字段不符")

    def _table_path(self, table):
        return self.paths[table]

    def _fields(self, path):
        if path not in self.paths.values():
            raise ValueError("禁止访问其他表")
        return self.api._fields(path)

    def read(self, table):
        return self.api.read(self.map[table])

    def _snapshot(self, table):
        rows = self.read(table)
        result = {r["_rid"]: _normalized(r) for r in rows}
        if len(result) != len(rows):
            raise ValueError("记录标识重复")
        return result

    def _check(self):
        if any(self._snapshot(t) != s for t, s in self.expected.items()):
            raise ValueError("演练记录发生变化")

    def _after(self, table, patches):
        before, after = self.expected[table], self._snapshot(table)
        by_number = {r.get("编号"): rid for rid, r in after.items()}
        if len(by_number) != len(after) or len(after) != len(before) + sum(not r.get("_rid") for r in patches):
            raise ValueError("写入回读数量不符")
        expected = dict(before)
        for patch in patches:
            rid = patch.get("_rid") or by_number.get(patch.get("编号"))
            if not rid or (patch.get("_rid") and rid not in before) or (not patch.get("_rid") and rid in before):
                raise ValueError("写入回读标识不符")
            row = dict(before.get(rid, {"_rid": rid}))
            for k, v in patch.items():
                if k == "_rid":
                    continue
                value = _normalized({k: v})
                if value:
                    row.update(value)
                else:
                    row.pop(k, None)
            expected[rid] = row
        if expected != after:
            raise ValueError("写入回读内容不符")
        self.expected[table] = after

    def write(self, table, rows):
        if self._snapshot(table) != self.expected[table]:
            raise ValueError("演练记录发生变化")
        self.api.write(self.map[table], rows)
        self._after(table, rows)

    def _call(self, method, path, body=None):
        table = next((t for t, p in self.paths.items() if path == p + "/records"), None)
        if method != "POST" or table != layout.NAMES["作品库"] or set(body or {}) != {"fields"}:
            raise ValueError("禁止演练外操作")
        self._check()
        result = self.api._call(method, path, body)
        self._after(table, [body["fields"]])
        return result

    def upload_illustration(self, data):
        self._check()
        return self.api.upload_illustration(data)

    def cleanup(self):
        self._check()
        for table in self.map:
            for rid in list(self.expected[table]):
                if self._snapshot(table) != self.expected[table]:
                    raise ValueError("演练记录发生变化")
                self.api._call("DELETE", self.paths[table] + "/records/" + quote(rid, safe=""))
                del self.expected[table][rid]
        self._check()


def run(api, names):
    """对三个空暂存表进行完整合成演练；失败时保留记录供人工核对。"""
    try:
        isolated = _Isolated(api, names)
        db = Store(remote=layout.Remote(isolated))
        key = "rehearsal-" + secrets.token_hex(12)
        db.put("选题库", key, 题目="演练选题", 状态="待处理", 情报编号="演练")
        db.save()
        def step(stage, **data):
            result = pitch.apply(db, stage, {"栏目": "AI选型指导", **data})
            db.save()
            return result
        points = step("takeaways", 条目={key: ["演练判断甲", "演练判断乙"]})
        example = step("example", 原始链接="https://example.org/", 低粉爆文拆解="演练拆解", 情绪钩子="演练钩子", 爆点="演练亮点", 行文范式="演练范式")
        match = step("match", 判断编号=points[0], 爆文编号=example, H=3, K=2, R=2, 匹配理由="演练匹配", 理由="演练评分")
        step("meeting", 匹配编号=match, 题目="演练标题", 单一主线="演练主线", 行文大纲="演练大纲", 主编定题=True)
        step("schedule", 选题编号=key, 载体平台="公众号", 排期="2030-01-01 10:00", 主编确认排期=True)
        runtime = Path("runtime").resolve()
        runtime.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="rehearse-", dir=runtime) as folder:
            image = Path(folder) / "test.png"
            Image.new("RGB", (1, 1), "white").save(image)
            work = step("final", 选题编号=key, 标题="演练成稿", 文案="演练文案", 正文="演" * 260,
                        出处="演练来源", 插图=[str(image)], 插图位置=[250], 主编审定图文=True)
        saved = db.require("作品库", work)
        if saved.get("状态") != "已定稿" or saved.get("插图位置") != "[250]" or len(saved.get("插图", [])) != 1:
            raise ValueError("成稿核验失败")
        isolated.cleanup()
        return {"状态": "通过", "测试记录": 6}
    except Exception as exc:
        import traceback
        from .views import _api_error, FeishuError
        print("演练异常", type(exc).__name__, _api_error(exc) if isinstance(exc, FeishuError) else "",
              [(Path(f.filename).name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)[-4:]], flush=True)
        raise ValueError("暂存表演练未完成，记录保留供核对") from None

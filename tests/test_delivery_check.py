import json
from datetime import datetime, timezone
from hm import delivery_check as check


def sample():
    source = dict(title="中文新闻标题", summary="这是可阅读的中文新闻摘要。", source="来源", published="", collected="", url="")
    return dict(generated=datetime.now(timezone.utc).isoformat(), events=[dict(title=source["title"], category="新闻", collected="", sources=[source])], categories=["新闻"], total=1, next="")


def test_public_uses_only_public_routes(monkeypatch):
    seen = []
    def get(path):
        seen.append(path)
        return json.dumps(sample(), ensure_ascii=False).encode() if path == "/api/data" else b"<html></html>"
    monkeypatch.setattr(check, "_get", get)
    assert not check.public()
    assert seen == ["/", "/models", "/products", "/api/data"]


def test_public_rejects_private_field(monkeypatch, capsys):
    data = sample()
    data["events"][0]["sources"][0]["备注"] = "private"
    monkeypatch.setattr(check, "_get", lambda path: json.dumps(data).encode() if path == "/api/data" else b"<html></html>")
    assert check.main(["public"]) == 1
    assert "private" not in capsys.readouterr().out


def test_feishu_checks_fields_and_handoff(monkeypatch):
    class Fake:
        def tables(self): return {v: "id" for v in check.layout.ACTIVE.values()}
        def _table_path(self, table): return table
        def _fields(self, table):
            logical = next(k for k, v in check.layout.ACTIVE.items() if v == table)
            fields = {k: {"type": v} for k, v in check.layout.FIELDS[logical].items()}
            if logical == "作品库":
                from scripts.setup_v2_fields import NEW_FIELDS
                fields.update({item["field_name"]:item for item in NEW_FIELDS})
            return fields
    monkeypatch.setattr(check, "Feishu", Fake)
    calls = []
    monkeypatch.setattr(check.desk, "today", lambda db, with_columns: calls.append(with_columns) or {"数据来源": "飞书", "启用栏目": ["模拟"], "晚上聊": []})
    monkeypatch.setattr(check.handoff, "handoff", lambda snapshot, states: calls.append(states))
    check.feishu()
    assert calls == [True, []]


def test_failure_hides_exception(monkeypatch, capsys):
    def fail(): raise RuntimeError("private secret")
    monkeypatch.setattr(check, "feishu", fail)
    assert check.main(["feishu"]) == 1
    assert "private" not in capsys.readouterr().out


def test_public_accepts_resolved_rank_links_and_rejects_raw_or_private_fields(monkeypatch):
    data = sample()
    src = data["events"][0]["sources"][0]
    board = {"id": "auto-aac-bench", "kind": "models", "name": "AAC-Bench", "count": 7}
    src.update(scope="benchmark", label="新榜与更新", basis="作者报告", boards=[board])
    monkeypatch.setattr(check, "_get", lambda path: json.dumps(data).encode() if path == "/api/data" else b"<html></html>")
    assert not check.public()
    for extra in ({"备注": "private"}, {"kind": "raw"}, {"name": "飞书私密"}, {"count": False}, {"id": "https://bad.invalid"}):
        src["boards"] = [{**board, **extra}]
        assert check.main(["public"]) == 1
    src.pop("boards")
    src["board_ids"] = ["auto-aac-bench"]
    assert check.main(["public"]) == 1

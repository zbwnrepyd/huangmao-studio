import copy

import pytest

from hm import intake
from hm.store import Store, uid


URL = "https://latent.space/p/atlassian"


def article(url):
    return {"原始链接": url, "标题": "文章", "摘要": "Claude vs Gemini"}


def collect(db, sid, *urls):
    return intake.batch(db, {"id": sid}, [article(url) for url in urls], [], "2026-01-01")


@pytest.mark.parametrize("first,second", [(URL, URL + "/"), (URL + "/", URL)])
def test_cross_batch_keeps_first_record(first, second):
    db = Store()
    assert collect(db, "latent-main", first) == (1, 0)
    row = db.rows("情报库")[0]
    db.put("情报库", row["编号"], 晚上聊=True, 我的想法="私人备注")
    assert collect(db, "latent-blog", second) == (0, 0)
    assert len(db.rows("情报库")) == 1
    assert row["编号"] == uid("I", intake.canonical(first))
    current = db.get("情报库", row["编号"])
    assert current["原始链接"] == first
    assert current["晚上聊"] is True and current["我的想法"] == "私人备注"


def test_same_batch_and_queries():
    db = Store()
    assert collect(db, "latent-main", URL, URL + "/", URL + "?a=1", URL + "/?a=2") == (3, 0)
    assert collect(db, "latent-blog", URL + "/?a=1") == (0, 0)


def test_manual_existing_keeps_original_and_notes():
    db = Store()
    key = uid("I", URL + "/")
    db.put("情报库", key, 原始链接=URL + "/", 标题="手工", 采集方式="人工", 备注="私密笔记", 晚上聊=True)
    before = copy.deepcopy(db.data)
    assert collect(db, "latent-main", URL) == (0, 0)
    assert db.data == before
    row = db.get("情报库", key)
    assert len(db.rows("情报库")) == 1
    assert row["原始链接"] == URL + "/" and row["备注"] == "私密笔记" and row["晚上聊"] is True


def test_other_sources_and_sites_are_unchanged():
    db = Store()
    assert collect(db, "other", URL, URL + "/") == (2, 0)
    other = Store()
    assert collect(other, "latent-main", "https://example.com/p", "https://example.com/p/") == (2, 0)
    assert collect(other, "latent-main", "https://latent.space/p/a/b", "https://latent.space/p/a/b/") == (2, 0)
    third = Store()
    assert collect(third, "other", URL) == (1, 0)
    assert collect(third, "latent-main", URL + "/") == (1, 0)


def test_existing_duplicate_history_is_untouched():
    db = Store()
    for url in (URL, URL + "/"):
        db.put("情报库", uid("I", url), 原始链接=url, 信源编号="latent-main", 采集方式="自动", 状态="待处理", 摘要="")
    before = copy.deepcopy(db.data)
    assert collect(db, "latent-main", URL) == (0, 0)
    assert db.data == before

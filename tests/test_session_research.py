import json
import sys
import types
from pathlib import Path

import pytest

from hm import session

PLAN = {"情报编号": "i-1", "作者原问": "问题", "已确认": "角度", "建议": "建议", "待定": "待定", "依据": "依据", "下一步": "下一步"}
R1 = "R-" + "a" * 20
R2 = "R-" + "b" * 20


@pytest.fixture
def archives(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    records = {key: {"研究编号": key, "问题": "私密资料", "证据": [], "反证": "无", "待核": "无", "素材": []} for key in (R1, R2)}
    def load(key):
        if key not in records:
            raise ValueError("缺失")
        return records[key]
    monkeypatch.setitem(sys.modules, "hm.research", types.SimpleNamespace(load=load))
    import hm
    monkeypatch.delattr(hm, "research", raising=False)
    return records


def test_link_replace_resume_and_missing(archives):
    with pytest.raises(ValueError, match="研究档案"):
        session.change("save", {**PLAN, "研究编号": "R-" + "c" * 20})
    saved = session.change("save", {**PLAN, "研究编号": R1})
    key = saved["本地编号"]
    assert session.resume(key)["研究资料"] == archives[R1]
    assert session.listing()[0]["研究编号"] == R1
    session.change("save", PLAN, version=1)
    assert session.resume(key)["研究编号"] == R1
    session.change("save", {**PLAN, "研究编号": R2}, version=2)
    assert session.resume(key)["研究编号"] == R2
    before = Path(saved["进度"]).read_bytes()
    del archives[R2]
    with pytest.raises(ValueError, match="缺失或损坏"):
        session.resume(key)
    assert Path(saved["进度"]).read_bytes() == before


@pytest.mark.parametrize("form", ["小红书图文", "公众号长文"])
def test_research_passed_to_build_and_revise_and_not_in_state(archives, monkeypatch, form):
    from hm import local_pages, local_article
    calls = []
    def build(folder, data, **kwargs):
        calls.append(kwargs)
        folder.mkdir()
        (folder / "index.html").write_text("预览")
        if form == "公众号长文":
            (folder / "article.json").write_text(json.dumps(data))
            (folder / "正文.md").write_text("正文")
        else:
            (folder / "pages.json").write_text(json.dumps(data))
    def revise(source, folder, number, data, **kwargs):
        if form == "公众号长文":
            data = {"标题": "标题", "章节": [data]}
        else:
            data = [data]
        build(folder, data, **kwargs)
    module = local_article if form == "公众号长文" else local_pages
    monkeypatch.setattr(module, "build", build)
    monkeypatch.setattr(module, "revise", revise)
    saved = session.change("save", {**PLAN, "形式": form, "研究编号": R1})
    key = saved["本地编号"]
    page = {"title": "标题", "body": "正文", "素材序号": 1}
    draft = {"标题": "标题", "章节": [page]} if form == "公众号长文" else {"页面": [page], "配文": "配文"}
    preview = session.change("preview", draft, key, 1)
    with pytest.raises(ValueError, match="已有预览"):
        session.change("save", {**PLAN, "形式": form, "研究编号": R2}, version=2)
    session.change("revise", page, key, 2, 1)
    assert all(call["research_id"] == R1 for call in calls)
    assert "私密资料" not in Path(saved["进度"]).read_text()
    assert "私密资料" not in Path(preview["预览"]).read_text()
    session.change("seal", {"云稿": "https://sample.feishu.cn/docx/sample"}, key, 3)
    assert session.resume(key)["研究编号"] == R1
    with pytest.raises(ValueError, match="封存"):
        session.change("save", {**PLAN, "形式": form, "研究编号": R2}, version=4)


def test_asset_requires_research_and_positive_integer(archives):
    saved = session.change("save", PLAN)
    for value in (1, 0, True):
        with pytest.raises(ValueError, match="素材"):
            session.change("preview", {"页面": [{"title": "标题", "body": "正文", "素材序号": value}], "配文": "配文"}, saved["本地编号"], 1)

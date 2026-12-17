import stat
from unittest.mock import Mock, call

import pytest

from hm import cloud
from hm.feishu import FeishuError


URL = "https://example.feishu.cn/docx/doc123?tab=latest#section"
PATH = "/docx/v1/documents/doc123"


def metadata(revision=12, title="定稿标题"):
    return {"document": {"title": title, "revision_id": revision}}


def test_read_cloud_text_and_version():
    api = Mock()
    body = "\n完整正文\n\n" + "汉" * 5000 + "\n"
    api._call.side_effect = [
        metadata(),
        {"content": "定稿标题\n" + body},
        metadata(),
    ]
    assert cloud.read(api, URL) == {"标题": "定稿标题", "正文": body, "版本": "12"}
    assert api._call.call_args_list == [
        call("GET", PATH),
        call("GET", PATH + "/raw_content"),
        call("GET", PATH),
    ]


@pytest.mark.parametrize(
    "url",
    [
        "https://example.feishu.cn/wiki/doc123",
        "https://example.feishu.cn.example.net/docx/doc123",
        "https://user@example.feishu.cn/docx/doc123",
        "http://example.feishu.cn/docx/doc123",
        "https://example.feishu.cn/docx/a%2Fb",
    ],
)
def test_invalid_link_never_calls_feishu(url):
    api = Mock()
    with pytest.raises(ValueError, match="HTTPS"):
        cloud.read(api, url)
    api._call.assert_not_called()


@pytest.mark.parametrize("after", [metadata(13), metadata(title="新标题")])
def test_decline_snapshot_changed_during_download(after):
    api = Mock()
    api._call.side_effect = [metadata(), {"content": "正文"}, after]
    with pytest.raises(FeishuError, match="已更新"):
        cloud.read(api, URL)


def test_missing_body_and_private_resource_id():
    api = Mock()
    api._call.side_effect = [metadata(), {"content": "定稿标题\n"}, metadata()]
    with pytest.raises(FeishuError, match="有效的文档正文"):
        cloud.read(api, URL)
    api._call.side_effect = FeishuError("飞书接口 GET doc123 HTTP 403")
    with pytest.raises(FeishuError, match="GET \\[文档编号\\] HTTP 403"):
        cloud.read(api, URL)


def test_preserve_fields_and_extract_sources():
    work = {"标题": "旧", "正文": "旧文", "出处": "旧出处", "第一问": "编辑完成"}
    snapshot = {"标题": "新", "正文": "新文\n资料来源\nhttps://example.org/source\n"}
    edited = cloud.apply(work, snapshot)
    assert edited == {
        "标题": "新",
        "正文": "新文",
        "出处": "https://example.org/source",
        "第一问": "编辑完成",
    }
    assert work["正文"] == "旧文"
    assert cloud.apply(work, {"标题": "新", "正文": "新文"})["出处"] == "旧出处"


def test_working_copy_is_private_and_never_overwritten(tmp_path):
    first = cloud.save(tmp_path, "work-1", {"标题": "首稿", "正文": "正文\n"})
    second = cloud.save(tmp_path, "work-1", {"标题": "改稿", "正文": "新正文\n"})
    assert first != second
    assert first.parent == tmp_path / "云端定稿"
    assert first.read_text(encoding="utf8") == "# 首稿\n\n正文\n"
    assert second.read_text(encoding="utf8") == "# 改稿\n\n新正文\n"
    assert stat.S_IMODE(first.stat().st_mode) == 0o600
    with pytest.raises(ValueError, match="非法字符"):
        cloud.save(tmp_path, "../outside", {})

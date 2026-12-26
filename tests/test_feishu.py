import io
import json
import os
import unittest
from unittest.mock import call, patch
from urllib.error import HTTPError

from hm.feishu import Feishu, FeishuError

TABLES = "/bitable/v1/apps/base/tables"
TABLE = TABLES + "/tbl"
ENV = {
    "FEISHU_APP_ID": "app",
    "FEISHU_APP_SECRET": "secret",
    "FEISHU_APP_TOKEN": "base",
}


class FeishuTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.api = Feishu()

    def test_illustration_download_only_uses_media_identifier(self):
        with patch("hm.feishu.build_opener") as opener, patch.object(self.api, "_authenticate") as auth:
            for bad in ("", "..", "../abc", "https://example.org/a", "x?y", "a%2fb", None):
                with self.assertRaises(FeishuError):
                    self.api.download_illustration(bad)
            auth.assert_not_called()
            self.api._token = "tenant"
            opener.return_value.open.return_value = io.BytesIO(b"image")
            self.assertEqual(self.api.download_illustration("abc123"), b"image")
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, "https://open.feishu.cn/open-apis/drive/v1/medias/abc123/download")
            self.assertEqual(request.get_header("Authorization"), "Bearer tenant")
            self.assertIsNone(opener.call_args.args[0]().redirect_request(None))
            opener.return_value.open.side_effect = HTTPError(request.full_url, 403, "abc123", {}, io.BytesIO())
            with self.assertRaisesRegex(FeishuError, "403") as err:
                self.api.download_illustration("abc123")
            self.assertNotIn("abc123", str(err.exception))

    def test_credentials_required(self):
        del os.environ["FEISHU_APP_SECRET"]
        with self.assertRaisesRegex(FeishuError, "FEISHU_APP_SECRET"):
            Feishu()

    def test_auth_and_tables_pagination_over_http(self):
        responses = [
            {"code": 0, "tenant_access_token": "tenant", "expire": 7200},
            {
                "code": 0,
                "data": {
                    "items": [{"name": "甲", "table_id": "tbl"}],
                    "has_more": True,
                    "page_token": "a+b",
                },
            },
            {"code": 0, "data": {"items": [{"name": "乙", "table_id": "tbl2"}]}},
        ]
        with patch(
            "hm.feishu.urlopen",
            side_effect=[
                io.BytesIO(json.dumps(response).encode()) for response in responses
            ],
        ) as urlopen:
            self.assertEqual(self.api.tables(), {"甲": "tbl", "乙": "tbl2"})
        auth, first, second = [entry.args[0] for entry in urlopen.call_args_list]
        self.assertEqual(
            json.loads(auth.data), {"app_id": "app", "app_secret": "secret"}
        )
        self.assertIsNone(auth.get_header("Authorization"))
        self.assertEqual(first.get_header("Authorization"), "Bearer tenant")
        self.assertTrue(second.full_url.endswith("page_size=100&page_token=a%2Bb"))

    def test_http_and_business_errors(self):
        with patch(
            "hm.feishu.urlopen",
            side_effect=HTTPError(
                "",
                403,
                "",
                {"X-Tt-Logid": "LOG"},
                io.BytesIO(b'{"code":99991672}'),
            ),
        ):
            with self.assertRaisesRegex(FeishuError, "99991672.*LOG"):
                self.api.tables()
        with patch("hm.feishu.urlopen", return_value=io.BytesIO(b'{"code":1254003}')):
            with self.assertRaisesRegex(FeishuError, "1254003"):
                self.api.tables()

    def test_setup_creates_with_primary_first_and_only_adds_missing_fields(self):
        fields = [{"field_name": "编号", "type": 1, "is_primary": True}]
        added = {"field_name": "附件", "type": 17}
        call_api = self.enterContext(
            patch.object(
                self.api,
                "_call",
                side_effect=[
                    {"items": [{"name": "已有", "table_id": "tbl"}]},
                    {"items": fields},
                    {"field": added},
                    {"table_id": "tbl2"},
                    {
                        "items": [
                            {"name": "已有", "table_id": "tbl"},
                            {"name": "新表", "table_id": "tbl2"},
                        ]
                    },
                    {"items": fields + [added]},
                    {"items": fields + [{"field_name": "评分", "type": 2}]},
                ],
            )
        )
        schema = {"已有": {"编号": 1, "附件": 17}, "新表": {"评分": 2, "编号": 1}}
        self.api.setup(schema)
        self.api.setup(schema)
        self.assertEqual(
            [entry for entry in call_api.call_args_list if entry.args[0] == "POST"],
            [
                call("POST", TABLE + "/fields", added),
                call(
                    "POST",
                    TABLES,
                    {
                        "table": {
                            "name": "新表",
                            "fields": [
                                {"field_name": "编号", "type": 1},
                                {"field_name": "评分", "type": 2},
                            ],
                        }
                    },
                ),
            ],
        )

    def test_setup_rejects_existing_schema_conflict(self):
        call_api = self.enterContext(
            patch.object(
                self.api,
                "_call",
                side_effect=[
                    {"items": [{"name": "已有", "table_id": "tbl"}]},
                    {
                        "items": [
                            {"field_name": "编号", "type": 1, "is_primary": True},
                            {"field_name": "评测", "type": 7},
                        ]
                    },
                ],
            )
        )
        with self.assertRaisesRegex(FeishuError, "评测.*类型不符"):
            self.api.setup({"已有": {"编号": 1, "评测": 2}})
        self.assertEqual(
            [entry.args[0] for entry in call_api.call_args_list], ["GET", "GET"]
        )

    def test_read_normalizes_text_and_keeps_attachments(self):
        self.api._table_ids = {"表": "tbl"}
        attachment = [{"file_token": "f", "name": "截图.jpg"}]
        fields = [
            {"field_name": name, "type": kind}
            for name, kind in {"编号": 1, "附件": 17, "数字": 2, "复选": 7}.items()
        ]
        remote = {
            "编号": [{"text": "ab"}, {"text": "cd", "type": "url"}],
            "附件": attachment,
            "数字": 0,
            "复选": False,
        }
        call_api = self.enterContext(
            patch.object(
                self.api,
                "_call",
                side_effect=[
                    {"items": fields},
                    {
                        "items": [{"fields": remote, "record_id": "rec1"}],
                        "has_more": True,
                        "page_token": "2",
                    },
                    {"items": [{"fields": {"编号": "ef"}, "record_id": "rec2"}]},
                ],
            )
        )
        self.assertEqual(
            self.api.read("表"),
            [
                {
                    "编号": "abcd",
                    "附件": attachment,
                    "数字": 0,
                    "复选": False,
                    "_rid": "rec1",
                },
                {"编号": "ef", "_rid": "rec2"},
            ],
        )
        call_api.assert_called_with(
            "GET", TABLE + "/records", query={"page_size": 500, "page_token": "2"}
        )

    def test_write_batches_updates_and_inserts_without_writing_attachments(self):
        self.api._table_ids = {"表": "tbl"}
        self.api._batch_size = 2
        call_api = self.enterContext(
            patch.object(
                self.api,
                "_call",
                side_effect=[
                    {"items": [{"field_name": "附件", "type": 17}]},
                    {},
                    {},
                    {},
                ],
            )
        )
        self.api.write(
            "表",
            [
                {"编号": "a", "附件": []},
                {"编号": "b"},
                {"编号": "c"},
                {"_rid": "rec1", "备注": None, "_local": "忽略", "附件": []},
                {"_rid": "rec2", "附件": []},
            ],
        )
        self.assertEqual(
            call_api.call_args_list[1:],
            [
                call(
                    "POST",
                    TABLE + "/records/batch_update",
                    {
                        "records": [{"record_id": "rec1", "fields": {"备注": None}}],
                    },
                ),
                call(
                    "POST",
                    TABLE + "/records/batch_create",
                    {
                        "records": [
                            {"fields": {"编号": "a"}},
                            {"fields": {"编号": "b"}},
                        ],
                    },
                ),
                call(
                    "POST",
                    TABLE + "/records/batch_create",
                    {
                        "records": [{"fields": {"编号": "c"}}],
                    },
                ),
            ],
        )

    def test_form_disables_sharing_and_updates_visibility(self):
        self.api._table_ids = {"人工收件箱": "tbl"}
        fields = [
            {"field_id": f"fld{i}", "field_name": name, "type": kind}
            for i, (name, kind) in enumerate(
                [
                    ("编号", 1),
                    ("原始链接", 1),
                    ("备注", 1),
                    ("附件", 17),
                    ("评测", 7),
                    ("状态", 1),
                ]
            )
        ]
        view_id = "vew"
        call_api = self.enterContext(
            patch.object(
                self.api,
                "_call",
                side_effect=[
                    {"items": fields},
                    {"items": []},
                    {"view": {"view_id": view_id}},
                    *({} for _ in range(7)),
                ],
            )
        )
        self.assertEqual(self.api.form(), view_id)
        self.assertEqual(
            call_api.call_args_list[2:4],
            [
                call(
                    "POST",
                    TABLE + "/views",
                    {"view_type": "form", "view_name": "人工收件箱填报"},
                ),
                call("PATCH", TABLE + "/forms/vew", {"shared": False}),
            ],
        )
        field_calls = call_api.call_args_list[4:]
        self.assertEqual(
            [entry.args[1].rsplit("/", 1)[-1] for entry in field_calls],
            ["fld0", "fld5", "fld1", "fld2", "fld3", "fld4"],
        )
        self.assertEqual(
            [entry.args[2]["visible"] for entry in field_calls],
            [False, False, True, True, True, True],
        )

    def test_document_requests_canonical_url_and_uses_plain_text_blocks(self):
        os.environ["FEISHU_DOC_FOLDER_TOKEN"] = "folder"
        path = "/docx/v1/documents"
        url = "https://example.feishu.cn/docx/doc"
        call_api = self.enterContext(
            patch.object(
                self.api,
                "_call",
                side_effect=[
                    {"document": {"document_id": "doc"}},
                    {},
                    {"metas": [{"url": url}]},
                ],
            )
        )
        self.assertEqual(self.api.doc("文档", "第一段\n# 第二段"), url)
        self.assertEqual(
            call_api.call_args_list,
            [
                call("POST", path, {"title": "文档", "folder_token": "folder"}),
                call(
                    "POST",
                    path + "/doc/blocks/doc/children",
                    {
                        "index": 0,
                        "children": [
                            {
                                "block_type": 2,
                                "text": {"elements": [{"text_run": {"content": text}}]},
                            }
                            for text in ("第一段", "# 第二段")
                        ],
                    },
                ),
                call(
                    "POST",
                    "/drive/v1/metas/batch_query",
                    {
                        "request_docs": [{"doc_token": "doc", "doc_type": "docx"}],
                        "with_url": True,
                    },
                ),
            ],
        )


if __name__ == "__main__":
    unittest.main()


def test_reading_link_only_written_for_url_field():
    with patch.dict(os.environ, ENV, clear=True):
        api = Feishu()
    api._table_ids = {'表': 'tbl'}
    for kind in (None, 1, 15):
        fields = [] if kind is None else [{'field_name': '阅读链接', 'type': kind}]
        with patch.object(api, '_call', side_effect=[{'items': fields}, {}]) as request:
            api.write('表', [{'编号': 'a', '阅读链接': {'text': '查看原文', 'link': 'https://news.com/'}}])
            values = request.call_args_list[1].args[2]['records'][0]['fields']
            assert ('阅读链接' in values) == (kind == 15)


def test_setup_accepts_url_field():
    with patch.dict(os.environ, ENV, clear=True):
        api = Feishu()
    with patch.object(api, '_call', side_effect=[{'items': []}, {'table_id': 'tbl'}]), patch('hm.feishu.time.sleep'):
        api.setup({'表': {'编号': 1, '阅读链接': 15}})


def test_media_upload_only_discloses_code():
    from hm.feishu import MediaUploadError
    import pytest
    with patch.dict(os.environ, ENV, clear=True):
        api = Feishu()
        api._expires = float("inf")
        api._media_node = "base"
        with patch("hm.feishu.urlopen", return_value=io.BytesIO(b'{"code":0,"data":{"file_token":"ok"}}')) as request:
            assert api.upload_illustration(b"test") == "ok"
            payload = request.call_args.args[0].data
            assert b'bitable_image' in payload and b'base' in payload
        with patch("hm.feishu.urlopen", side_effect=HTTPError("",403,"",{},io.BytesIO(b'{"code":99991672,"msg":"private"}'))):
            with pytest.raises(MediaUploadError, match="99991672") as caught:
                api.upload_illustration(b"test")
            assert "private" not in str(caught.value)


def test_resolve_canonical_media_target():
    from hm.feishu import MediaUploadError
    with patch.dict(os.environ, ENV, clear=True):
        api = Feishu()
        with patch.object(api, "_call", return_value={"app":{"app_token":"canonical"}}), patch.object(api, "_upload_to_base", return_value="token") as upload:
            assert api.upload_illustration(b"image") == "token"
            upload.assert_called_once_with(b"image", "canonical")
        api = Feishu()
        with patch.object(api, "_call", side_effect=[{}, {"node":{"obj_type":"bitable","obj_token":"object"}}]), patch.object(api, "_upload_to_base", side_effect=[MediaUploadError("业务码 1061044"), "ok"]) as upload:
            assert api.upload_illustration(b"image") == "ok"
            assert upload.call_args_list == [call(b"image","base"),call(b"image","object")]


def test_feishu_score_strings_can_be_written_as_numbers():
    with patch.dict(os.environ, ENV, clear=True):
        api = Feishu()
        api._table_ids = {"table":"id"}
        with patch.object(api, "_fields", return_value={k:{"type":2} for k in ("H","总分")}), patch.object(api, "_pages", return_value=[{"record_id":"rid","fields":{"H":"0","总分":"8.0","正文":"8.0"}}]):
            assert api.read("table") == [{"_rid":"rid","H":0,"总分":8,"正文":"8.0"}]

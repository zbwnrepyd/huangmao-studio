"""飞书多维表格与云文档适配层。"""

import json
import os
import re
import time
from itertools import batched
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request, urlopen, build_opener, HTTPRedirectHandler


class FeishuError(RuntimeError):
    """飞书配置、接口或数据结构错误。"""


class MediaUploadError(FeishuError):
    """未得到可引用的附件令牌。"""


class _NoMediaRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Feishu:
    _api = "https://open.feishu.cn/open-apis"
    _batch_size = 100

    def __init__(self):
        names = ("FEISHU_APP_ID", "FEISHU_APP_SECRET", "FEISHU_APP_TOKEN")
        values = [os.environ.get(name, "").strip() for name in names]
        missing = [name for name, value in zip(names, values) if not value]
        if missing:
            raise FeishuError("缺少飞书配置 " + "、".join(missing))
        self._app_id, self._secret, app_token = values
        self._base_token = app_token
        self._media_node = None
        self._tables_path = f"/bitable/v1/apps/{quote(app_token, safe='')}/tables"
        self._token = ""
        self._expires = 0.0
        self._table_ids = None
        self._read_schemas = {}

    def _request(self, method, path, body=None, *, query=None, token=None):
        url = self._api + path
        if query:
            url += "?" + urlencode(query)
        headers = {}
        payload = None
        if body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
            payload = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        if token:
            headers["Authorization"] = "Bearer " + token
        try:
            with urlopen(
                Request(url, data=payload, headers=headers, method=method), timeout=30
            ) as response:
                result = json.load(response)
        except HTTPError as exc:
            with exc:
                log_id = exc.headers.get("X-Tt-Logid", "")
                try:
                    code = json.load(exc).get("code")
                except (ValueError, AttributeError):
                    code = None
            raise FeishuError(
                f"飞书接口 {method} {path.split('/')[-1]} HTTP {exc.code}"
                f"（业务码 {code}，日志 ID {log_id or '无'}）"
            ) from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise FeishuError(
                f"飞书接口 {method} {path.split('/')[-1]} 请求或响应异常"
            ) from None
        if not isinstance(result, dict) or result.get("code") != 0:
            code = result.get("code") if isinstance(result, dict) else None
            raise FeishuError(f"飞书接口 {method} {path.split('/')[-1]} 业务码 {code}")
        return result

    def _authenticate(self):
        now = time.monotonic()
        if now >= self._expires:
            auth = self._request(
                "POST",
                "/auth/v3/tenant_access_token/internal",
                {"app_id": self._app_id, "app_secret": self._secret},
            )
            self._token = auth["tenant_access_token"]
            self._expires = now + max(0, auth["expire"] - 60)

    def _call(self, method, path, body=None, *, query=None):
        self._authenticate()
        return (
            self._request(method, path, body, query=query, token=self._token).get(
                "data"
            )
            or {}
        )

    def _pages(self, path, *, page_size=100):
        query = {"page_size": page_size}
        seen = set()
        while True:
            data = self._call("GET", path, query=query)
            yield from data.get("items") or []
            if not data.get("has_more"):
                return
            token = data.get("page_token")
            if not token or token in seen:
                raise FeishuError("飞书分页标记缺失或重复")
            seen.add(token)
            query = {**query, "page_token": token}

    def tables(self) -> dict[str, str]:
        """只读列出数据表。"""
        result = {}
        for table in self._pages(self._tables_path):
            name = table["name"]
            if name in result:
                raise FeishuError(f"飞书存在重名数据表「{name}」")
            result[name] = table["table_id"]
        # 旧工作区、迁移中途和新版工作区都映射到同一组逻辑名称。
        from .layout import LEGACY_NAMES
        for old, new in LEGACY_NAMES.items():
            if old in result:
                if new in result:
                    raise FeishuError("新旧表并存，无法确定写入目标")
                result[new] = result.pop(old)
        # 可选地将物理表绑定到稳定标识，防止同名替换或重命名后分流。
        if configured := os.environ.get("HM_TABLE_IDS"):
            from .workspace import manifest, TABLE
            from .layout import ACTIVE
            keys = {k: ACTIVE[v[0]] for k, v in manifest()["datasets"].items()}
            keys["catalog"] = TABLE
            try:
                bindings = json.loads(configured)
                if isinstance(bindings, dict):
                    bindings.pop("companies", None)  # 兼容已移除的历史绑定
                if (not isinstance(bindings, dict) or not bindings.keys() <= keys.keys()
                        or any(not isinstance(v, str) or not v for v in bindings.values())
                        or len(set(bindings.values())) != len(bindings)):
                    raise ValueError
            except (ValueError, TypeError):
                raise FeishuError("HM_TABLE_IDS 需为已登记的数据集与表 ID 的一对一映射") from None
            current = {v: k for k, v in result.items()}
            for key, table_id in bindings.items():
                name = keys[key]
                if key == "topics" and current.get(table_id) in {"02 创作中心", "98 待核验 · 创作中心"}:
                    raise FeishuError("旧创作中心仍绑定 topics，请在拆表前更新绑定")
                if (table_id not in current or result.get(name, table_id) != table_id
                        or (current[table_id] != name and current[table_id] in keys.values())):
                    raise FeishuError("已绑定数据表缺失或名称冲突，请核对表标识")
                del result[current[table_id]]
                result[name] = table_id
        self._table_ids = result
        return result.copy()

    def _table_path(self, table):
        if self._table_ids is None or table not in self._table_ids:
            self.tables()
        if table not in self._table_ids:
            raise FeishuError(f"飞书缺少数据表「{table}」，请先初始化")
        return self._tables_path + "/" + quote(self._table_ids[table], safe="")

    def _fields(self, table_path):
        return {row["field_name"]: row for row in self._pages(table_path + "/fields")}

    def setup(self, schema: dict[str, dict[str, int]], *, primary="编号") -> None:
        """补建数据表及缺少的字段，保留现有结构和数据。"""
        for table, desired in schema.items():
            if desired.get(primary) != 1 or not set(desired.values()) <= {1, 2, 7, 15, 17}:
                raise FeishuError(f"「{table}」的字段定义无效，主字段须为文本「{primary}」")
        existing = self.tables()
        for table, desired in schema.items():
            if table not in existing:
                time.sleep(0.25)
                definitions = [{"field_name": primary, "type": 1}]
                definitions.extend(
                    {"field_name": name, "type": kind}
                    for name, kind in desired.items()
                    if name != primary
                )
                created = self._call(
                    "POST",
                    self._tables_path,
                    {"table": {"name": table, "fields": definitions}},
                )
                self._table_ids[table] = created["table_id"]
                continue

            path = self._table_path(table)
            fields = self._fields(path)
            if not fields.get(primary, {}).get("is_primary"):
                raise FeishuError(
                    f"「{table}」的主字段须为文本「{primary}」，请在飞书中核对"
                )
            for name, field in fields.items():
                if name in desired and desired[name] != field["type"]:
                    raise FeishuError(
                        f"「{table}」的「{name}」字段类型不符，请在飞书中核对"
                    )
            for name, kind in desired.items():
                if name not in fields:
                    self._call(
                        "POST", path + "/fields", {"field_name": name, "type": kind}
                    )

    def read(self, table: str) -> list[dict]:
        path = self._table_path(table)
        fields = self._fields(path)
        self._read_schemas[path] = fields
        return [self._record(record, fields) for record in self._pages(path + "/records", page_size=500)]

    @staticmethod
    def _record(record, fields):
        row = {}
        for name, value in (record.get("fields") or {}).items():
            if value is None:
                continue
            if fields.get(name, {}).get("type") == 1 and isinstance(value, list):
                value = "".join(part.get("text", "") for part in value)
            if name in {"H", "K", "R", "总分"} and fields.get(name, {}).get("type") == 2 and isinstance(value, str):
                try:
                    number = float(value)
                    if -1e12 < number < 1e12:
                        value = int(number) if number.is_integer() else number
                except ValueError:
                    pass
            row[name] = value
        row["_rid"] = record["record_id"]
        return row

    def read_one(self, table, rid):
        path = self._table_path(table)
        # 同一采集进程复用本表的读取格式。写入仍实时检查表头。
        fields = self._read_schemas.get(path) or self._fields(path)
        data = self._call("GET", path + "/records/" + quote(rid, safe=""))
        record = data.get("record")
        if not isinstance(record, dict) or record.get("record_id") != rid:
            raise FeishuError("飞书单条记录回读不符")
        return self._record(record, fields)

    def write(self, table: str, rows: list[dict]) -> None:
        if not rows:
            return
        path = self._table_path(table)
        fields = self._fields(path)
        changes = {"batch_update": [], "batch_create": []}
        for row in rows:
            values = {
                name: value
                for name, value in row.items()
                if not name.startswith("_")
                and fields.get(name, {}).get("type") != 17
                and (name not in {"信源分类", "主要价值", "信源简介", "评测类型", "经典案例", "推荐理由"} or name in fields)
                and (name != "阅读链接" or fields.get(name, {}).get("type") == 15)
            }
            if not values:
                continue
            record = {"fields": values}
            if row.get("_rid"):
                record["record_id"] = row["_rid"]
                changes["batch_update"].append(record)
            else:
                changes["batch_create"].append(record)
        for action, records in changes.items():
            for batch in batched(records, self._batch_size):
                self._call("POST", f"{path}/records/{action}", {"records": list(batch)})

    def form(self, table="人工收件箱", name="人工收件箱填报") -> str:
        """创建或配置人工收件箱表单，关闭分享并返回视图 ID。"""
        path = self._table_path(table)
        fields = self._fields(path)
        shown = ("原始链接", "附件", "备注") if name == "丢一条灵感" else ("原始链接", "备注", "附件", "评测")
        required = {*shown, "编号", "状态"}
        if missing := required - fields.keys():
            raise FeishuError("人工收件箱缺少字段 " + "、".join(sorted(missing)))
        views_path = path + "/views"
        view = next(
            (
                item
                for item in self._pages(views_path)
                if item["view_type"] == "form" and item["view_name"] == name
            ),
            None,
        )
        if view is None:
            view = self._call(
                "POST", views_path, {"view_name": name, "view_type": "form"}
            )["view"]
        view_id = view["view_id"]
        form_path = f"{path}/forms/{view_id}"
        self._call("PATCH", form_path, {"shared": False})
        for field, definition in fields.items():
            if field not in shown and definition["type"] in {1, 2, 7, 15, 17}:
                self._call(
                    "PATCH",
                    f"{form_path}/fields/{definition['field_id']}",
                    {"visible": False},
                )
        previous = ""
        for field in shown:
            field_id = fields[field]["field_id"]
            self._call(
                "PATCH",
                f"{form_path}/fields/{field_id}",
                {"visible": True, **({"pre_field_id": previous} if previous else {})},
            )
            previous = field_id
        return view_id

    def doc(self, title: str, body: str) -> str:
        """创建纯文本文档并返回需经飞书授权才能打开的链接。"""
        origin = os.environ.get("FEISHU_DOC_ORIGIN", "").rstrip("/")
        if origin:
            parsed = urlsplit(origin)
            if (
                parsed.scheme != "https"
                or not parsed.netloc.endswith(".feishu.cn")
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.username
            ):
                raise FeishuError("FEISHU_DOC_ORIGIN 须为 https://企业域名.feishu.cn")
        data = {"title": title}
        if folder := os.environ.get("FEISHU_DOC_FOLDER_TOKEN", "").strip():
            data["folder_token"] = folder
        path = "/docx/v1/documents"
        document = self._call("POST", path, data)["document"]
        document_id = document["document_id"]
        chunks = (
            line[start : start + 1000]
            for line in (body.split("\n") if body else [])
            for start in range(0, max(1, len(line)), 1000)
        )
        try:
            index = 0
            for batch in batched(chunks, 50):
                if index:
                    time.sleep(0.35)
                blocks = [
                    {
                        "block_type": 2,
                        "text": {
                            "elements": [{"text_run": {"content": chunk}}]
                            if chunk
                            else []
                        },
                    }
                    for chunk in batch
                ]
                self._call(
                    "POST",
                    f"{path}/{document_id}/blocks/{document_id}/children",
                    {"index": index, "children": blocks},
                )
                index += len(blocks)
            if origin:
                return f"{origin}/docx/{document_id}"
            metadata = self._call(
                "POST",
                "/drive/v1/metas/batch_query",
                {
                    "request_docs": [{"doc_token": document_id, "doc_type": "docx"}],
                    "with_url": True,
                },
            )
            if metadata.get("metas") and metadata["metas"][0].get("url"):
                return metadata["metas"][0]["url"]
            raise FeishuError("飞书未返回文档链接")
        except FeishuError as exc:
            raise FeishuError(
                f"已创建飞书文档 {document_id}，后续步骤失败。{exc}"
            ) from None

    def download_illustration(self, file_token):
        """只取成稿附件。拒绝跳转，以免向外站转发应用凭据。"""
        if not isinstance(file_token, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,256}", file_token):
            raise FeishuError("成稿插图标识无效")
        self._authenticate()
        req = Request(self._api + "/drive/v1/medias/" + file_token + "/download",
                      headers={"Authorization": "Bearer " + self._token})
        limit = 20 * 1024**2
        try:
            with build_opener(_NoMediaRedirect).open(req, timeout=60) as response:
                content = response.read(limit + 1)
        except HTTPError as exc:
            exc.close()
            raise FeishuError(f"飞书插图下载失败（HTTP {exc.code}），请检查附件和权限") from None
        except (OSError, ValueError):
            raise FeishuError("飞书插图下载中断，请重试") from None
        if not content or len(content) > limit:
            raise FeishuError("插图为空或超过 20 MB")
        return content

    def upload_illustration(self, content):
        """将主编已审插图上传到当前多维表格，不开放外链。"""
        if not self._media_node:
            try:
                meta = self._call("GET", self._tables_path.rsplit("/", 1)[0])
                node = meta.get("app", {}).get("app_token")
            except FeishuError:
                node = None
            self._media_node = node or self._base_token
        try:
            return self._upload_to_base(content, self._media_node)
        except MediaUploadError as exc:
            if "业务码 1061044" not in str(exc) or self._media_node != self._base_token:
                raise
            # 部分知识库链接可直接读表，云盘上传要求同一节点的多维表格对象标识。
            try:
                result = self._call("GET", "/wiki/v2/spaces/get_node", query={"token": self._base_token})
            except FeishuError:
                raise exc from None
            node = result.get("node", {})
            target = node.get("obj_token")
            if node.get("obj_type") != "bitable" or not target or target == self._base_token:
                raise
            self._media_node = target
            return self._upload_to_base(content, target)

    def _upload_to_base(self, content, node):
        import secrets
        boundary = secrets.token_hex(16)
        ext = "png" if content.startswith(b"\x89PNG") else "webp" if content.startswith(b"RIFF") else "jpeg"
        filename = "illustration." + ext
        parts = []
        for key, value in {"file_name":filename, "parent_type":"bitable_image",
                           "parent_node":node, "size":len(content)}.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        parts.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\nContent-Type: image/{ext}\r\n\r\n'.encode(),
                      content, f"\r\n--{boundary}--\r\n".encode()])
        if time.monotonic() >= self._expires:
            self.tables()
        headers = {"Authorization": "Bearer " + self._token, "Content-Type":"multipart/form-data; boundary=" + boundary}
        req = Request(self._api + "/drive/v1/medias/upload_all", data=b"".join(parts), headers=headers, method="POST")
        try:
            with urlopen(req, timeout=60) as response:
                result = json.load(response)
        except HTTPError as exc:
            with exc:
                try:
                    code = json.load(exc).get("code")
                except (ValueError, AttributeError):
                    code = None
            raise MediaUploadError(f"素材上传 HTTP {exc.code} 业务码 {code if type(code) is int else 0}") from None
        except (OSError, ValueError):
            raise MediaUploadError("素材上传响应异常") from None
        code = result.get("code") if isinstance(result, dict) else None
        if code == 0 and isinstance(result.get("data"), dict):
            token = result["data"].get("file_token")
            if isinstance(token, str) and token:
                return token
        raise MediaUploadError(f"素材上传失败 业务码 {code if type(code) is int else 0}")


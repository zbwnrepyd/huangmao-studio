"""Read a Feishu document on demand and keep a local working copy."""

import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from .feishu import FeishuError


def _document_id(url):
    try:
        link = urlsplit(url)
        host = link.hostname or ""
        valid = (
            link.scheme == "https"
            and (host == "feishu.cn" or host.endswith(".feishu.cn"))
            and link.username is None
            and link.port is None
        )
        match = re.fullmatch(r"/docx/([a-zA-Z0-9]+)/?", link.path)
        if valid and match:
            return match[1]
    except ValueError:
        pass
    raise ValueError("请提供飞书新版文档的 HTTPS 链接（路径为 /docx/文档编号）")


def _metadata(api, path):
    data = api._call("GET", path)
    document = data.get("document") if isinstance(data, dict) else None
    if not isinstance(document, dict):
        raise FeishuError("飞书未返回文档基本信息")
    title, revision = document.get("title"), document.get("revision_id")
    if (
        not isinstance(title, str)
        or not title.strip()
        or type(revision) is not int
        or revision < 1
    ):
        raise FeishuError("飞书未返回有效的文档标题或版本")
    return title, revision


def read(api, url):
    document_id = _document_id(url)
    path = f"/docx/v1/documents/{document_id}"
    try:
        title, revision = _metadata(api, path)
        data = api._call("GET", path + "/raw_content")
        if _metadata(api, path) != (title, revision):
            raise FeishuError("读取期间飞书文档已更新，请重试")
    except FeishuError as exc:
        message = str(exc).replace(f"GET {document_id} ", "GET [文档编号] ")
        raise FeishuError(message) from None

    body = data.get("content") if isinstance(data, dict) else None
    if isinstance(body, str):
        first_line, _, remaining = body.partition("\n")
        if first_line.removesuffix("\r") == title:
            body = remaining
    if not isinstance(body, str) or not body.strip():
        raise FeishuError("飞书未返回有效的文档正文")
    return {"标题": title, "正文": body, "版本": str(revision)}


def apply(work, snapshot):
    """Use the document as the source of title, body and any sources section."""
    body = snapshot["正文"]
    sections = list(re.finditer(r"(?m)^[ \t]*(?:#{1,6}[ \t]+)?资料来源[ \t]*\r?$", body))
    updated = {**work, "标题": snapshot["标题"], "正文": body}
    if sections:
        heading = sections[-1]
        updated["正文"] = body[:heading.start()].removesuffix("\n").removesuffix("\r")
        updated["出处"] = body[heading.end():].strip()
    return updated


def save(root, key, snapshot):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", key):
        raise ValueError("作品编号包含非法字符")
    folder = Path(root) / "云端定稿"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            prefix=f"{key}-",
            suffix=".md",
            dir=folder,
            delete=False,
        ) as file:
            path = Path(file.name)
            file.write(f'# {snapshot["标题"]}\n\n{snapshot["正文"]}')
    except BaseException:
        if path is not None:
            path.unlink(missing_ok=True)
        raise
    return path

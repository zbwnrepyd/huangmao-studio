"""公众号本地预览：独立、无外部资源的 HTML 与 Markdown。"""

import base64
import html
import json
from pathlib import Path

from .local_pages import _asset_index, _asset_png


def _text(value):
    return (isinstance(value, str) and bool(value.strip())
            and not any(ord(c) < 32 and c not in "\n\r\t" for c in value))


def _validate(data):
    if (not isinstance(data, dict) or set(data) != {"标题", "章节"}
            or not _text(data["标题"]) or not isinstance(data["章节"], list)
            or not data["章节"]):
        raise ValueError("请提供非空标题和至少一个章节")
    for section in data["章节"]:
        if (not isinstance(section, dict) or not {"title", "body"} <= set(section)
                or set(section) - {"title", "body", "素材序号"}
                or not all(_text(section[k]) for k in ("title", "body"))):
            raise ValueError("每节必须包含非空 title 和 body")
        if "素材序号" in section:
            _asset_index(section["素材序号"])


def build(folder, data, *, research_id=None):
    _validate(data)
    folder = Path(folder)
    if folder.is_symlink() or (folder.exists() and (not folder.is_dir() or any(folder.iterdir()))):
        raise ValueError("输出目录必须不存在或为空目录")
    assets = {s["素材序号"]: _asset_png(research_id, s["素材序号"])
              for s in data["章节"] if "素材序号" in s}
    folder.mkdir(parents=True, exist_ok=True)
    esc = html.escape
    sections = "\n".join(
        f'<section><h2>{esc(s["title"])}</h2>'
        + (f'<img alt="" src="data:image/png;base64,{base64.b64encode(assets[s["素材序号"]]).decode()}">' if "素材序号" in s else "")
        + f'<p>{esc(s["body"])}</p></section>'
        for s in data["章节"])
    page = '''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>''' + esc(data["标题"]) + '''</title><style>
body{margin:0;background:#f6f6f3;color:#222;font:18px/1.8 system-ui,sans-serif}
main{max-width:740px;margin:32px auto;padding:36px;background:#fff;overflow-wrap:anywhere}
h1{font-size:2em;line-height:1.35}h2{margin-top:2em;font-size:1.35em}p{white-space:pre-wrap}
@media(max-width:600px){main{margin:0;padding:24px}}
</style></head><body><main><h1>''' + esc(data["标题"]) + "</h1>\n" + sections + "\n</main></body></html>\n"
    if assets:
        page = page.replace("default-src 'none'; style-src", "default-src 'none'; img-src data:; style-src")
        page = page.replace("h1{font-size", "img{max-width:100%;height:auto}h1{font-size")
    markdown = "# " + data["标题"] + "\n\n" + "\n\n".join(
        "## " + s["title"] + "\n\n" + (f'![](素材-{s["素材序号"]}.png)\n\n' if "素材序号" in s else "") + s["body"] for s in data["章节"]) + "\n"
    for index, image in assets.items():
        (folder / f"素材-{index}.png").write_bytes(image)
    (folder / "article.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    (folder / "正文.md").write_text(markdown, encoding="utf8")
    (folder / "index.html").write_text(page, encoding="utf8")


def revise(source, folder, number, section, *, research_id=None):
    source = Path(source)
    path = source / "article.json"
    if source.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("原预览数据不存在或无效")
    try:
        data = json.loads(path.read_text(encoding="utf8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("原预览数据无效") from exc
    _validate(data)
    if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= len(data["章节"]):
        raise ValueError("章节编号超出范围")
    data["章节"][number - 1] = section
    build(folder, data, research_id=research_id)

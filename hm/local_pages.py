"""本地图文预览：输出独立图片、数据和可离线浏览的目录页。"""

import html
import io
import re
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

from .cards import INK, W, H, fit, font, lines_at


def _validate(pages):
    if not isinstance(pages, list) or not pages:
        raise ValueError("请提供至少一页内容")
    for page in pages:
        if not isinstance(page, dict) or not {"title", "body"} <= set(page) or set(page) - {"title", "body", "素材序号"}:
            raise ValueError("每页必须包含 title 和 body，可选素材序号")
        for value in (page["title"], page["body"]):
            if (not isinstance(value, str) or not value.strip()
                    or any(ord(c) < 32 and c != "\n" for c in value)):
                raise ValueError("标题和正文必须是非空字符串，且不能包含控制字符")


        if "素材序号" in page:
            _asset_index(page["素材序号"])


def _asset_index(index):
    if isinstance(index, bool) or not isinstance(index, int) or index < 1:
        raise ValueError("素材序号必须是从 1 开始的整数")


def _asset_png(research_id, index):
    _asset_index(index)
    if not isinstance(research_id, str) or not research_id.strip():
        raise ValueError("使用素材时必须提供研究编号")
    from .research import asset_path
    try:
        path = asset_path(research_id, index)
        with Image.open(path) as source:
            source.load()
            image = ImageOps.exif_transpose(source).convert("RGBA")
            clean = Image.new("RGBA", image.size)
            clean.paste(image)
            output = io.BytesIO()
            clean.save(output, format="PNG")
            return output.getvalue()
    except (OSError, ValueError, TypeError) as exc:
        raise ValueError("素材不存在、未授权或无法读取") from None


def _target(folder):
    folder = Path(folder)
    if folder.is_symlink() or (folder.exists() and (not folder.is_dir() or any(folder.iterdir()))):
        raise ValueError("输出目录必须不存在或为空目录")
    return folder


def _validate_identity(brand, column):
    if any(not isinstance(v, str) or not v.strip() or any(ord(c) < 32 for c in v)
           for v in (brand, column)):
        raise ValueError("品牌和栏目必须是非空单行文本")


def _label_font(draw, text, size, width):
    for n in range(size, 11, -1):
        candidate = font(n, True)
        if draw.textlength(text, font=candidate) <= width:
            return candidate
    raise ValueError("品牌或栏目名称过长，请缩短后重试")


def _render(page, number, total, brand="黄毛 Benchmark", column="评测拆解", image=None):
    im = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(im)
    draw.rectangle((0, 0, W, 15), fill="#f9dc35")
    draw.text((76, 55), brand, font=_label_font(draw, brand, 29, 750), fill=INK)
    draw.text((1004, 55), f"{number:02d} / {total:02d}", font=font(24, True), fill=INK, anchor="ra")
    draw.line((76, 112, 1004, 112), fill="#dededb", width=2)
    cover = number == 1
    label_font = _label_font(draw, column, 25, 890)
    label_width = max(140, int(draw.textlength(column, font=label_font)) + 36)
    draw.rounded_rectangle((76, 175, 76 + label_width, 232), radius=8, fill="#f9dc35")
    draw.text((94, 184), column, font=label_font, fill=INK)
    title_y = 285 if cover else 265
    title_height = 390 if cover else 275
    body_y = 735 if cover else 565
    body_height = 475 if cover else 630
    if image is not None:
        with Image.open(io.BytesIO(image)) as source:
            source.thumbnail((928, 360), Image.Resampling.LANCZOS)
            im.paste(source, (76 + (928 - source.width) // 2, body_y), source)
        body_y += 390
        body_height -= 390
    for text, y, height, maximum, minimum, bold in (
        (page["title"], title_y, title_height, 92 if cover else 68, 38, True),
        (page["body"], body_y, body_height, 50, 29, False),
    ):
        # 表格型正文里，连续全角空格分开的数据靠右对齐。普通文字仍按段落排。
        rows = []
        for line in text.splitlines() if not bold else ():
            parts = re.split(r"　{2,}", line)
            if len(parts) != 2 or not all(parts) or not any(c.isdigit() for c in parts[1]):
                break
            rows.append(parts)
        if len(rows) >= 2:
            note = "\n".join(text.splitlines()[len(rows):]).strip()
            table_font = font(43, True)
            if any(draw.textlength(a + b, font=table_font) > 855 for a, b in rows):
                raise ValueError("表格过宽，请缩短后重试")
            for i, (name, value) in enumerate(rows):
                top = y + i * 90
                if top + 90 > y + height:
                    raise ValueError("表格过长，请拆页")
                if i % 2 == 0:
                    draw.rectangle((76, top, 1004, top + 89), fill="#f7f7f4")
                draw.text((98, top + 40), name, font=table_font, anchor="lm", fill=INK)
                draw.text((982, top + 40), value, font=table_font, anchor="rm", fill=INK)
                draw.line((76, top + 89, 1004, top + 89), fill="#dededb", width=2)
            if not note:
                continue
            offset = len(rows) * 90 + 48
            text, y, height, maximum = note, y + offset, height - offset, 40
        f, lines, step = fit(draw, text, 920, height, maximum, minimum, bold, 1.45)
        # fit 按行高测量；再检查实际文字范围，避免字形溢出。
        for i, line in enumerate(lines):
            if line:
                box = draw.textbbox((76, y + i * step), line, font=f)
                if box[0] < 68 or box[2] > 1012 or box[1] < y or box[3] > y + height:
                    raise ValueError("文字过长，请缩短后重试")
        lines_at(draw, (76, y), lines, f, step)
    draw.line((76, 1280, 1004, 1280), fill="#dededb", width=2)
    footer = ("黄毛 BENCHMARK" if brand == "黄毛 Benchmark" else brand) + "  ·  本地预览"
    draw.text((76, 1310), footer, font=_label_font(draw, footer, 24, 928), fill="#64655f")
    output = io.BytesIO()
    im.save(output, format="PNG")
    return output.getvalue()


_LIGHTBOX_SCRIPT = 'const box=document.getElementById("lightbox"), links=[...document.querySelectorAll(".grid a")]; let current=0;\nfunction show(i){current=(i+links.length)%links.length;const img=box.querySelector("img");img.src=links[current].href;img.alt=links[current].querySelector("img").alt;document.getElementById("counter").textContent=(current+1)+" / "+links.length;}\nlinks.forEach((a,i)=>a.addEventListener("click",e=>{e.preventDefault();show(i);box.showModal()}));\ndocument.getElementById("close").onclick=()=>box.close();document.getElementById("prev").onclick=()=>show(current-1);document.getElementById("next").onclick=()=>show(current+1);\nbox.addEventListener("keydown",e=>{if(e.key==="ArrowLeft")show(current-1);if(e.key==="ArrowRight")show(current+1)});\n'

def _index(pages, brand="黄毛 Benchmark", column="评测拆解"):
    label = html.escape(brand + " · " + column, quote=True)
    cards = []
    for number, page in enumerate(pages, 1):
        name = f"{number:02d}.png"
        title = html.escape(page["title"], quote=True)
        cards.append(f'<a href="{name}"><img src="{name}" alt="第 {number} 页：{title}"><span>第 {number} 页 · {title}</span></a>')
    return '''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>''' + label + ''' · 图文预览</title><style>
*{box-sizing:border-box}body{margin:0;background:#f6f6f3;color:#191a17;font:16px system-ui,sans-serif}
main{max-width:1200px;margin:auto;padding:32px 24px 64px}h1{font-size:28px;margin:0 0 8px}p{color:#62645d;margin:0 0 28px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:24px}a{color:inherit;text-decoration:none;min-width:0}
img{width:100%;display:block;background:white;border:1px solid #dededb;box-shadow:0 4px 18px #0000000a}a:hover img,a:focus img{outline:3px solid #e3bd00}
span{display:block;padding:12px 2px;overflow-wrap:anywhere;font-weight:600}
</style></head><body><main><h1>''' + label + ''' · 图文预览</h1><p>点击图片放大，可用方向键翻页</p><p><a href="/?key=home">← 返回主编台</a></p><div class="grid">''' + "\n".join(cards) + '''</div></main><dialog id="lightbox" aria-label="图片预览"><button id="close" type="button">关闭</button><button id="prev" type="button">上一页</button><button id="next" type="button">下一页</button><p id="counter"></p><img alt=""></dialog><style>#lightbox{max-width:95vw;max-height:95vh;border:0}#lightbox::backdrop{background:#000b}#lightbox img{width:auto;max-width:90vw;max-height:78vh;margin:auto}#lightbox button{min-height:44px;margin:4px}</style><script>''' + _LIGHTBOX_SCRIPT + '''</script></body></html>\n'''


def _write(folder, pages, images, brand, column):
    folder.mkdir(parents=True, exist_ok=True)
    for number, image in enumerate(images, 1):
        (folder / f"{number:02d}.png").write_bytes(image)
    (folder / "pages.json").write_text(json.dumps(pages, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "index.html").write_text(_index(pages, brand, column), encoding="utf-8")


def build(folder: Path, pages: list[dict], *, brand="黄毛 Benchmark", column="评测拆解", research_id=None) -> None:
    _validate(pages)
    _validate_identity(brand, column)
    folder = _target(folder)
    images = [_render(page, i, len(pages), brand, column,
                      _asset_png(research_id, page["素材序号"]) if "素材序号" in page else None)
              for i, page in enumerate(pages, 1)]
    _write(folder, pages, images, brand, column)


def revise(source: Path, folder: Path, number: int, page: dict, *, brand="黄毛 Benchmark", column="评测拆解", research_id=None) -> None:
    _validate_identity(brand, column)
    source, folder = Path(source), _target(folder)
    if source.is_symlink() or not source.is_dir():
        raise ValueError("原预览目录不存在或无效")
    origin, dest = source.resolve(), folder.resolve()
    if origin == dest or origin in dest.parents or dest in origin.parents:
        raise ValueError("新旧预览目录不能互相包含")
    data_path = source / "pages.json"
    if data_path.is_symlink() or not data_path.is_file():
        raise ValueError("原预览数据不存在或无效")
    try:
        pages = json.loads(data_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("原预览数据无效") from exc
    _validate(pages)
    if isinstance(number, bool) or not isinstance(number, int) or not 1 <= number <= len(pages):
        raise ValueError("页码超出范围")
    _validate([page])
    images = []
    for i in range(1, len(pages) + 1):
        path = source / f"{i:02d}.png"
        if path.is_symlink() or not path.is_file():
            raise ValueError("原预览图片不存在或无效")
        images.append(path.read_bytes())
    pages[number - 1] = page
    images[number - 1] = _render(page, number, len(pages), brand, column,
                                 _asset_png(research_id, page["素材序号"]) if "素材序号" in page else None)
    _write(folder, pages, images, brand, column)

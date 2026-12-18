from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1440
INK = "#191a17"
PAPER = "#f6f2e7"
YELLOW = "#f9dc35"
QUESTIONS = ["测什么", "谁测的", "和谁比", "现实里等于什么", "可信吗"]


def font(size, bold=False):
    names = (
        [
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/STHeiti Medium.ttc",
        ]
        if bold
        else [
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/STHeiti Medium.ttc",
        ]
    )
    for name in names:
        if Path(name).exists():
            return ImageFont.truetype(name, size, index=2 if "Noto" in name else 0)
    raise RuntimeError("未找到 Noto CJK 或系统中文字体")


def wrap(draw, text, f, width):
    lines = []
    for paragraph in text.split("\n"):
        line = ""
        for char in paragraph:
            candidate = line + char
            if line and draw.textlength(candidate, font=f) > width:
                if char in "，。！？、：；）】”》,.!?%" and len(line) > 1:
                    lines.append(line[:-1].rstrip())
                    line = line[-1] + char
                else:
                    lines.append(line.rstrip())
                    line = char.lstrip()
            else:
                line = candidate
        lines.append(line.rstrip())
    return lines


def fit(draw, text, width, height, max_size, min_size, bold=False, spacing=1.55):
    for size in range(max_size, min_size - 1, -2):
        f = font(size, bold)
        lines = wrap(draw, text, f, width)
        step = int(size * spacing)
        if len(lines) * step <= height:
            return f, lines, step
    raise ValueError("文字过长，请缩短后重试")


def lines_at(draw, xy, lines, f, step, fill=INK):
    x, y = xy
    for line in lines:
        draw.text((x, y), line, font=f, fill=fill, stroke_width=0)
        y += step


def render(
    title: str,
    benchmark: str,
    answers: list[str],
    out: Path,
    demo: bool = False,
    preview: bool = False,
) -> list[Path]:
    if (
        not isinstance(title, str)
        or not title.strip()
        or not isinstance(benchmark, str)
        or not benchmark.strip()
    ):
        raise ValueError("标题和 Benchmark 不能为空")
    if (
        not isinstance(answers, list)
        or len(answers) != 5
        or any(not isinstance(a, str) or not a.strip() for a in answers)
    ):
        raise ValueError("answers 必须是按顺序排列的 5 个非空字符串")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for index in range(6):
        im = Image.new("RGB", (W, H), YELLOW if index == 0 else PAPER)
        d = ImageDraw.Draw(im)
        d.text((70, 58), "黄毛 BENCHMARK", font=font(25, True), fill=INK)
        d.text((894, 58), f"{index + 1:02d} / 06", font=font(22, True), fill=INK)
        d.line((70, 112, 1010, 112), fill=INK, width=3)
        if index == 0:
            d.rounded_rectangle((70, 188, 212, 240), radius=26, fill=INK)
            d.text((92, 195), "五问看懂", font=font(23, True), fill=YELLOW)
            f, ls, step = fit(d, title, 900, 485, 96, 50, True, 1.3)
            lines_at(d, (70, 339), ls, f, step)
            d.line((70, 1000, 1010, 1000), fill=INK, width=3)
            d.text((70, 1040), "BENCHMARK", font=font(24, True), fill=INK)
            f, ls, step = fit(d, benchmark, 900, 135, 48, 28, True, 1.3)
            lines_at(d, (70, 1084), ls, f, step)
            d.text((70, 1305), "向左滑动  /  5 个问题读懂它", font=font(25), fill=INK)
        else:
            d.text((70, 178), f"0{index}", font=font(88, True), fill="#957605")
            d.text((70, 306), QUESTIONS[index - 1], font=font(64, True), fill=INK)
            d.line((70, 425, 1010, 425), fill=INK, width=3)
            f, ls, step = fit(d, answers[index - 1], 900, 690, 48, 30, False, 1.6)
            lines_at(d, (70, 485), ls, f, step)
            d.line((70, 1270, 1010, 1270), fill=INK, width=2)
            f, ls, step = fit(d, benchmark, 750, 65, 25, 19, True, 1.2)
            lines_at(d, (70, 1300), ls, f, step)
        if demo or preview:
            d.rounded_rectangle((790, 1175, 1010, 1230), radius=8, outline=INK, width=2)
            d.text(
                (815, 1182),
                "示例 · DEMO" if demo else "待审核",
                font=font(22, True),
                fill=INK,
            )
        path = out / f"{index + 1:02d}.png"
        im.save(path)
        paths.append(path)
    return paths


def ranking(public, kind, top, group, folder):
    """生成待审卡和逐行取证清单。并列名次全部保留，每张最多五行。"""
    import json

    from .ranks import LABELS, SWE

    groups = public["boards"][kind]
    if not (0 <= group < len(groups) and 1 <= top <= 20):
        raise ValueError("请检查分组编号和名次数量（1 至 20）")
    board = groups[group]
    rows = [public["results"][i] for i in board["rows"]]
    if not rows:
        raise ValueError("本组暂无记录")
    cutoff = rows[min(len(rows), top) - 1]["value"]
    entries = [r for r in rows if r["value"] >= cutoff]
    dest = folder / f"{kind}-{group}-top{top}"
    dest.mkdir(parents=True, exist_ok=True)
    title = LABELS[kind]
    is_model = kind == "model"
    is_swe = board["benchmark"] == SWE
    metric = "SWE-bench Verified  ·  问题解决率" if is_swe else (
        "METR " + board["version"] + "  ·  " + board["metric"][1:] + "% 成功率任务时长"
    )
    caution = ("固定工具配置比较。分数接近，需结合误差和任务样本解读。" if is_swe
               else "分钟指人类专家完成任务的时间，不能换算成模型的连续运行时间。")
    if not is_model:
        caution = "按系统提交排列。同一产品可出现多次，模型和执行预算可能不同，不能把差异全部归因于产品。"
    lines = [f"# {title} · 待核稿", metric, board["scope"], caution, f"数据快照 {public['asOf']}"]
    pages = (len(entries) + 4) // 5
    for page in range(pages):
        im = Image.new("RGB", (1242, 1656), PAPER)
        draw = ImageDraw.Draw(im)

        def text(x, y, s, size, bold=False, fill=INK):
            draw.text((x, y), s, font=font(size, bold), fill=fill)

        def block(x, y, s, width, height, size, bold=False):
            f, parts, step = fit(draw, s, width, height, size, 20, bold, 1.3)
            lines_at(draw, (x, y), parts, f, step)

        draw.rectangle((0, 0, 1242, 18), fill=INK)
        text(75, 56, "黄毛   /   BENCHMARK", 31, True)
        text(890, 56, f"快照  {public['asOf']}", 29)
        text(70, 121, title, 80, True)
        text(74, 247, metric, 40, True)
        block(75, 335, board["label"], 1090, 112, 30)
        max_value = max(1, entries[0]["value"])
        for i, row in enumerate(entries[page * 5:page * 5 + 5]):
            pos = 1 + next(j for j, r in enumerate(entries) if r["value"] == row["value"])
            y = 472 + i * 160
            model = {"multiple": "多模型组合", "undisclosed": "模型未披露"}.get(row["modelKind"], row["model"])
            label = model if is_model else row["product"]
            if not is_model:
                label += "  /  " + model
            value = (f'{row["value"]:.1f}%' if is_swe else f'{row["value"]:.2f} 分钟')
            text(76, y, f"{pos:02d}", 35, True)
            block(167, y, label, 680, 106, 40, True)
            draw.text((1162, y), value, font=font(38, True), fill=INK, anchor="rt")
            draw.rectangle((167, y+111, 1162, y+123), fill="#e3ded0")
            draw.rectangle((167, y+111, 167+995*row["value"]/max_value, y+123), fill="#106452")
            lines.extend([f"\n{pos}. {label} · {row['value']}{row['unit']}", row["conditions"],
                          f"来源 {row['source']} · 提交 {row['entry']}"])
        draw.rectangle((74, 1300, 279, 1360), fill=YELLOW)
        text(90, 1305, "读榜边界", 36, True)
        block(75, 1380, caution, 1090, 105, 32)
        draw.line((75, 1510, 1167, 1510), fill=INK, width=2)
        text(75, 1545, "来源  " + ("swebench.com" if is_swe else "metr.org") + "    /    收录样本 · 待核稿", 28)
        text(1050, 1545, f"{page+1} / {pages}", 28, True)
        im.save(dest / f"榜单-{page + 1:02}.png")
    lines += ["\n## 终审", *["- [ ] " + q for q in QUESTIONS], "\n黄毛判断（讨论后填写）"]
    (dest / "核稿.md").write_text("\n\n".join(lines), "utf8")
    (dest / "取证.json").write_text(json.dumps(entries, ensure_ascii=False, indent=2), "utf8")
    return dest

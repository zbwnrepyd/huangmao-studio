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

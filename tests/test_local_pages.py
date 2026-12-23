import json

import pytest
from PIL import Image

from hm.local_pages import build, revise


PAGES = [
    {"title": "模型评测怎么看", "body": "从任务、指标与测量边界开始。"},
    {"title": "测了什么", "body": "这是正文。\n第二段。"},
    {"title": "谁来测", "body": "了解测试来源。"},
]


def test_build_and_revise(tmp_path):
    source, target = tmp_path / "first", tmp_path / "second"
    build(source, PAGES)
    assert json.loads((source / "pages.json").read_text()) == PAGES
    assert {p.name for p in source.iterdir()} == {"index.html", "pages.json", "01.png", "02.png", "03.png"}
    assert Image.open(source / "01.png").size == (1080, 1440)
    page = {"title": "修改后的标题", "body": "修改后的正文"}
    revise(source, target, 2, page)
    assert json.loads((target / "pages.json").read_text())[1] == page
    for i in (1, 3):
        assert (source / f"{i:02d}.png").read_bytes() == (target / f"{i:02d}.png").read_bytes()
    assert (source / "02.png").read_bytes() != (target / "02.png").read_bytes()
    assert 'href="02.png"' in (target / "index.html").read_text()


def test_html_escapes_title(tmp_path):
    build(tmp_path / "out", [{"title": '<script>"x"</script>', "body": "正文"}])
    page = (tmp_path / "out" / "index.html").read_text()
    assert '<script>"x"</script>' not in page
    assert 'id="lightbox"' in page
    assert 'ArrowLeft' in page and 'ArrowRight' in page
    assert '&lt;script&gt;&quot;x&quot;&lt;/script&gt;' in page


@pytest.mark.parametrize("pages", [[], [{"title": "", "body": "x"}], [{"title": "x", "body": "x", "path": "../x"}], [{"title": "x", "body": "字" * 5000}]])
def test_invalid_or_overflow_leaves_no_output(tmp_path, pages):
    dest = tmp_path / "out"
    with pytest.raises(ValueError):
        build(dest, pages)
    assert not dest.exists()


def test_revise_rejects_invalid_destination_and_page(tmp_path):
    source = tmp_path / "first"
    build(source, PAGES)
    for dest, number in [(source, 1), (source / "inside", 1), (tmp_path / "out", 0), (tmp_path / "out", True), (tmp_path / "out", 4)]:
        with pytest.raises(ValueError):
            revise(source, dest, number, PAGES[0])
    dest = tmp_path / "nonempty"
    dest.mkdir()
    (dest / "keep").write_text("keep")
    with pytest.raises(ValueError):
        build(dest, PAGES)
    assert (dest / "keep").read_text() == "keep"


def test_revise_rejects_symlink_image(tmp_path):
    source = tmp_path / "first"
    build(source, PAGES)
    (source / "02.png").unlink()
    (source / "02.png").symlink_to(source / "01.png")
    with pytest.raises(ValueError):
        revise(source, tmp_path / "out", 1, PAGES[0])


def test_data_rows_and_note(tmp_path):
    data = [{"title": "如何读分", "body": "历史案例"},
            {"title": "按成绩排序", "body": "甲　　86%\n乙　　80%\n\n示例数字"}]
    build(tmp_path / "out", data)
    assert json.loads((tmp_path / "out/pages.json").read_text()) == data
    data[1]["body"] = "甲　　86%\n" * 9
    with pytest.raises(ValueError):
        build(tmp_path / "overflow", data)


def test_identity_labels_and_width(tmp_path):
    original, custom, revised = tmp_path / "original", tmp_path / "custom", tmp_path / "revised"
    build(original, PAGES)
    build(custom, PAGES, brand="AI Startups", column="栏目<&>")
    assert (original / "01.png").read_bytes() != (custom / "01.png").read_bytes()
    assert "AI Startups · 栏目&lt;&amp;&gt;" in (custom / "index.html").read_text()
    revise(custom, revised, 2, PAGES[0], brand="AI Startups", column="栏目<&>")
    assert "AI Startups · 栏目&lt;&amp;&gt;" in (revised / "index.html").read_text()
    assert (custom / "01.png").read_bytes() == (revised / "01.png").read_bytes()
    with pytest.raises(ValueError, match="过长"):
        build(tmp_path / "long", PAGES, column="栏目" * 500)
    assert not (tmp_path / "long").exists()

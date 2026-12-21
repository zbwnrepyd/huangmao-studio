import base64
import io
import sys
import types

import pytest
from PIL import Image, PngImagePlugin

from hm import local_article, local_pages


@pytest.fixture
def asset(tmp_path, monkeypatch):
    path = tmp_path / "private.png"
    info = PngImagePlugin.PngInfo()
    info.add_text("secret", "private metadata")
    Image.new("RGB", (200, 100), "red").save(path, pnginfo=info)
    def get_asset(research_id, index):
        if research_id != "r1" or index != 1:
            raise ValueError("未授权")
        return path
    monkeypatch.setitem(sys.modules, "hm.research", types.SimpleNamespace(asset_path=get_asset))
    return path


def test_pages_asset_and_revision(tmp_path, asset):
    pages = [{"title": "封面", "body": "图注", "素材序号": 1}, {"title": "第二页", "body": "正文"}]
    local_pages.build(tmp_path / "first", pages, research_id="r1")
    local_pages.revise(tmp_path / "first", tmp_path / "second", 2,
                       {"title": "修改", "body": "正文"})
    assert (tmp_path / "first/01.png").read_bytes() == (tmp_path / "second/01.png").read_bytes()
    with Image.open(tmp_path / "first/01.png") as im:
        assert im.getpixel((540, 800)) == (255, 0, 0)


def test_article_embeds_clean_asset(tmp_path, asset):
    data = {"标题": "文章", "章节": [{"title": "一", "body": "图注", "素材序号": 1}]}
    folder = tmp_path / "article"
    local_article.build(folder, data, research_id="r1")
    image = (folder / "素材-1.png").read_bytes()
    with Image.open(io.BytesIO(image)) as im:
        assert "secret" not in im.info
    assert base64.b64encode(image).decode() in (folder / "index.html").read_text()
    assert "![](素材-1.png)" in (folder / "正文.md").read_text()
    assert str(asset) not in (folder / "index.html").read_text()


@pytest.mark.parametrize("index", [0, -1, True, "1", None])
def test_invalid_index(tmp_path, index):
    with pytest.raises(ValueError):
        local_pages.build(tmp_path / "page", [{"title": "标题", "body": "正文", "素材序号": index}])
    with pytest.raises(ValueError):
        local_article.build(tmp_path / "article", {"标题": "文章", "章节": [{"title": "标题", "body": "正文", "素材序号": index}]})


def test_missing_or_unauthorized(tmp_path, asset):
    page = [{"title": "标题", "body": "正文", "素材序号": 1}]
    for research_id in (None, "unknown"):
        with pytest.raises(ValueError):
            local_pages.build(tmp_path / "page", page, research_id=research_id)
        with pytest.raises(ValueError):
            local_article.build(tmp_path / "article", {"标题": "文章", "章节": page}, research_id=research_id)


def test_article_revision_removes_asset(tmp_path, asset):
    data = {"标题": "文章", "章节": [
        {"title": "一", "body": "图注", "素材序号": 1},
        {"title": "二", "body": "正文"}]}
    local_article.build(tmp_path / "first", data, research_id="r1")
    local_article.revise(tmp_path / "first", tmp_path / "second", 1,
                         {"title": "修改", "body": "正文"})
    assert not list((tmp_path / "second").glob("素材-*.png"))
    assert "data:image" not in (tmp_path / "second/index.html").read_text()
    assert "## 二\n\n正文" in (tmp_path / "second/正文.md").read_text()


def test_image_orientation_and_metadata(tmp_path, monkeypatch):
    path = tmp_path / "photo.jpg"
    image = Image.new("RGB", (30, 60), "red")
    exif = image.getexif()
    exif[274] = 6
    image.save(path, exif=exif)
    monkeypatch.setitem(sys.modules, "hm.research", types.SimpleNamespace(asset_path=lambda *_: path))
    result = local_pages._asset_png("r1", 1)
    with Image.open(io.BytesIO(result)) as clean:
        assert clean.size == (60, 30)
        assert not clean.getexif()

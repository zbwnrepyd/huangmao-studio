import pytest
from PIL import Image

from hm.cards import render


def test_render(tmp_path):
    paths = render(
        "模型评测怎么读", "MMLU-Pro", ["知识与推理"] * 5, tmp_path, demo=True
    )
    assert len(paths) == 6
    assert all(Image.open(p).size == (1080, 1440) for p in paths)


def test_validation(tmp_path):
    with pytest.raises(ValueError):
        render("标题", "测试", ["a"] * 4, tmp_path)
    with pytest.raises(ValueError, match="缩短"):
        render("标题", "测试", ["字" * 5000] * 5, tmp_path)

"""Windows 安装路径和素材名可以含中文、空格和重音字母。"""

import cv2
import numpy as np
import pytest

from market import art, currency
from market.infra import badge


@pytest.fixture
def image_dir(tmp_path, monkeypatch):
    root = tmp_path / "便携版 中文目录"
    (root / "daily").mkdir(parents=True)
    table = root / "items.csv"
    table.write_text("name_cn,renamed_filename\n样例,léo_shard\n", encoding="utf-8")
    monkeypatch.setattr(art, "NAME_TABLE", table)
    monkeypatch.setattr(currency, "IMAGE_DIR", root)
    # Linux 上同样模拟 Windows 版 OpenCV 无法打开非 ASCII 路径的情形。
    monkeypatch.setattr(cv2, "imread", lambda *args, **kwargs: None)
    cached = art.template_by_name, art.art_templates, currency._template
    for loader in cached:
        loader.cache_clear()
    yield root
    for loader in cached:
        loader.cache_clear()


def test_market_templates_keep_color_and_alpha_in_unicode_folders(image_dir):
    pixels = np.full((8, 8, 4), (30, 60, 190, 255), np.uint8)
    pixels[0, :, 3] = 0
    ok, buffer = cv2.imencode(".png", pixels)
    assert ok
    key, filename, percent = badge.BADGE_FILES[0]
    for path in (image_dir / "léo_shard.png", image_dir / "daily" / filename,
                 image_dir / "daily/market_currency_coin.png"):
        path.write_bytes(buffer.tobytes())

    (name, variants), = art.art_templates(1.0)
    assert name == "样例" and len(variants) == len(art.ART_SIZES)
    image, mask = variants[0]
    assert image.shape[0] < image.shape[1] and mask.min() == 255
    np.testing.assert_array_equal(currency._template(currency.COIN, 8), pixels[:, :, :3])
    badges = badge.load_badge_templates(image_dir)
    assert set(badges) == {key}
    icon, discount = badges[key]
    assert not icon[0].any() and discount == percent
    np.testing.assert_array_equal(icon[1:], pixels[1:, :, :3])


@pytest.mark.parametrize("content", [None, b"", b"invalid png"], ids=["missing", "empty", "corrupt"])
def test_unreadable_templates_block_identification_and_skip_optional_badges(image_dir, content):
    if content is not None:
        for name in ("léo_shard.png", "daily/market_currency_coin.png", "daily/" + badge.BADGE_FILES[0][1]):
            (image_dir / name).write_bytes(content)
    with pytest.raises(ValueError, match="léo_shard"):
        art.art_templates(1.0)
    with pytest.raises(ValueError, match="market_currency_coin"):
        currency._template(currency.COIN, 8)
    assert not badge.load_badge_templates(image_dir)

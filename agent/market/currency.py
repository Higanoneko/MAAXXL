"""只接受可定位的币种图标。列表与面板分别实测，分数为 1 - TM_SQDIFF_NORMED。"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import cv2

from utils.images import read_image
from utils.paths import IMAGE_DIR

DIAMOND = "diamond"
COIN = "coin"
WORK = "work"
ESSENCE = "essence"
ICONS = (DIAMOND, COIN, WORK, ESSENCE)
ICON_THRESHOLD = 0.90
PANEL_PRICE = (380, 750, 165, 34)


@dataclass(frozen=True)
class CurrencyIcon:
    name: str
    score: float
    right: int


@lru_cache(maxsize=24)
def _template(name: str, size: int):
    if name == ESSENCE and size == 22:
        name = "essence_panel"
    path = IMAGE_DIR / "daily" / f"market_currency_{name}.png"
    return cv2.resize(read_image(path), (size, size))


def candidates(image, roi, size: int) -> list[CurrencyIcon]:
    x, y, w, h = roi
    if x < 0 or y < 0 or x + w > image.shape[1] or y + h > image.shape[0] or min(w, h) < size:
        return []
    area = image[y:y+h, x:x+w]
    results = []
    for name in ICONS:
        result = cv2.matchTemplate(area, _template(name, size), cv2.TM_SQDIFF_NORMED)
        diff, _, (left, _), _ = cv2.minMaxLoc(result)
        results.append(CurrencyIcon(name, 1.0 - diff, x + left + size))
    return results


def currency_icon(image, roi, size: int) -> CurrencyIcon | None:
    hits = [icon for icon in candidates(image, roi, size) if icon.score >= ICON_THRESHOLD]
    return hits[0] if len(hits) == 1 else None


def list_currency(image, layout, cell, price_box) -> str:
    # 价格条定位有时会把左端币种裁掉。用格子左端及价格框的高度。
    _, y, _, h = price_box
    roi = (cell.x, y, round(cell.w / 4), h)
    icon = currency_icon(image, roi, max(1, round(20 * layout.card_scale)))
    return icon.name if icon else ""


def panel_currency(image) -> CurrencyIcon | None:
    return currency_icon(image, PANEL_PRICE, 22)

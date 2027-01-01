"""读市集右上角的余额与刷新费用。只接受图标、字形和数位布局均成立的读数。"""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np

from utils.images import read_image
from utils.paths import IMAGE_DIR


@lru_cache(maxsize=32)
def anchor(name: str):
    path = IMAGE_DIR / "market" / "anchors" / f"{name}.png"
    return read_image(path, cv2.IMREAD_UNCHANGED)


def score(image, name: str, roi: tuple[int, int, int, int]) -> float:
    x, y, w, h = roi
    tile = image[y:y+h, x:x+w]
    ref = anchor(name)
    if tile.shape != (h, w, 3) or h < ref.shape[0] or w < ref.shape[1]:
        return 0.0
    return 1 - cv2.minMaxLoc(cv2.matchTemplate(tile, ref, cv2.TM_SQDIFF_NORMED))[0]


def glyphs(image, x=603):
    """余额文字白色，开刷新窗口后旧余额会透过蒙层，须在分割前滤掉。"""
    if image.shape != (1280, 720, 3):
        return []
    patch = image[89:117, x:x+85]
    mask = np.uint8(patch.min(axis=2) > 160) * 255
    boxes = sorted(cv2.connectedComponentsWithStats(mask)[2][1:].tolist())
    return [(x, y, mask[y:y+h, x:x+w]) for x, y, w, h, area in boxes if area > 2]


def normalize(mask):
    return cv2.resize(mask, (12, 16), interpolation=cv2.INTER_AREA)


@lru_cache(maxsize=1)
def _numbers():
    return tuple(anchor(f"digit_{i}").reshape(-1, 16, 12).astype(np.float32) for i in range(10))


def recognize_digit(mask):
    shape = normalize(mask).astype(np.float32)
    return sorted((float(np.abs(ref - shape).mean(axis=(1, 2)).min() / 255), str(i))
                  for i, ref in enumerate(_numbers()))


def amount(image, x=603) -> int | None:
    """要求数字在中间且千分符完整，拒绝漏首位、压缩金额、粘连和模糊的数位。"""
    parts = glyphs(image, x)
    if not parts:
        return None
    mid = (parts[0][0] + parts[-1][0] + parts[-1][2].shape[1]) / 2
    if abs(mid - 43) > 3:
        return None
    text = ""
    for x, y, mask in parts:
        h, w = mask.shape
        if 3 <= h <= 6 and w <= 4 and 17 <= y <= 21:
            text += ","
            continue
        if not (11 <= h <= 15 and 4 <= w <= 13 and 7 <= y <= 11):
            return None
        (best, digit), (second, _), *_ = recognize_digit(mask)
        # tools/measure/market_cycles.py。独立实拍最大误差 0.1001，最小分差 0.0739。
        if best > 0.125 or second - best < 0.05:
            return None
        text += digit
    digits = text.replace(",", "")
    if not digits or f"{int(digits):,}" != text:
        return None
    return int(digits)


def balance(image, currency: str) -> int | None:
    if score(image, currency, (556, 80, 48, 48)) < 0.95:
        return None
    return amount(image)


def prompt(image) -> bool:
    # 只取弹窗边角，不读按钮文本。取消也需要确认为这一类双按钮窗口。
    return (score(image, "refresh_frame", (520, 441, 60, 73)) >= 0.96
            and score(image, "refresh_cancel", (175, 691, 47, 64)) >= 0.96
            and score(image, "refresh_yes", (500, 691, 46, 64)) >= 0.96)


def tickets(image, kind: str) -> int | None:
    """右上角与确认键上方的券种分别匹配，消耗栏只能出现单个 1。"""
    if not prompt(image) or kind not in ("sale_catalog", "essence_shuffle"):
        return None
    if score(image, f"{kind}_cost", (439, 664, 30, 33)) < 0.95:
        return None
    # 多一位或变成更高价格都不能靠背景相似通过。
    expected = anchor("ticket_one").min(axis=2) > 160
    actual = image[666:695, 467:495].min(axis=2) > 160
    if actual.shape != expected.shape or np.count_nonzero(actual != expected) > 4:
        return None
    return balance(image, kind)

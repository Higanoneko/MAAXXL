"""公会捐赠面板的局部数字与逐次回执。全部坐标见 tools.measure.guild。"""

from __future__ import annotations

import re
from collections.abc import Callable
from unicodedata import normalize

import cv2
import numpy as np

from .donation import Donation, Stars, allocate

Box = tuple[int, int, int, int]
Reader = Callable[[Box], str]
ROWS = (636, 719, 802)
STOCK = tuple((x, 196, 74, 35) for x in (173, 340, 507))
PROGRESS = tuple((178, y - 17, 120, 34) for y in ROWS)
PERSONAL = tuple((264, y, 75, 32) for y in (510, 561, 611))
COUNT = (135, 561, 450, 35)
PLUS = tuple((516, y - 17, 35, 34) for y in ROWS)
LIMIT = {"Pool": 4, "Escape": 3}


def twice(read: Reader, box: Box, pattern: str) -> tuple[int, ...] | None:
    """只比较两种紧度的框内的数字，忽略各语言的计数器前缀。"""
    x, y, w, h = box
    previous = None
    for roi in (box, (x + 2, y + 1, w - 4, h - 2)):
        text = normalize("NFKC", read(roi) or "").replace(" ", "")
        found = re.fullmatch(pattern, text)
        if not found:
            return None
        values = tuple(map(int, found.groups("0")))
        if previous is not None and previous != values:
            return None
        previous = values
    return previous


def inventory(read: Reader) -> Stars | None:
    amounts = [twice(read, roi, r"([0-9]+)") for roi in STOCK]
    return tuple(value[0] for value in amounts) if all(amounts) else None


def fractions(read: Reader, boxes: tuple[Box, ...]) -> tuple[tuple[int, int], ...]:
    pairs = tuple(twice(read, roi, r"([0-9]+)/([0-9]+)") for roi in boxes)
    if all(p and 0 <= p[0] <= p[1] for p in pairs):
        return pairs
    return ()


def personal(read: Reader) -> str:
    """只读本人金框中的三个分数。空愿单的 0/0 不作为达标。"""
    pairs = fractions(read, PERSONAL)
    if not pairs:
        return "unknown"
    if all(total == 0 for _, total in pairs):
        return "new"
    if all(current == total > 0 for current, total in pairs):
        return "ready"
    return "waiting"


def counter(read: Reader) -> tuple[int, ...] | None:
    return twice(read, COUNT, r"[^0-9+/]*([0-9]+)(?:\+([0-9]+))?/([0-9]+)")


def area(image, box: Box, low: tuple, high: tuple) -> int:
    x, y, w, h = box
    part = image[y:y+h, x:x+w]
    return cv2.countNonZero(cv2.inRange(part, low[::-1], high[::-1])) if part.size else 0


def enabled(image, box: Box) -> bool:
    return area(image, box, (227, 218, 206), (255, 251, 240)) >= 680


def matches_rows(image: np.ndarray, expected: Stars) -> bool:
    """未选时为灰减号、零绿条。已选必须同时点亮减号和同一行的进度条。"""
    for y, amount in zip(ROWS, expected, strict=True):
        button = (314, y - 18, 38, 36)
        bar = area(image, (359, y - 9, 154, 18), (0, 170, 90), (49, 244, 170))
        if amount:
            if not enabled(image, button) or bar < 145 + 360 * (amount - 1):
                return False
        elif bar > 30 or area(image, button, (118, 112, 113), (150, 145, 140)) < 680:
            return False
    return True


def start(source: str, image: np.ndarray, read: Reader) -> Donation | None:
    if source not in LIMIT or not matches_rows(image, (0, 0, 0)):
        return None
    counts = counter(read)
    if not counts:
        return None
    used, pending, limit = counts
    if pending or not 0 <= used < limit == LIMIT[source]:
        return None
    stock = inventory(read)
    pairs = fractions(read, PROGRESS)
    if not stock or not pairs or any(total == 0 for _, total in pairs):
        return None
    gaps = tuple(total - current for current, total in pairs)
    order = allocate(stock, gaps, limit - used)
    return Donation(source, stock, used, limit, order)


def consistent(plan: Donation, image: np.ndarray, read: Reader) -> bool:
    return (matches_rows(image, plan.quantities)
            and counter(read) == (plan.used, plan.pending, plan.limit)
            and (not plan.ready or inventory(read) == plan.stock))

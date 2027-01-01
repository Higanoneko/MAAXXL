"""选人页的六列心形与房间契合度条。所有坐标由 tools/measure/rooms.py 复核。"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from utils.images import read_image
from utils.paths import RESOURCE_BASE

PITCH = 321
CENTERS = (113, 226, 340, 453, 566, 680)


@dataclass(frozen=True)
class Card:
    x: int  # 心形中心
    y: int
    level: int
    busy: bool
    score: float
    margin: float

    @property
    def slot(self) -> tuple[int, int]:
        return self.x, self.y

    @property
    def box(self) -> list[int]:
        return [self.x-51, self.y+68, 28, 48]

    @property
    def eligible(self) -> bool:
        # 只区分满 V 与非 V。I、II、III、IV 之间分不清也可选，必须与 V 有足够分差。
        return (not self.busy and 0 <= self.level < 5 and self.score >= .953
                and self.margin >= .009)


@lru_cache(maxsize=1)
def _hearts():
    icons = []
    for i in range(6):
        path = RESOURCE_BASE / f"image/session/heart_{i}.png"
        icon = read_image(path)
        if icon.shape != (21, 24, 3):
            raise ValueError(f"心形模板异常 {i}")
        icons.append(icon)
    return tuple(icons)


@lru_cache(maxsize=1)
def _heart_mask():
    mask = np.zeros((21, 24), np.uint8)
    cv2.fillPoly(mask, [np.array([
        (0, 5), (4, 1), (12, 6), (20, 1), (23, 5), (23, 11),
        (15, 19), (9, 19), (0, 11),
    ])], 255)
    return mask


def _white(pixels):
    return int(cv2.countNonZero(cv2.inRange(pixels, (208, 219, 226), (255, 255, 255))))


def ribbon_stats(image, x, y):
    return (_white(image[y+99:y+116, x-84:x-68]),
            _white(image[y+84:y+100, x-5:x+10]),
            _white(image[y+89:y+110, x-70:x-8]))


def _ribbon(image, x, y):
    # 斜幅两端和中部都应是浅色。白衣反例 15-picker-lower 中部仅 213 像素。
    left, right, center = ribbon_stats(image, x, y)
    return left >= 180 and right >= 150 and center >= 420


def selection(image, card: Card) -> bool:
    x, y = card.slot
    if not card.busy or not 585 <= y <= 945:
        return False
    for left in (x-94, x+15):
        strip = image[y+8:y+204, left:left+8]
        cyan = cv2.inRange(strip, (125, 130, 0), (255, 255, 80))
        if int((cyan > 0).any(axis=1).sum()) < 150:
            return False
    return True


def cards(image, *, full=True, roster=False) -> tuple[Card, ...]:
    """在心形列内定位行，分别比较 6 种标记。未完全露出的行只用于内容比对。"""
    found = []
    start, end = (197, 1173) if roster else (565, 1166)
    first, last = (216, 1030) if roster else (585, 945)
    for x in CENTERS:
        area = image[start:end, x-15:x+15]
        scores = np.stack([1-cv2.matchTemplate(area, icon, cv2.TM_SQDIFF_NORMED,
                                              mask=_heart_mask()).min(axis=1)
                           for icon in _hearts()])
        scores[~np.isfinite(scores)] = 0
        best = scores.max(axis=0)
        ys = []
        for pos in np.flatnonzero(best >= .919)[np.argsort(-best[best >= .919])]:
            row = int(pos)
            if any(abs(row-old) < 100 for old in ys):
                continue
            ys.append(row)
            y = row + start + 11
            if full and not first <= y <= last:
                continue
            # 每一类都允许相同的 ±2 像素纵向抖动，不能靠错位拉大分差。
            region = scores[:, max(0, row-2):row+3].max(axis=1)
            level = int(np.argmax(region))
            found.append(Card(x, y, int(level), not roster and _ribbon(image, x, y),
                              float(region[level]), float(region[level]-region[5])))
    # 心形横向对齐且每行最多六张。伙伴页的非 V 人数用于解除前的余量核对，
    # 至少三个心形对齐，防止把立绘中的灰块计入总数。
    minimum = 3 if roster else 2
    aligned = [c for c in found if sum(abs(o.y-c.y) <= 3 for o in found) >= minimum]
    return tuple(sorted(aligned, key=lambda c: (round(c.y / 16), c.x)))


RosterKey = tuple[tuple[int, int, bytes], ...]


def roster_key(image, visible) -> RosterKey:
    """仅用角色卡内的内容作翻页指纹，忽略倒计时、立绘和滚动偏移。"""
    key = []
    for c in visible:
        if c.y > 1090:
            continue
        # 心形下方的固定肖像区域。保留在本任务内的量化色块，不持久化头像。
        face = image[c.y+25:c.y+67, c.x-78:c.x+3]
        key.append((c.x, c.level, (cv2.resize(face, (3, 2), interpolation=cv2.INTER_AREA)//32).tobytes()))
    return tuple(key)


def bar_stats(image, room: int) -> dict[str, int]:
    y = 436+(room-1)*PITCH
    bar = image[y:y+27, 307:704]
    pink = cv2.inRange(bar, (130, 0, 200), (255, 45, 255))
    return {"pink": int(cv2.countNonZero(pink)), "end": int(cv2.countNonZero(pink[:, 290:])),
            "title": _white(bar[:, :180]), "amount": _white(bar[:, 235:])}


def bar_state(image, room: int) -> str | None:
    # 5 级也能有同色进度。MAX 必须满条且右侧没有分数，左侧仍有白色标题。
    stats = bar_stats(image, room)
    if stats["title"] < 110:
        return None
    if stats["amount"] >= 190:
        return "active"
    if stats["pink"] >= 7850 and stats["end"] >= 2700 and stats["amount"] <= 12:
        return "max"
    return None

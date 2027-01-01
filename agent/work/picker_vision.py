"""选人单帧。坐标、图标、颜色及正反例取自 tools.measure.work_picker。"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

import cv2
import numpy as np

from . import readouts
from .offers import CLASSES, STARS, WORK_RARITIES
from .roster import Candidate
from .vision import (
    GOLD, WHITE, _arrows, _count, _score, _template, _valid, bar_offset,
    bonus_area, bonus_areas, condition_key, occupied_slots,
)

OFFSET = -315
COLUMNS = (37, 151, 264, 377, 491, 604)
SEATS = (100, 210, 321, 431, 542)
# 三种属性的徽章底色。其他属性没有对应条件，不强行归到最接近的颜色。
ELEMENT_RGB = {"fire": (219, 31, 84), "water": (85, 99, 219), "wood": (7, 119, 115)}
# 右下角底色只用于区分卡面稀有度。
TINT_RGB = {"M": (122, 203, 115), "L": (40, 149, 215), "XL": (241, 120, 238), "XXL": (251, 231, 0)}


@dataclass(frozen=True, slots=True)
class Card:
    x: int
    y: int
    member: Candidate
    portrait: np.ndarray = field(repr=False, compare=False)

    @property
    def click(self) -> list[int]:
        return [self.x+36, self.y+75, 6, 6]

    def same(self, other: Card) -> bool:
        return self.member == other.member and similarity(self.portrait, other.portrait) >= 0.97


def picker_page(image: np.ndarray) -> bool:
    """必须能同时看到两条分隔栏、暗标题、紫线和白黄两键。底部黄键与实际提交重合。"""
    return (_valid(image) and _score(image[35:125, 5:75], "work_dispatch/dim_title") >= 0.92
            and all(abs(dy) <= 1 and score >= 0.98 for dy, score in
                    (bar_offset(image, y) for y in (235, 553)))
            and np.count_nonzero((image[669:678, :, 0] > 170) & (image[669:678, :, 1] < 70)) > 1250
            and _count(image[1188:1234, 191:344], WHITE) > 4600
            and _count(image[1188:1234, 376:529], GOLD) > 4600)


def white(area):
    return np.clip((area.min(axis=2).astype(np.float32) - 146) / 75, 0, 1)


@lru_cache(maxsize=1)
def _badges():
    y, x = np.indices((27, 27))
    diamond = abs(x-13) + abs(y-13) <= 16
    return {kind: white(_template("work_dispatch/role_" + kind)) * diamond for kind in CLASSES}


def badge_scores(image, center: int) -> list[tuple[float, str, int, int]]:
    """只搜完整候选卡的职业徽章，滚动中的半张卡不可点。"""
    strip = white(image[758:959, center-16:center+17])
    ranked = []
    for kind, badge in _badges().items():
        scores = cv2.matchTemplate(strip, badge, cv2.TM_CCORR_NORMED)
        _, score, _, (left, top) = cv2.minMaxLoc(scores)
        ranked.append((score, kind, center + left - 3, 771 + top))
    return sorted(ranked, reverse=True)


def _color(pixels, colors, tolerance):
    if not len(pixels):
        return None
    rgb = np.median(pixels.reshape(-1, 3), axis=0)[::-1]
    return next((k for k, ref in colors.items() if np.max(abs(rgb - ref)) <= tolerance), None)


def portrait(image, x: int, y: int) -> np.ndarray:
    # 只存本项卡面的小块。排除星数、徽章、等级、箭头和动画边界。
    return image[y+16:y+150, x-6:x+80].copy()


def similarity(a, b) -> float:
    return 1.0 - float(cv2.matchTemplate(a, b[5:-5, 4:-4], cv2.TM_SQDIFF_NORMED).min())


def picker_slots(image):
    """仅在选人页确认所有已占用的槽位。动画中无法核实任一槽时返回 None。"""
    base, extra = (bonus_areas(image, extra=b, offset=OFFSET) for b in (False, True))
    return occupied_slots(image, base, extra, OFFSET)


def single_unexpected_member(image, need) -> np.ndarray | None:
    """只读预览被打断的实拍只有首槽一人。条件标识、要求人数和空余四槽都必须清楚。"""
    if not need.kind or not need.count or condition_key(image, OFFSET) != need.kind:
        return None
    actual, total = readouts.progress(image, OFFSET)
    if (total != need.count or actual not in (None, 0, 1)
            or readouts.condition_color(image, OFFSET) is not False):
        return None
    if picker_slots(image) == (0,):
        return portrait(image, SEATS[0], 620 + OFFSET)
    return None


def read_card(image, center: int) -> Card | None:
    (score, role, x, y), (runner_up, *_), *_ = badge_scores(image, center)
    if score < 0.81 or score - runner_up < 0.065:
        return None
    badge = image[y-12:y+12, x-10:x+11]
    element = _color(badge[np.ptp(badge, axis=2) > 92], ELEMENT_RGB, 46)
    tint = _color(image[y+185:y+192, x+81:x+86], TINT_RGB, 32)
    if tint is None:  # 选中后的下排卡变暗，不能重复选择。
        return None
    areas = tuple(bonus_area(image, x-3, y+169, extra=b) for b in (False, True))
    arrows = _arrows(areas)
    if arrows is None or (arrows and tint not in WORK_RARITIES):
        # XL、XXL 没有打工被动。稀有度与箭头冲突时不能据此点击。
        return None
    member = Candidate(role, element, tint, 0 in arrows, 1 in arrows)
    return Card(x, y, member, portrait(image, x, y))


def available(image: np.ndarray) -> tuple[Card, ...]:
    cards = tuple(card for x in COLUMNS if (card := read_card(image, x)))
    if cards and max(c.y for c in cards) - min(c.y for c in cards) > 2:
        return ()
    return cards


def seated(image, expected: tuple[Card, ...], *, detail=False) -> bool:
    """逐个核对入队画像、两色加成所属槽、其余空位，支持选人和详情两种布局。"""
    offset = 0 if detail else OFFSET
    for extra in (False, True):
        arrows = _arrows(bonus_areas(image, extra=extra, offset=offset))
        wanted = {i for i, card in enumerate(expected)
                  if (card.member.special if extra else card.member.yellow)}
        if arrows != wanted:
            return False
    for index, x in enumerate(SEATS):
        if index < len(expected):
            face = portrait(image, x, 620 + offset)
            if similarity(face, expected[index].portrait) < 0.97:
                return False
        elif _score(image[705+offset:741+offset, x+21:x+57], "work_dispatch/empty") < 0.93:
            return False
    return True


def agrees(image, need, count: int, *, ready=False) -> bool:
    """人数缺读只根据直接可见的文字颜色判定。可读的数值或条件矛盾时拒绝。"""
    actual, total = readouts.progress(image, OFFSET)
    color = readouts.condition_color(image, OFFSET)
    kind = condition_key(image, OFFSET)
    if (color is None or (ready and not color) or not need.count
            or (kind is not None and kind != need.kind)
            or (total is not None and total != need.count)):
        return False
    if need.kind in STARS:
        # 满星只是预选假定。游戏给出的是全队达标人数，不能用卡面星数反推。
        # 未编完时允许少计。最终仍需绿字，读到人数时还必须与绿字一致。
        return (not color or count >= need.count) and (
            actual is None or (0 <= actual <= count and color == (actual >= need.count)))
    return (actual is None or actual == count) and color == (count >= need.count)

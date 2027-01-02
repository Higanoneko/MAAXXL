"""打工列表与编队详情的单帧识别。输入为 720×1280 BGR，不做设备操作或跨帧缓存。

标定证据、坐标和反例见 tools/measure/work_dispatch.py 和 tools/measure/work_pages.py。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from math import dist
from typing import Literal

import cv2
import numpy as np

from market.infra.art import art_variants, rank_templates
from utils.images import read_image
from utils.paths import IMAGE_DIR

from . import readouts
from .offers import Prize, Requirement, TeamInfo


GOODS = {
    "虹石": "diamond", "金酒铃": "gold_bell", "银酒铃": "silver_bell",
    "特卖型录": "market_refresh_ticket", "观光工坊入场券": "coin_xp_chance_ticket",
    "培欲房卡": "play_card", "好宝宝贴纸": "work_credit",
    "困难模式入场券": "hard_stage_ticket", "健身中心入场券": "gym_ticket",
}
# 征才广告使用已有透明图标，未把市集截图当成打工掉落实例。
ART_GOODS = {"征才广告": "recruit_flyer"}
ART_SIZES = {52: (72, 73), 46: (62, 64, 66)}
Status = Literal["available", "running", "completed", "unknown"]
ORANGE = ((226, 106, 16), (255, 155, 69))
GRAY = ((115, 109, 109), (154, 150, 148))
GOLD = ((233, 205, 50), (255, 239, 85))
GREEN = ((0, 188, 110), (28, 237, 176))
WHITE = ((220, 210, 200), (255, 255, 255))
BASE_BONUS = ((235, 168, 0), (255, 221, 35))


Vector = tuple[float, ...]


@dataclass(frozen=True)
class RowSample:
    """量化前的标题、数量列投影和奖励图标均色。只保留在当前任务内。"""

    title: Vector
    count: Vector
    colors: Vector

    def key(self) -> str:
        # 保持原缓存格式。概率、按钮、计时和序号不参与。
        title = np.packbits(np.asarray(self.title) > np.float32(3.1)).tobytes().hex()
        count = np.packbits(np.asarray(self.count) > 4.25).tobytes().hex()
        colors = np.rint(np.asarray(self.colors) / 16).astype(np.uint8).tobytes().hex()
        return f"{title}-{colors}-{count}"

    def differences(self, other: RowSample) -> tuple[tuple[float, float], ...]:
        return tuple((max(abs(x - y) for x, y in zip(a, b, strict=True)), dist(a, b))
                     for a, b in ((self.title, other.title), (self.count, other.count),
                                  (self.colors, other.colors)))

    def matches(self, other: RowSample) -> bool:
        # 同时限制单列和整段误差。实拍分布与跨页反例见 tools/measure/work_pages.py。
        return RowHint(self.title, self.colors, self.count).matches(other)


@dataclass(frozen=True)
class RowHint:
    """折边只作下一行的辅助证据。缺数量时要求标题与图标在整表中联合唯一。"""

    title: Vector
    colors: Vector
    count: Vector | None

    def matches(self, other: RowSample) -> bool:
        # 数量被底栏裁掉时，只校验另外两项。不能伪造缺失的数量或把它编入指纹。
        return (vector_matches(self.title, other.title, 0.8, 2.5)
                and vector_matches(self.colors, other.colors, 1.5, 2.2)
                and (self.count is None or counts_match(self.count, other.count)))


def vector_matches(a: Vector, b: Vector, peak: float, total: float) -> bool:
    return max(abs(x - y) for x, y in zip(a, b, strict=True)) <= peak and dist(a, b) <= total


def counts_match(a: Vector, b: Vector) -> bool:
    return vector_matches(a, b, 0.6, 1.25)


@dataclass(frozen=True)
class WorkRow:
    fingerprint: str
    occurrence: int  # 当前屏内同款出现的序号。滚动后的全列表序号由调用方合并。
    status: Status
    reward: str | None
    click: tuple[int, int]
    top: int
    sample: RowSample | None = field(default=None, compare=False, repr=False)
    grade: str | None = None
    # 仅首个完整行可附带其上方残行的数量，不能参与本行身份或生成额外点击目标。
    preceding_count: Vector | None = field(default=None, compare=False, repr=False)


@lru_cache(maxsize=32)
def _template(name: str, side: int = 0) -> np.ndarray:
    path = IMAGE_DIR / (name + ".png")
    image = read_image(path)
    if side and image.shape[:2] != (side, side):
        image = cv2.resize(image, (side, side))
    image.flags.writeable = False
    return image


def _score(area: np.ndarray, name: str, side: int = 0) -> float:
    scores = cv2.matchTemplate(area, _template(name, side), cv2.TM_SQDIFF_NORMED)
    return 1.0 - float(scores.min())


@lru_cache(maxsize=2)
def _art_icons(side: int):
    icons = []
    for name, stem in ART_GOODS.items():
        path = IMAGE_DIR / "market/items" / f"{stem}.png"
        raw = read_image(path, cv2.IMREAD_UNCHANGED)
        icons.append((name, art_variants(raw, ART_SIZES[side])))
    return tuple(icons)


def reward_scores(area: np.ndarray, side: int) -> dict[str, float]:
    scores = {name: _score(area, "goods/" + file, side) for name, file in GOODS.items()}
    for name, variants in _art_icons(side):
        scores[name] = rank_templates(area, ((name, variants),)).score
    return scores


def _reward(area: np.ndarray, side: int) -> str | None:
    hits = [name for name, score in reward_scores(area, side).items() if score >= 0.90]
    return hits[0] if len(hits) == 1 else None


def _valid(image) -> bool:
    return isinstance(image, np.ndarray) and image.shape == (1280, 720, 3) and image.dtype == np.uint8


def _mask(area, rgb):
    low, high = rgb
    return cv2.inRange(area, low[::-1], high[::-1])


def _count(area, rgb) -> int:
    return cv2.countNonZero(_mask(area, rgb))


def row_edges(image: np.ndarray) -> tuple[int, ...]:
    """保留孤立边框，供判定页尾残行。"""
    area = image[216:1160, 251:610]
    white = _mask(area, ((220, 218, 200), (255, 255, 255)))
    lines = np.flatnonzero(np.count_nonzero(white, axis=1) > 310) + 216
    return tuple(lines[np.diff(lines, prepend=0) > 1].tolist())


def row_tops(image: np.ndarray) -> tuple[int, ...]:
    """配对完整上下边框。只剩按钮、标题或部分内容的截断行不返回。"""
    return _complete_tops(row_edges(image))


def _complete_tops(edges: tuple[int, ...]) -> tuple[int, ...]:
    return tuple(top for top, bottom in zip(edges, edges[1:]) if 139 <= bottom - top <= 143)


def has_trailing_partial(image: np.ndarray, rows: tuple[WorkRow, ...]) -> bool:
    """只有最后一行的下边框也是最后一条可见边框，才允许继续核对是否到底。

    顶部残行不会影响判断。无有效完整行或本帧边框与行顶不符时也阻止判底。
    """
    if not _valid(image) or not rows:
        return True
    edges = row_edges(image)
    top = rows[-1].top
    return len(edges) < 2 or edges[-2] != top or not 139 <= edges[-1] - top <= 143


def row_counts(row: np.ndarray) -> tuple[int, int, int, int, int]:
    button, bar = row[51:93, 495:609], row[100:124, 287:475]
    return (_count(button, ORANGE), _count(button, GOLD), _count(bar, GRAY),
            _count(bar, GREEN), _count(button, WHITE))


def clock_score(row: np.ndarray) -> float:
    return _score(row[93:131, 248:283], "work_dispatch/clock")


def _status(row: np.ndarray) -> Status:
    if clock_score(row) < 0.92:
        return "unknown"
    orange, gold, gray, green, white = row_counts(row)
    if orange >= 3100 and gray >= 2800:
        return "available"
    if gold >= 3100 and green >= 2800:
        return "completed"
    if white >= 3100 and gray + green >= 2800:
        return "running"
    return "unknown"


def _projection(area: np.ndarray, floor: int, scale: int) -> Vector:
    """白字的竖向投影减弱滚动造成的亚像素纵向位移。每两列合并。"""
    ink = np.clip((area.min(axis=2).astype(np.float32) - floor) / scale, 0, 1)
    columns = ink.sum(axis=0).reshape(-1, 2).mean(axis=1)
    return tuple(columns.tolist())


def _count_projection(row: np.ndarray) -> Vector:
    return _projection(row[101:119, 121:217], 90, 120)


def _preceding_count(image: np.ndarray, edges: tuple[int, ...], first: int) -> Vector | None:
    """#8 末屏只露出上一行的下边框和数量。按实测行高还原位置，避开顶部渐隐区。"""
    if edges[1] != first:
        return None
    top = edges[0] - 141
    if first - top not in range(162, 167) or top + 101 < 226:
        return None
    return _count_projection(image[top:edges[0]])


def _hint(row: np.ndarray) -> RowHint:
    return RowHint(_projection(row[15:49, 260:600], 60, 150),
                   tuple(row[34:95, 134:204].mean(axis=(0, 1)).tolist()),
                   _count_projection(row) if len(row) >= 119 else None)


def _sample(row: np.ndarray) -> RowSample:
    hint = _hint(row)
    if hint.count is None:
        raise ValueError("完整行缺少数量区")
    return RowSample(hint.title, hint.count, hint.colors)


def trailing_sample(image: np.ndarray, rows: tuple[WorkRow, ...]) -> RowHint | None:
    """截断行仅用于判别跨页重叠。标题、奖励图标必须完整可见，永不生成点击框。"""
    if not rows or not _valid(image):
        return None
    edges = row_edges(image)
    if not edges or edges[-1] - rows[-1].top not in range(162, 167):
        return None
    top = edges[-1]
    # 第 35 组可见完整的三项内容，第 37 组可见标题、图标，数量区域被遮挡。
    return _hint(image[top:min(1160, top + 119)]) if top + 95 <= 1160 else None


def read_rows(image: np.ndarray) -> tuple[WorkRow, ...]:
    if not _valid(image) or (
        _score(image[35:125, 5:75], "work/title") < 0.92
        or _score(image[145:205, 240:299], "work/reset") < 0.92
        or _score(image[1174:1250, :87], "navigation/back") < 0.92
    ):
        return ()
    seen: Counter[str] = Counter()
    rows = []
    edges = row_edges(image)
    for top in _complete_tops(edges):
        row = image[top:top + 141]
        sample = _sample(row)
        key = sample.key()
        rows.append(WorkRow(key, seen[key], _status(row), _reward(row[24:101, 130:208], 52),
                            (552, top + 71), top, sample, readouts.grade(row[16:25, 175:215]),
                            preceding_count=_preceding_count(image, edges, top) if not rows else None))
        seen[key] += 1
    return tuple(rows)


def crop_reward(image: np.ndarray, top: int) -> np.ndarray:
    """复制一个完整可见行的图标。离开源帧或复用控制器缓冲区后仍可比较。"""
    if not _valid(image) or top not in row_tops(image):
        raise ValueError("没有对应的完整打工行")
    return image[top + 35:top + 87, 143:195].copy()


def reward_similarity(crop: np.ndarray, team_image: np.ndarray) -> float:
    """只在队伍页第二个奖励区域找同图案，不能把第一格的固定贴纸当作目标。"""
    if (not isinstance(crop, np.ndarray) or crop.shape != (52, 52, 3)
            or crop.dtype != np.uint8 or not _valid(team_image)):
        return 0.0
    scores = cv2.matchTemplate(team_image[1069:1139, 205:281], cv2.resize(crop, (46, 46)),
                               cv2.TM_SQDIFF_NORMED)
    return 1.0 - float(scores.min())


def matches_reward(crop: np.ndarray, team_image: np.ndarray) -> bool:
    return _team_page(team_image) and reward_similarity(crop, team_image) >= 0.90


def bonus_area(image: np.ndarray, x: int, y: int, *, extra: bool) -> int:
    """以黄色槽的中心为基准，测两块固定间距的独立 RGB 连通区。"""
    x += 19 if extra else 0
    mask = _mask(image[y-14:y+14, x-9:x+10], GREEN if extra else BASE_BONUS)
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    return int(stats[1:, cv2.CC_STAT_AREA].max(initial=0))


def bonus_areas(image: np.ndarray, *, extra: bool, offset=0) -> tuple[int, ...]:
    return tuple(bonus_area(image, x, 789 + offset, extra=extra) for x in (96, 207, 317, 428, 539))


def _arrows(areas: tuple[int, ...]) -> frozenset[int] | None:
    if any(12 < size < 70 or size > 130 for size in areas):
        return None
    return frozenset(i for i, size in enumerate(areas) if size >= 70)


def occupied_slots(image: np.ndarray, base: tuple[int, ...], extra: tuple[int, ...],
                   offset: int = 0) -> tuple[int, ...] | None:
    """确认每个槽位。仅图标消失、仅无加号、或空槽出现加成都不足以认定队伍。"""
    plus = [_score(image[705+offset:741+offset, x-18:x+18], "work_dispatch/empty")
            for x in (139, 249, 360, 471, 581)]
    icons = [cv2.cvtColor(image[605+offset:632+offset, x-13:x+14], cv2.COLOR_BGR2HSV)
             for x in (100, 210, 321, 431, 542)]
    slots = []
    for index, (score, icon) in enumerate(zip(plus, icons, strict=True)):
        occupied = np.count_nonzero(icon[:, :, 1] > 100) >= 180
        if score < 0.90 and occupied:
            slots.append(index)
        elif score <= 0.93 or occupied or max(base[index], extra[index]) > 12:
            return None
    return tuple(slots)


def _members(image: np.ndarray, base: tuple[int, ...], extra: tuple[int, ...]) -> int | None:
    slots = occupied_slots(image, base, extra)
    if slots is None:
        return None
    total = len(slots)
    button = image[1188:1234, 376:529]
    if total == 0 and _count(button, GRAY) > 4600:
        return 0
    if total and _count(button, ORANGE) > 4600:
        return total
    return None


def bar_offset(image: np.ndarray, y: int) -> tuple[int, float]:
    """返回分隔栏相对稳定位置的垂直偏移和相似度。入场时可能仍在移动。"""
    template = _template("work_dispatch/bar")
    radius = 8
    strip = image[y-radius:y+template.shape[0]+radius, 228:384]
    score, _, (_, top), _ = cv2.minMaxLoc(cv2.matchTemplate(strip, template, cv2.TM_SQDIFF_NORMED))
    return top - radius, 1.0 - score


def _team_page(image: np.ndarray) -> bool:
    return (
        _valid(image)
        and _score(image[35:125, 5:75], "work_dispatch/dim_title") >= 0.92
        and all(abs(delta) <= 1 and score >= 0.98 for delta, score in
                (bar_offset(image, y) for y in (550, 868, 997)))
        and _score(image[1174:1250, :87], "navigation/back") >= 0.92
    )


def condition_patch(image: np.ndarray) -> np.ndarray | None:
    """对未建模板的加成条件保留一次局部参照。空白帧、遮挡和淡入不能建表。"""
    if not _valid(image):
        return None
    # 空队和成队先确认三条分隔栏。对局部参照再消除一像素的渲染偏移。
    delta, score = bar_offset(image, 868)
    if abs(delta) > 1 or score < 0.98:
        return None
    area = image[920+delta:975+delta, 225:415]
    if cv2.cvtColor(area, cv2.COLOR_BGR2GRAY).std() < 20:
        return None
    return area.copy()


def condition_similarity(previous: np.ndarray, current: np.ndarray) -> float:
    """仅比较同一行同一编队状态，分数范围见 measure_work_dispatch.py --conditions。"""
    if previous.shape != current.shape or previous.dtype != current.dtype:
        return 0.0
    return 1.0 - float(cv2.matchTemplate(previous, current, cv2.TM_SQDIFF_NORMED)[0, 0])


def condition_scores(image: np.ndarray, offset=0) -> dict[str, float]:
    return {name: _score(image[920+offset:975+offset, 125:655], "work_dispatch/" + name)
            for name in ("four", "fighter", "wood", "support", "disrupt", "guard", "healer", "fire")}


def condition_key(image: np.ndarray, offset=0) -> str | None:
    matched = [k for k, score in condition_scores(image, offset).items() if score >= 0.93]
    return matched[0] if len(matched) == 1 else None


def _prizes(image: np.ndarray, *, preview: bool) -> tuple[Prize, ...]:
    """仅计完整可见的格子。编队后按新的整行重读，概率变化不叠加。"""
    result = []
    # 派遣只核对固定格和主奖格。额外格和概率留给离线预览。
    for i, x in enumerate(readouts.CENTERS if preview else readouts.CENTERS[:2]):
        strip, chance, amount = readouts.fields(image, i)
        grade = readouts.grade(strip)
        if i >= 2 and grade is None:
            break
        icon = _reward(image[1069:1139, x-38:x+38], 46)
        rate = readouts.classify("chance", chance) if preview else None
        number = readouts.classify("amount", amount)
        result.append(Prize(icon, grade, int(rate) if rate else None, int(number) if number else None))
    return tuple(result)


def read_team(image: np.ndarray, read_condition=None, *, preview=True) -> TeamInfo | None:
    if not _team_page(image):
        return None
    condition = condition_key(image)
    matched, count = readouts.progress(image)
    green = readouts.condition_color(image)
    yellow, special = (bonus_areas(image, extra=flag) for flag in (False, True))
    members = _members(image, yellow, special)
    base = _arrows(yellow) if members else None
    extra = _arrows(special) if members else None
    if (not condition or count is None or matched is None) and read_condition:
        supplement = read_condition(readouts.CONDITION_ROI)
        if supplement is not None:
            need, actual = supplement
            if (condition and condition != need.kind or count and count != need.count
                    or actual is not None and matched is not None and actual != matched):
                return None
            condition, count = need.kind, need.count
            if actual is not None and matched is None:
                if green is None or green == (actual >= count):
                    matched = actual
    return TeamInfo(
        need=Requirement(condition, count),
        members=members,
        base=len(base) if base is not None else None,
        extra=len(extra) if extra is not None else None,
        paired=len(base & extra) if base is not None and extra is not None else None,
        green=green,
        matched=matched,
        prizes=_prizes(image, preview=preview),
    )

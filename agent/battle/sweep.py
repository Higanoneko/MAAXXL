"""速通批次的纯计算。界面上的次数、费用、余额和手填上限必须彼此兼容。"""
from __future__ import annotations

from dataclasses import dataclass, replace
import re

import numpy as np

from battle.material import AMOUNT, verified_cost, verified_standard_cost

# tools/measure/sweep_batch.py 的 1/12、2/12、6/12、11/12、12/12 及 1/3～3/3。
LEFT, RIGHT, TRACK_Y = 227, 491, 709
MAX_ADJUSTMENTS = 2
RATIO = re.compile(r"([1-9][0-9]{0,2})/([1-9][0-9]{0,2})")
INSPECTORS = frozenset({"SweepInspect", "EventFarmInspect", "MaterialWorkshopInspect",
                        "MaterialGymInspect", "StoryHardInspect"})
MATERIAL = frozenset({"MaterialWorkshopInspect", "MaterialGymInspect", "StoryHardInspect"})
ENERGY_WIDTHS = (44, 38)


def number_roi(frame, area: tuple[int, int, int, int]) -> list[int] | None:
    """只截右边一组亮色数字。标题与数字一起居中，切换语言后起点会移动。"""
    x, y, w, h = area
    if frame.shape[:2] != (1280, 720):
        return None
    # 避开轨道、按钮边缘。费用闪电的蓝紫轮廓与白色数字分开。
    columns = np.flatnonzero((frame[y+3:y+h-3, x:x+w].min(axis=2) > 160).any(axis=0))
    if not columns.size:
        return None
    spaces = np.flatnonzero(np.diff(columns) > 6)
    left = int(columns[spaces[-1] + 1] if spaces.size else columns[0])
    right = int(columns[-1])
    if left < 6 or right >= w - 6:
        return None
    return [x + left - 6, y, right - left + 13, h]


def energy_roi(frame, area: tuple[int, int, int, int], *, width: int) -> list[int] | None:
    """1/1 面板体力靠右。最窄框左侧须留出空白，避免只读出三位数的末两位。"""
    x, y, w, h = area
    if frame.shape[:2] != (1280, 720) or width not in ENERGY_WIDTHS or w < width:
        return None
    light = frame[y:y+h, x:x+w].min(axis=2) > 160
    if not light.any() or light[:, :w - min(ENERGY_WIDTHS) + 3].any():
        return None
    return [x + w - width, y, width, h]


def slider_x(count: int, maximum: int) -> int:
    if not 1 <= count <= maximum:
        raise ValueError("次数不在滑条范围内")
    return RIGHT if maximum == 1 else LEFT + round((count - 1) * (RIGHT - LEFT) / (maximum - 1))


@dataclass(frozen=True)
class Panel:
    origin: str
    count: int
    maximum: int
    before: tuple[int, ...]
    after: tuple[int, ...]

    @property
    def available(self) -> int:
        return min(self.maximum, self.before[0] // (20 if self.origin in MATERIAL else 10), *self.before[1:])


def priced_counts(origin: str, ratio: str, total: str) -> tuple[int, int] | None:
    match = RATIO.fullmatch(ratio)
    if origin not in INSPECTORS or not match or not AMOUNT.fullmatch(total):
        return None
    count, maximum = map(int, match.groups())
    material = origin in MATERIAL
    if count > maximum or (material and maximum > 3):
        return None
    if int(total.replace(",", "")) != (20 if material else 10) * count:
        return None
    return count, maximum


def parse_panel(origin: str, ratio: str, total: str, balances: list[str]) -> Panel | None:
    counts = priced_counts(origin, ratio, total)
    if not counts:
        return None
    count, maximum = counts
    verify = verified_cost if origin in MATERIAL else verified_standard_cost
    if not verify(balances, count):
        return None
    values = tuple(int(v.replace(",", "")) for v in balances)
    return Panel(origin, count, maximum, values[::2], values[1::2])


@dataclass(frozen=True)
class Selection:
    panel: Panel
    target: int
    # FarmReserve 已占本批首场。一次确认 N 场，余下 N-1 也从同一个上限扣除。
    limit: int
    adjustments: int = 0

    @property
    def ready(self) -> bool:
        return self.panel.count == self.target

    @property
    def next_limit(self) -> int:
        return self.limit - (self.target - 1)

    @property
    def route(self) -> str:
        if self.ready:
            return "BatchReady"
        return "BatchMax" if self.target == self.panel.maximum else "BatchSlide"

    def recheck(self, panel: Panel) -> Selection | None:
        if panel != replace(self.panel, count=panel.count, after=panel.after):
            return None
        if not self.ready and self.adjustments < MAX_ADJUSTMENTS:
            updated = replace(self, panel=panel, adjustments=self.adjustments + 1)
            if updated.ready or updated.adjustments < MAX_ADJUSTMENTS:
                return updated
        return None


def select_batch(panel: Panel, limit: int, reserved: int, spent: int) -> Selection | None:
    """跨速通和逐场共用已配置的 FarmReserve。三列窗口还须遵守每日最多三场。"""
    if reserved < 1 or limit < reserved or spent < 0:
        return None
    if panel.origin in MATERIAL:
        limit = min(limit, reserved - 1 + 3 - spent)
    target = min(panel.available, limit - reserved + 1)
    return Selection(panel, target, limit) if target > 0 else None

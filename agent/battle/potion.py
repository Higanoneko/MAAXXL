"""只处理推关补给的数量关系。界面定位、选药、确认和返回都在 Pipeline。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import re


GAINS = {"Small": 10, "Large": 60}
PORTALS = {
    "StoryPotionMainOpen": "BattleLevelArrow", "StoryPotionEventOpen": "BattleEventHeader",
    "StoryPotionContinueMain": "BattleLevelArrow", "StoryPotionContinueEvent": "BattleEventHeader",
}
NUMBER = re.compile(r"0|[1-9][0-9]{0,2}")
BALANCE = re.compile(r"([1-9][0-9]{0,2})/([1-9][0-9]{0,2})")


@dataclass(frozen=True)
class Refill:
    kind: str
    portal: str
    stock: int
    energy: int
    after: int


def check_cost(portal: str, selected: Sequence[str], small_visible: bool, gem: bool,
               digits: Sequence[str]) -> Refill | None:
    """四个数须同帧，且只允许 10 体力关缺体力时用一瓶。"""
    if portal not in PORTALS or gem or len(selected) != 1 or selected[0] not in GAINS:
        return None
    kind = selected[0]
    if small_visible != (kind == "Small"):
        return None
    if len(digits) != 4 or any(not isinstance(x, str) or not NUMBER.fullmatch(x) for x in digits):
        return None
    stock, remaining, energy, after = map(int, digits)
    if stock - remaining != 1 or energy >= 10 or after - energy != GAINS[kind]:
        return None
    return Refill(kind, portal, stock, energy, after)


def restored(refill: Refill | None, balance: str) -> bool:
    """只在右上角当前体力与补给预览完全相等时继续。"""
    if refill is None or not isinstance(balance, str) or not (match := BALANCE.fullmatch(balance)):
        return False
    current, limit = map(int, match.groups())
    return current == refill.after and 10 <= current <= limit

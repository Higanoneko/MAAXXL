"""单项打工的伙伴选择。只读本次选人页，概率和账号库存不参与排序。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .offers import CLASSES, ELEMENTS, RARITIES, STARS, WORK_RARITIES, Requirement

SLOTS = 5


@dataclass(frozen=True, slots=True)
class Candidate:
    role: str | None
    element: str | None
    rarity: str | None
    yellow: bool
    special: bool

    @property
    def worker(self) -> bool:
        """可有打工被动的稀有度。实际能否加成还要看本次卡面的箭头。"""
        return self.rarity in WORK_RARITIES

    @property
    def base(self) -> bool:
        return self.worker and self.yellow

    @property
    def double(self) -> bool:
        return self.base and self.special

    def matches(self, kind: str | None) -> bool:
        if kind in CLASSES:
            return self.role == kind
        if kind in ELEMENTS:
            return self.element == kind
        if kind in STARS:
            # 规划统一假定满星，送出前另验任务绿字。
            return True
        if kind in RARITIES:
            return self.rarity in RARITIES and RARITIES.index(self.rarity) >= RARITIES.index(kind)
        return kind == "any"


def reserve_cost(card: Candidate, upcoming: Iterable[Requirement]) -> int:
    """只有加成相同才为后续队伍保留指定职业、属性或较高门槛伙伴。"""
    return sum(need.count or 0 for need in upcoming
               if need.kind not in (*STARS, "any", "M", "L") and card.matches(need.kind))


def choose(need: Requirement, cards: tuple[Candidate, ...],
           upcoming: tuple[Requirement, ...] = (), *,
           sticker_only: frozenset[int] = frozenset()) -> tuple[int, ...]:
    """每个伙伴最多一次。保留各 (已用槽, 已满足人数) 的最优前缀，最多 36 个状态。

    先满足条件，再比双箭头、黄箭头，收益相同时尽量少用 XL、XXL 补位。
    完全同分时少占后队人选，再多保留通用贴纸被动。提交仍要看实际绿字。
    """
    if need.kind is None or need.count is None:
        return ()
    plans = {(0, 0): ((0, 0, 0, 0, 0), ())}
    for index, card in enumerate(cards):
        adds = int(card.matches(need.kind))
        if not (adds or card.base):
            continue
        cost = reserve_cost(card, upcoming)
        for (used, count), ((dual, yellow, free, spare, sticky), chosen) in tuple(plans.items()):
            if used == SLOTS or (not card.base and count == need.count):
                continue
            key = used + 1, min(need.count, count + adds)
            score = (dual + card.double, yellow + card.base, free - int(not card.worker),
                     spare - cost, sticky + int(card.base and index in sticker_only))
            if key not in plans or score > plans[key][0]:
                plans[key] = score, (*chosen, index)
    possible = [(score, -used, chosen) for (used, count), (score, chosen) in plans.items()
                if count == need.count]
    return max(possible)[2] if possible else ()

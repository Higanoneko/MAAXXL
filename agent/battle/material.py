"""速通前后余额校验。传入体力、速通券和可选的第三列机会，每列先上后下。"""

from __future__ import annotations

import re
from collections.abc import Sequence

AMOUNT = re.compile(r"0|[1-9][0-9]{0,5}|[1-9][0-9]{0,2},[0-9]{3}")
FIELDS = ("Energy", "Pass", "Entry")
REQUIRED = (20, 1, 1)
SUBMISSIONS = frozenset({"MaterialWorkshopConfirm", "MaterialGymConfirm",
                         "BattleWorkshopStart", "BattleGymStart", "StoryHardStart", "StoryHardConfirm"})


def remaining_matches(initial: int | None, current: str, spent: int) -> bool:
    """每场须比开局少一张。回到旧图、数量增加、跨日刷新都不能据此继续。"""
    if current not in ("1", "2", "3") or not 0 <= spent < 3:
        return False
    if initial is None:
        return spent == 0
    return 1 <= initial <= 3 and int(current) + spent == initial


def _matches(texts: Sequence[str], expected: tuple[int, ...]) -> bool:
    if len(texts) != 2 * len(expected) or any(not isinstance(s, str) or not AMOUNT.fullmatch(s) for s in texts):
        return False
    amounts = [int(s.replace(",", "")) for s in texts]
    return tuple(a - b for a, b in zip(amounts[::2], amounts[1::2], strict=True)) == expected


def verified_cost(texts: Sequence[str], count: int = 1) -> bool:
    """三列面板，每场只允许 20 体力、1 张速通券和 1 次关卡机会。"""
    return (type(count) is int and 1 <= count <= 3
            and _matches(texts, tuple(unit * count for unit in REQUIRED)) and texts[4] in ("1", "2", "3"))


def verified_standard_cost(texts: Sequence[str], count: int = 1) -> bool:
    """两列面板，每场只允许 10 体力和 1 张速通券。"""
    return type(count) is int and 1 <= count <= 999 and _matches(texts, (10 * count, count))

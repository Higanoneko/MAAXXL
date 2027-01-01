"""活跃度达标与末档宝箱是否已领是两个独立结果。"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import re

GOALS = {"Daily": 100, "Weekly": 1000}


@dataclass(frozen=True)
class Activity:
    current: int
    goal: int
    chest: str

    @property
    def completed(self) -> bool:
        return self.current >= self.goal

    def report(self) -> dict:
        return {**asdict(self), "completed": self.completed}

def assess(period: str, current: str, goal: str, *, green: bool, locked: bool,
           checked: bool, glowing: bool) -> Activity | None:
    """先核对当前数和末档数，再核对同帧宝箱。数字不能被另一页签的末档覆盖。"""
    if goal != str(GOALS[period]) or not re.fullmatch(r"0|[1-9][0-9]{0,3}", current):
        return None
    value, limit = int(current), int(goal)
    if value < limit:
        if not locked or green or checked or glowing:
            return None
        return Activity(value, limit, "locked")
    if not green or locked or checked == glowing:
        return None
    return Activity(value, limit, "claimed" if checked else "claimable")

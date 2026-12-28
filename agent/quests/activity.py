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

    def summary(self, period: str, locale: str) -> str:
        labels, states, fmt = MESSAGES.get(locale.lower().replace("-", "_"), MESSAGES["zh_cn"])
        name = labels[0 if period == "Daily" else 1]
        return fmt.format(name, self.current, self.goal, states[self.chest])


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


MESSAGES = {
    "zh_cn": (("每日", "每周"), {"claimed": "已完成，末档奖励已领", "claimable": "已完成，末档奖励可领",
                              "locked": "尚未满档"}, "{0}活跃度 {1}/{2}，{3}"),
    "zh_tw": (("每日", "每週"), {"claimed": "已完成，末檔獎勵已領", "claimable": "已完成，末檔獎勵可領",
                              "locked": "尚未滿檔"}, "{0}活躍度 {1}/{2}，{3}"),
    "en_us": (("Daily", "Weekly"), {"claimed": "Complete, final reward claimed",
                                   "claimable": "Complete, final reward ready", "locked": "Goal pending"},
              "{0} activity {1}/{2}. {3}."),
    "ja_jp": (("デイリー", "ウィークリー"), {"claimed": "達成、最終報酬受取済み",
                                      "claimable": "達成、最終報酬受取可能", "locked": "未達成"},
              "{0}活躍度 {1}/{2}、{3}"),
    "ko_kr": (("일일", "주간"), {"claimed": "목표 달성, 최종 보상 수령 완료",
                            "claimable": "목표 달성, 최종 보상 수령 가능", "locked": "미달성"},
              "{0} 활동도 {1}/{2} · {3}"),
}

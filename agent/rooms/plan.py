"""一次任务内的选舱和换人决策。只返回已声明的 Pipeline 分支。"""

from __future__ import annotations

from dataclasses import dataclass, field

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from rooms.vision import Card


@dataclass(frozen=True)
class Room:
    number: int
    status: str  # active / max / empty / locked
    level: int | None = None


def card_target(rooms, fixed: int, accelerated: set[int], *, daily=False) -> tuple[str, int]:
    """优先首个可抽牌舱。日常最后一舱若两种状态下都应入选，就直接进入使用流程。"""
    active = [room for room in rooms if room.status == "active"]
    if fixed:
        if any(r.number == fixed for r in active):
            return "SessionPlanUse", fixed
        return "SessionNoRoom", 0
    if not active:
        return "SessionNoRoom", 0
    pending = [r.number for r in active if r.number not in accelerated]
    ranked = len(active) == 1 or all(r.level is not None for r in active)
    if pending and (not daily or len(pending) > 1 or not ranked):
        return "SessionPlanProbe", pending[0]
    if not ranked:
        return "SessionPlanUnknownRank", 0
    best = min(active, key=lambda r: (r.level or 0, r.number))
    if pending and best.number != pending[0]:
        return "SessionPlanProbe", pending[0]
    return "SessionPlanUse", best.number


def same_card(a: Card | None, b: Card) -> bool:
    return a is not None and a.x == b.x and abs(a.y - b.y) <= 4 and a.level < 5 and b.level < 5


def same_roster_card(left: tuple, right: tuple) -> bool:
    # 名单只上下滑。56、58 两屏同列样本中，同一伙伴的色块距离 0～1，异人最小 8。
    return left[0] == right[0] and sum(abs(a-b) for a, b in zip(left[2], right[2])) <= 5


@dataclass
class Plan:
    fixed: int
    manage: bool
    rooms: tuple[Room, ...] = ()
    target: int = 0
    accelerated: set[int] = field(default_factory=set)
    configuring: bool = False
    pick: Card | None = None
    pages: set[tuple] = field(default_factory=set)
    turns: int = 0
    changes: int = 0
    no_candidate: bool = False
    roster: list[tuple] = field(default_factory=list)
    spare: bool = False
    release_requested: bool = False
    after_release: bool = False
    submitted: bool = False

    def __post_init__(self):
        if type(self.fixed) is not int or self.fixed not in range(4):
            raise ValueError("房间选项无效")

    def list_ready(self, rooms: tuple[Room, ...]) -> bool:
        """滑入动画和提交后的旧帧只允许继续观察，不能推进或重复操作。"""
        if tuple(r.number for r in rooms) != (1, 2, 3):
            return False
        if any(r.status not in {"active", "empty", "max", "locked"} for r in rooms):
            return False
        before = tuple(r.status for r in self.rooms)
        after = tuple(r.status for r in rooms)
        if not self.submitted:
            return not (self.accelerated or self.spare) or before == after
        if len(before) != 3:
            return False
        changed = [i for i in range(3) if before[i] != after[i]]
        if len(changed) != 1:
            return False
        i = changed[0]
        if self.after_release:
            return i + 1 == self.target and before[i] == "max" and after[i] == "active"
        return before[i] == "empty" and after[i] == "active"

    def on_list(self, rooms: tuple[Room, ...]) -> str:
        if not self.list_ready(rooms):
            raise ValueError("三舱状态未确认，禁止继续或重复提交")
        if self.submitted:
            self.changes += 1
            self.accelerated.clear()
            self.submitted = self.after_release = self.release_requested = self.spare = False
            self.roster.clear()
        self.rooms = rooms
        self.configuring = self.manage and not self.no_candidate and self.changes < 3
        if self.configuring:
            self.pages.clear()
            self.turns = 0
            self.pick = None
            # 游戏有空舱时才允许打开配置。先补位，再处理仍然需要替换的 MAX。
            if any(r.status == "empty" for r in rooms):
                return "SessionPlanSetup"
            target = next((r.number for r in rooms if r.status == "max"), None)
            if target:
                self.target = target
                return "SessionPlanRelease" if self.spare else "SessionPlanRoster"
        self.configuring = False
        if not self.manage and self.accelerated and all(
                r.status != "active" or r.number in self.accelerated for r in rooms):
            return "SessionPlanAllFull"
        route, self.target = card_target(rooms, self.fixed, self.accelerated, daily=self.manage)
        return route

    def on_roster(self, candidates: tuple, key: tuple) -> str:
        if not self.configuring or self.spare or self.after_release or not self.target:
            raise ValueError("缺少待更换的 MAX 舱")
        for card in candidates:
            if not any(same_roster_card(card, seen) for seen in self.roster):
                self.roster.append(card)
        # 伙伴页也会列出已派到培欲室的伙伴。按最保守情况扣除所有未满的在岗人数。
        if len(self.roster) > sum(r.status == "active" for r in self.rooms):
            self.spare = True
            return "SessionRosterBack"
        if not key or key in self.pages or len(self.pages) >= 40:
            self.no_candidate = True
            return "SessionRosterEnd"
        self.pages.add(key)
        return "SessionRosterScroll"

    def on_picker(self, status: str, candidates: tuple[Card, ...], key: tuple) -> str:
        if not self.configuring or self.submitted:
            raise ValueError("当前未获准更换伙伴")
        if status != "empty":
            if self.after_release:
                raise ValueError("未确认清洁完成")
            if self.turns >= 3:
                self.no_candidate = True
                return "SessionPlanCancel"
            self.turns += 1
            return "SessionPlanTurn"
        self.pick = next((c for c in candidates if c.eligible), None)
        if self.pick is not None:
            return "SessionPlanPick"
        if not key or key in self.pages or len(self.pages) >= 40:
            if self.after_release:
                raise ValueError("已解除 MAX，但未再找到可用候选")
            self.no_candidate = True
            return "SessionPlanCancel"
        self.pages.add(key)
        return "SessionPlanScroll"

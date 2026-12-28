"""打工报价和编队回执。仅消费画面已经确认的奖励格，不推算隐藏格或伙伴库存。"""

from __future__ import annotations

from dataclasses import dataclass

TICKETS = ("特卖型录", "观光工坊入场券")
STICKER = "好宝宝贴纸"
ELEMENTS = ("fire", "water", "wood")
CLASSES = ("fighter", "guard", "healer", "support", "disrupt")
RARITIES = ("M", "L", "XL", "XXL")
STARS = ("one", "two", "three", "four", "five")
KINDS = (*ELEMENTS, *CLASSES, *STARS, "any", *RARITIES)
GRADES = ("gold", "purple", "blue", "green")


@dataclass(frozen=True, slots=True)
class Requirement:
    kind: str | None = None
    count: int | None = None

    def __post_init__(self):
        if self.kind is not None and self.kind not in KINDS:
            raise ValueError(f"未知打工条件 {self.kind!r}")
        if self.count is not None and (type(self.count) is not int or not 1 <= self.count <= 5):
            raise ValueError("打工条件人数必须在 1～5 之间")


@dataclass(frozen=True, slots=True)
class Prize:
    name: str | None
    grade: str | None
    chance: int | None
    amount: int | None

    def __post_init__(self):
        if self.grade is not None and self.grade not in GRADES:
            raise ValueError(f"未知奖励框 {self.grade!r}")
        if self.chance is not None and (type(self.chance) is not int or not 0 <= self.chance <= 100):
            raise ValueError("概率必须是 0～100 的百分数")
        if self.amount is not None and (type(self.amount) is not int or self.amount <= 0):
            raise ValueError("数量必须为正整数")

    @property
    def tier(self) -> int:
        # 两种票和贴纸只计一次，无论外框是什么颜色。
        if self.name in TICKETS:
            return 0
        if self.name == STICKER:
            return 1
        return {"gold": 2, "purple": 3}.get(self.grade, 4)

    @property
    def hundredths(self) -> int | None:
        if self.chance is None or self.amount is None:
            return None
        return self.chance * self.amount


@dataclass(frozen=True, slots=True)
class TeamInfo:
    need: Requirement
    members: int | None
    base: int | None
    extra: int | None
    matched: int | None
    prizes: tuple[Prize, ...]

    @property
    def formed(self) -> bool | None:
        return None if self.members is None else self.members > 0

    @property
    def four_star(self) -> bool | None:
        return None if self.need.kind is None else self.need.kind == "four"

    @property
    def reward(self) -> str | None:
        return self.prizes[1].name if len(self.prizes) >= 2 else None

    @property
    def eligible(self) -> bool:
        # 一人也可出发。没有证据的槽位或加成不能当作 0。
        return (type(self.members) is int and 1 <= self.members <= 5
                and all(type(n) is int and 0 <= n <= self.members for n in (self.base, self.extra))
                and (self.matched is None or type(self.matched) is int and 0 <= self.matched <= self.members)
                and self.has_core_rewards)

    @property
    def has_core_rewards(self) -> bool:
        return len(self.prizes) >= 2 and all(p.name or p.grade for p in self.prizes[:2])

    def matches_empty(self, empty: TeamInfo) -> bool:
        """人员改变概率和额外格，不能改变任务条件、保底或主奖的内容和件数。"""
        if (empty.formed is not False or self.need != empty.need or len(empty.prizes) != 2
                or not self.has_core_rewards):
            return False
        return all((a.name, a.grade, a.amount) == (b.name, b.grade, b.amount)
                   for a, b in zip(self.prizes[:2], empty.prizes, strict=True))


def expected(prizes: tuple[Prize, ...], name: str) -> int | None:
    """百分之一件为单位。相同额外格各自计算，任何缺读都不伪造精度。"""
    values = [p.hundredths for p in prizes if p.name == name]
    return sum(values) if None not in values else None


def condition_name(kind: str | None) -> str:
    if kind in STARS:
        return f"{STARS.index(kind) + 1} 星以上"
    if kind in RARITIES:
        return f"{kind} 以上"
    return {"wood": "木属性", "fire": "火属性", "water": "水属性", "healer": "治疗",
            "fighter": "战士", "support": "辅助", "guard": "守护", "disrupt": "妨碍",
            "any": "任意伙伴"}.get(kind, "未知条件")


def prize_name(prize: Prize) -> str:
    return prize.name or {"gold": "金框", "purple": "紫框", "blue": "蓝框", "green": "绿框"}.get(prize.grade, "普通")

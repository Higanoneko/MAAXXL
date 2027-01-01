"""打工报价和编队回执。仅消费画面已经确认的奖励格，不推算隐藏格或伙伴库存。"""

from __future__ import annotations

from dataclasses import dataclass, field

TICKETS = ("特卖型录", "观光工坊入场券", "征才广告")
CARDS = ("培欲房卡", "困难模式入场券", "健身中心入场券")
STICKER = "好宝宝贴纸"
BELLS_AND_GEMS = ("金酒铃", "银酒铃", "虹石")
NAMED_TIERS = (TICKETS, (STICKER,), CARDS, BELLS_AND_GEMS)
PRIORITY = {name: i for i, group in enumerate(NAMED_TIERS) for name in group}
# 其他已识别的入场券排在健身之后。换档时，入场券兜底与档内顺序一起移动。
CARD_TIER = NAMED_TIERS.index(CARDS)
ORDERED_TIERS = frozenset((NAMED_TIERS.index(TICKETS), CARD_TIER))
# 贴纸与券按份数比较，酒铃和虹石同档且不设兑换率。
UNIT_TIERS = ORDERED_TIERS | {PRIORITY[STICKER]}
# 兼容历史测量结果中的旧名。新识别统一使用游戏物品表原名。
ALIASES = {"培欲卡": "培欲房卡", "培育券": "培欲房卡", "金铃铛": "金酒铃", "银铃铛": "银酒铃"}
ELEMENTS = ("fire", "water", "wood")
CLASSES = ("fighter", "guard", "healer", "support", "disrupt")
WORK_RARITIES = ("M", "L")
RARITIES = (*WORK_RARITIES, "XL", "XXL")
STARS = ("one", "two", "three", "four", "five")
KINDS = (*ELEMENTS, *CLASSES, *STARS, "any", *RARITIES)
GRADES = ("gold", "purple", "blue", "green")
FRAME_TIERS = {grade: i for i, grade in enumerate(GRADES, start=len(NAMED_TIERS))}
TIER_COUNT = len(NAMED_TIERS) + len(FRAME_TIERS)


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
    # 只供离线奖励预览。数值动画或缺读不改变打工身份及派遣授权。
    chance: int | None = field(compare=False)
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
        # 物品优先于框色。未识别到品名和框色的格子不给任何档位加分。
        name = ALIASES.get(self.name, self.name)
        if name in PRIORITY:
            return PRIORITY[name]
        if name and name.endswith("入场券"):
            return CARD_TIER
        return FRAME_TIERS.get(self.grade, TIER_COUNT)

    @property
    def rank(self) -> tuple[int, int]:
        """档位和档内顺序共用一把排序键，未指定顺序的同档物品平级。"""
        tier = self.tier
        if tier in ORDERED_TIERS:
            names = NAMED_TIERS[tier]
            name = ALIASES.get(self.name, self.name)
            return tier, names.index(name) if name in names else len(names)
        return tier, 0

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
    green: bool | None = None
    paired: int | None = None

    @property
    def condition_met(self) -> bool | None:
        """达标文字与伙伴箭头是两个独立信号。颜色与可读人数相斥时不判为达标。"""
        if self.matched is not None and self.need.count is not None:
            result = self.matched >= self.need.count
            if self.green is None or result == self.green:
                return result
            return None
        return self.green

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
    def readable(self) -> bool:
        """红字也可以是读完的编队，供明确退出。提交另看 eligible。"""
        return (type(self.members) is int and 1 <= self.members <= 5
                and all(type(n) is int and 0 <= n <= self.members for n in (self.base, self.extra))
                and (self.matched is None or type(self.matched) is int and 0 <= self.matched <= self.members)
                and (self.paired is None or type(self.paired) is int
                     and max(0, self.base + self.extra - self.members) <= self.paired <= min(self.base, self.extra))
                and self.has_core_rewards)

    @property
    def eligible(self) -> bool:
        """必须直接读到绿字。人数、箭头、概率都不能替代绿字。"""
        return (self.readable and self.green is True and self.condition_met is True
                and self.paired is not None
                and (self.need.count is None or self.need.count <= self.members))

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

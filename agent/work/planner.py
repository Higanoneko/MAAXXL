"""打工全表合并和组合选择。预选只使用空队页，绝不把多次自动编队当成可同时实现。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from math import comb
from typing import Iterable, Mapping

from .offers import CLASSES, ELEMENTS, RARITIES, STARS, STICKER, TICKETS, Prize, Requirement, TeamInfo

MAX_GROUPS = 50000


@dataclass(frozen=True, slots=True)
class WorkItem:
    """key 不含倒计时、概率、位置和页内序号。全表用下标保留同款多项。"""

    key: str
    reward: str | None
    status: str = "available"
    grade: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.key, str) or not self.key.strip():
            raise ValueError("缺少打工内容标识")
        if self.reward is not None and not isinstance(self.reward, str):
            raise ValueError("奖励应为名称或 None")
        if self.status not in ("available", "running", "completed", "unknown"):
            raise ValueError(f"未知打工状态 {self.status!r}")


def fingerprint(items: Iterable[WorkItem]) -> tuple[WorkItem, ...]:
    """保留内容、顺序和重数，避免把同名项折叠。"""
    rows = tuple(items)
    if any(not isinstance(row, WorkItem) for row in rows):
        raise ValueError("打工列表含无效条目")
    return rows


def merge_pages(
    pages: Iterable[Iterable[WorkItem]], *,
    first: Iterable[WorkItem], last: Iterable[WorkItem], total: int | None = None,
) -> tuple[WorkItem, ...]:
    """拼接从上向下的全可见行。独立复读的首尾页另传，不要把回程也追加到 pages。"""
    frames = tuple(map(fingerprint, pages))
    if not frames or not all(frames):
        raise ValueError("打工列表缺页或存在空页")
    if frames[0] != fingerprint(first) or frames[-1] != fingerprint(last):
        raise ValueError("打工列表首尾复核不一致")
    if len(set(frames)) != len(frames):
        raise ValueError("打工页重复，无法确认翻页方向或进度")
    merged = list(frames[0])
    for i, (prev, cur) in enumerate(zip(frames, frames[1:]), start=2):
        matches = [n for n in range(1, min(len(prev), len(cur)) + 1) if prev[-n:] == cur[:n]]
        if not matches:
            raise ValueError(f"打工第 {i} 页无重叠，可能漏页")
        if len(matches) != 1 or matches[0] == len(cur):
            raise ValueError(f"打工第 {i} 页重叠有歧义或无新条目")
        merged.extend(cur[matches[0]:])
    if total is not None and (type(total) is not int or total != len(merged)):
        raise ValueError(f"打工列表共 {len(merged)} 条，与复核数量 {total} 不符")
    return tuple(merged)


def difficulty(need: Requirement, scarce: frozenset[str] = frozenset()) -> tuple[int, int, int]:
    """只决定同档的出发顺序，不把门槛折算成收益。"""
    kind = need.kind
    if not kind or kind == "any":
        return int(kind is None), need.count or 0, 0
    specific = kind in (*CLASSES, *ELEMENTS, "XL", "XXL", "five") or kind in scarce
    level = RARITIES.index(kind) + 1 if kind in RARITIES else STARS.index(kind) + 1 if kind in STARS else 0
    return 3 if specific else 2, need.count or 0, level


def demand(needs: Iterable[Requirement]) -> dict[str, int]:
    """各门槛最低需求。XL 同时属于 L、M，不能把嵌套人数相加当成总人数。"""
    result = Counter()
    for need in needs:
        if not need.kind or not need.count:
            continue
        group = next((line for line in (RARITIES, STARS) if need.kind in line), None)
        keys = group[:group.index(need.kind) + 1] if group else (need.kind,)
        for key in keys:
            result[key] += need.count
    return dict(result)


def _conflict(a: Requirement, b: Requirement, scarce: frozenset[str]) -> tuple[int, int]:
    """重复门槛的需求和、未知交集。不同职业、不同属性互斥，跨类交集未知。"""
    x, y = a.kind, b.kind
    if "any" in (x, y):
        return 0, 0
    if any(n.kind in (*STARS[:4], "M", "L") and n.kind not in scarce for n in (a, b)):
        # 宽松门槛可用作补位。不因与指定职业交集未知而偏向全选四星。
        return 0, 0
    if not x or not y or not a.count or not b.count:
        return 0, 1
    for line in (CLASSES, ELEMENTS):
        if x in line and y in line and x != y:
            return 0, 0
    if x == y or any(x in line and y in line for line in (RARITIES, STARS)):
        return a.count + b.count, 0
    return 0, 1


def _opportunities(offers: Mapping[int, TeamInfo]) -> dict[int, tuple]:
    """按同一口径比较。缺某档数量时整档退到概率，缺概率退到格数。"""
    prizes = [p for team in offers.values() for p in team.prizes]
    modes = []
    for tier in range(5):
        same = [p for p in prizes if p.tier == tier]
        modes.append("count" if any(p.chance is None for p in same) else
                     "chance" if tier >= 2 or any(p.amount is None for p in same) else "units")

    def value(prize: Prize):
        return {"count": 1, "chance": prize.chance, "units": prize.hundredths}[modes[prize.tier]]

    # 同类道具按期望量的相对次序打破平手。不同物品不直接把 35000 金币与 1 张票相加。
    levels = {}
    for p in prizes:
        if p.tier >= 2 and p.name:
            levels.setdefault(p.name, []).append(p.hundredths)
    ranks = {k: sorted(set(v)) for k, v in levels.items() if None not in v}
    result = {}
    for i, team in offers.items():
        score = [[0, 0, 0] for _ in range(5)]
        for p in team.prizes:
            cell = score[p.tier]
            if p.tier < 2:
                cell[0] += value(p)
                cell[1] += 1
            else:
                cell[0] += 1
                cell[1] += value(p)
                if p.name in ranks:
                    cell[2] += ranks[p.name].index(p.hundredths)
        result[i] = tuple(tuple(cell) for cell in score)
    return result


def plan(offers: Mapping[int, TeamInfo], limit: int = 5, *,
         scarce: frozenset[str] = frozenset()) -> tuple[int, ...]:
    """只选择已验证空队的可派行。先精确补缺，再按收益、同档冲突和需求决定组合与顺序。"""
    if type(limit) is not int or not 0 <= limit <= 5:
        raise ValueError("剩余名额应为 0～5")
    if any(t.formed is not False or len(t.prizes) != 2 for t in offers.values()):
        raise ValueError("只能使用空队报价预选")
    size = min(limit, len(offers))
    if not size:
        return ()
    if comb(len(offers), size) > MAX_GROUPS:
        raise ValueError("打工组合数超过可核对范围，停止派遣")
    scores = _opportunities(offers)
    tiers = {i: t.prizes[1].tier for i, t in offers.items()}
    difficulty_by_id = {i: difficulty(t.need, scarce) for i, t in offers.items()}
    # 保底贴纸在每一组里都出现相同次数，无需把它计作单独的高优任务。
    indices = sorted(offers)
    pairs = {(a, b): _conflict(offers[a].need, offers[b].need, scarce)
             for a, b in combinations(indices, 2)}

    def quality(group):
        result = []
        for tier in range(5):
            result.extend(map(sum, zip(*(scores[i][tier] for i in group))))
            keys = tuple(i for i in group if tiers[i] <= tier)
            costs = [pairs[pair] for pair in combinations(keys, 2) if max(map(tiers.get, pair)) == tier]
            result.extend((-sum(c[0] for c in costs), -sum(c[1] for c in costs)))
            if tier == 0:
                result.append(len({offers[i].reward for i in keys}))
        # 价值和冲突都相同才选难条件。避免列表靠前的简单条件把难项全部挤掉。
        result.append(tuple(sorted(((-tiers[i], difficulty_by_id[i]) for i in group), reverse=True)))
        return tuple(result)

    selected = max(combinations(indices, size), key=quality)

    def order(index):
        return (-tiers[index], *difficulty_by_id[index], scores[index], -index)

    return tuple(sorted(selected, key=order, reverse=True))


def dominated(team: TeamInfo, alternatives: Iterable[TeamInfo]) -> bool:
    """只以明确、更高的同类保底取代已编队项。隐藏的格子无法给出上界。"""
    if len(team.prizes) < 2:
        return False
    main = team.prizes[1]
    if main.name not in (*TICKETS, STICKER) or main.hundredths is None:
        return False
    relevant = [p for p in team.prizes if p.tier == main.tier]
    if any(p.hundredths is None for p in relevant):
        return False
    actual = sum(p.hundredths for p in relevant)
    for other in alternatives:
        if other.prizes[1].tier != main.tier:
            continue
        sure = sum(p.hundredths or 0 for p in other.prizes if p.tier == main.tier and p.chance == 100)
        if sure > actual:
            return True
    return False

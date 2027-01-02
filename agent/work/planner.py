"""打工全表合并和组合选择。预选只使用空队页，绝不把多次自动编队当成可同时实现。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from math import comb
from typing import Iterable, Mapping, Sequence

from .offers import (
    CLASSES, ELEMENTS, RARITIES, STARS, TIER_COUNT, UNIT_TIERS, Prize, Requirement, TeamInfo,
)
from .quota import MAX_JOBS

MAX_GROUPS = 50000


class PageOverlapError(ValueError):
    """相邻页无法唯一拼接，可重新采集列表。"""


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


def shortlist(board: Sequence[WorkItem], rejected: set[int], remaining: int) -> tuple[int, ...]:
    """按列表主奖延后严格低档的空队详情。切线同档全看，不能按位置提前淘汰。

    缺读的行保留复核。绿字不达标后从同一张表扩到下一档，不再扫列表。
    """
    if remaining <= 0:
        return ()
    ranks = {i: Prize(row.reward, row.grade, None, None).rank
             for i, row in enumerate(board) if row.status == "available" and i not in rejected}
    known = sorted(rank for rank in ranks.values() if rank[0] < TIER_COUNT)
    if len(known) <= remaining:
        return tuple(ranks)
    floor = known[remaining - 1]
    return tuple(i for i, rank in ranks.items() if rank <= floor or rank[0] == TIER_COUNT)


def fingerprint(items: Iterable[WorkItem]) -> tuple[WorkItem, ...]:
    """保留内容、顺序和重数，避免把同名项折叠。"""
    rows = tuple(items)
    if any(not isinstance(row, WorkItem) for row in rows):
        raise ValueError("打工列表含无效条目")
    return rows


def merge_pages(
    pages: Iterable[Iterable[WorkItem]], *,
    first: Iterable[WorkItem], last: Iterable[WorkItem], total: int | None = None,
    following: Sequence[str | None] = (),
    preceding: Sequence[frozenset[str] | None] = (),
) -> tuple[WorkItem, ...]:
    """拼接从上向下的全可见行。独立复读的首尾页另传，不要把回程也追加到 pages。"""
    frames = tuple(map(fingerprint, pages))
    if not frames or not all(frames):
        raise ValueError("打工列表缺页或存在空页")
    if frames[0] != fingerprint(first) or frames[-1] != fingerprint(last):
        raise ValueError("打工列表首尾复核不一致")
    if any(hints and len(hints) != len(frames) for hints in (following, preceding)):
        raise ValueError("打工残行与已记录页面不对应")
    if len(set(frames)) != len(frames):
        raise ValueError("打工页重复，无法确认翻页方向或进度")
    merged = list(frames[0])
    for i, (prev, cur) in enumerate(zip(frames, frames[1:]), start=2):
        matches = [n for n in range(1, min(len(prev), len(cur)) + 1) if prev[-n:] == cur[:n]]
        if not matches:
            raise PageOverlapError(f"打工第 {i} 页无重叠，可能漏页")
        # 先按完整行找重叠。多解时交叉核对上一屏下缘和本屏上缘的残行，保留同款重数。
        if len(matches) > 1:
            if following and (key := following[i - 2]) is not None:
                matches = [n for n in matches if n < len(cur) and cur[n].key == key]
            if preceding and (keys := preceding[i - 1]) is not None:
                matches = [n for n in matches if n < len(merged) and merged[-n - 1].key in keys]
        if len(matches) != 1 or matches[0] == len(cur):
            raise PageOverlapError(f"打工第 {i} 页重叠有歧义或无新条目")
        merged.extend(cur[matches[0]:])
    if total is not None and (type(total) is not int or total != len(merged)):
        raise ValueError(f"打工列表共 {len(merged)} 条，与复核数量 {total} 不符")
    return tuple(merged)


def difficulty(need: Requirement, scarce: frozenset[str] = frozenset()) -> tuple[int, int, int]:
    """只决定同档的出发顺序，不把门槛折算成收益。"""
    kind = need.kind
    if not kind or kind == "any":
        return int(kind is None), need.count or 0, 0
    specific = kind in (*CLASSES, *ELEMENTS, "XL", "XXL") or kind in scarce
    level = RARITIES.index(kind) + 1 if kind in RARITIES else 0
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
    if any(n.kind in (*STARS, "M", "L") and n.kind not in scarce for n in (a, b)):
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


def _opportunities(offers: Mapping[int, TeamInfo]) -> tuple[list[tuple[int, int]], dict[int, tuple]]:
    """只比较空队可见的奖励。相同物品可按件数比较，数量缺读时统一按格数。"""
    prizes = [p for team in offers.values() for p in team.prizes if p.tier < TIER_COUNT]
    keys = sorted({p.rank for p in prizes})
    columns = {rank: i for i, rank in enumerate(keys)}
    # 酒铃、虹石和不同框色的物品没有统一的数量单位。同一格只计入一个档位。
    units = {p.rank for p in prizes if p.tier in UNIT_TIERS}
    units.difference_update(p.rank for p in prizes if p.amount is None)
    scores = {}
    for i, team in offers.items():
        values = [0] * len(keys)
        for prize in team.prizes:
            key = prize.rank
            if key in columns:
                values[columns[key]] += prize.amount if key in units else 1
        scores[i] = tuple(values)
    return keys, scores


def plan(offers: Mapping[int, TeamInfo], limit: int | str = 5, *,
         scarce: frozenset[str] = frozenset()) -> tuple[int, ...]:
    """只选择已验证空队的可派行。先精确补缺，再按收益、同档冲突和需求决定组合与顺序。"""
    if limit != "all" and (type(limit) is not int or not 0 <= limit <= MAX_JOBS):
        raise ValueError(f"剩余名额应为 0～{MAX_JOBS}")
    if any(t.formed is not False or len(t.prizes) != 2 for t in offers.values()):
        raise ValueError("只能使用空队报价预选")
    size = len(offers) if limit == "all" else min(limit, len(offers))
    if not size:
        return ()
    if comb(len(offers), size) > MAX_GROUPS:
        raise ValueError("打工组合数超过可核对范围，停止派遣")
    columns, scores = _opportunities(offers)
    ranks = {i: t.prizes[1].rank for i, t in offers.items()}
    dispatch_order = {i: (-tier, -priority, *difficulty(offers[i].need, scarce))
                      for i, (tier, priority) in ranks.items()}

    def order(index):
        return dispatch_order[index], scores[index], -index

    if size == len(offers):
        return tuple(sorted(offers, key=order, reverse=True))
    # 对每对队伍只评估一次冲突，归在较低优先级的主奖。相同收益才比较冲突。
    indices = sorted(offers)
    pairs = {(a, b): (max(ranks[a], ranks[b]), _conflict(offers[a].need, offers[b].need, scarce))
             for a, b in combinations(indices, 2)}

    def quality(group):
        costs = {}
        for pair in combinations(group, 2):
            key, (same, unknown) = pairs[pair]
            cost = costs.setdefault(key, [0, 0])
            cost[0] -= same
            cost[1] -= unknown
        result = []
        for pos, key in enumerate(columns):
            result.append(sum(scores[i][pos] for i in group))
            result.extend(costs.get(key, (0, 0)))
        # 收益和冲突都相同才优先满足较难的条件。
        result.append(tuple(sorted((dispatch_order[i] for i in group), reverse=True)))
        return tuple(result)

    selected = max(combinations(indices, size), key=quality)
    return tuple(sorted(selected, key=order, reverse=True))

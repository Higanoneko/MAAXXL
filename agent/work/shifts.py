"""从本次看见的伙伴和空队报价中选任务。同班共享一份人选，交班后可重新使用。"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from math import comb
from typing import Mapping

from .allocation import Opening, allocate
from .offers import UNIT_TIERS
from .planner import MAX_GROUPS, difficulty
from .quota import MAX_JOBS


@dataclass(frozen=True, slots=True)
class Shift:
    """行号始终指向原表。人选只供验算，不能对下一帧直接点击。"""
    order: tuple[int, ...]
    teams: tuple[tuple[int, ...], ...]
    rewards: tuple[int, ...]
    arrows: tuple[int, ...]  # 按所有候选统一的档位顺序，每档两项：双箭头、黄箭头（含双）。
    fallback: int
    sticky: int

    @property
    def bonuses(self) -> tuple[int, ...]:
        """与单班最小费用流使用相同的顺序。各档双优先，各档黄其次。"""
        return self.arrows[::2] + self.arrows[1::2]

    @property
    def value(self) -> tuple:
        return self.rewards, self.bonuses, -self.fallback, self.sticky

    @property
    def doubles(self) -> int:
        return sum(self.arrows[::2])


@dataclass(frozen=True, slots=True)
class Schedule:
    now: Shift
    later: Shift | None
    feasible: int
    splits: int


def _covers(group, masks, needs) -> bool:
    """霍尔条件。每队的条件位共享候选集合，只需检查各队子集的候选并集。"""
    subsets = [(0, 0)]
    for i in group:
        next_sets = []
        for union, count in subsets:
            joined, total = union | masks[i], count + needs[i]
            if joined.bit_count() < total:
                return False
            next_sets.append((joined, total))
        subsets.extend(next_sets)
    return True


def _plus(a, b):
    return tuple(x + y for x, y in zip(a, b, strict=True))


def plan_shifts(
    jobs: Mapping[int, Opening], size: int, *, two_shifts: bool = True,
    sticker_only: frozenset[int] = frozenset(),
) -> Schedule | None:
    """精确选出一整班。完整双班同时求解，不能用半个班次假装排满。

    每组只求一次最小费用流。两班的集合互补，不从第一班扣除第二班的人选。
    空队报价含相同的保底贴纸，只比较主奖。不能凑出两班时只比较当班的完整方案。
    """
    if type(size) is not int or not 1 <= size <= MAX_JOBS:
        raise ValueError("单班派遣数量无效")
    if len(jobs) < size:
        return None
    if comb(len(jobs), size) > MAX_GROUPS:
        raise ValueError("候选过多，无法核实整班方案")
    if any(not j.need.kind or not j.need.count for j in jobs.values()):
        raise ValueError("分班需要已核实的任务条件和人数")
    ranks = sorted({j.rank for j in jobs.values()})
    rank_id = {rank: pos for pos, rank in enumerate(ranks)}
    units = {rank for rank in ranks if rank[0] in UNIT_TIERS}
    units.difference_update(j.rank for j in jobs.values() if j.amount is None)
    people = {uid for job in jobs.values() for uid, _ in job.people}
    bits = {uid: 1 << i for i, uid in enumerate(sorted(people))}
    masks, needs, order = {}, {}, {}
    for i, job in jobs.items():
        if len({uid for uid, _ in job.people}) != len(job.people):
            raise ValueError("单项候选中有重复伙伴")
        masks[i] = sum(bits[uid] for uid, person in job.people if person.matches(job.need.kind))
        needs[i] = job.need.count
        order[i] = (-rank_id[job.rank], difficulty(job.need), -i)

    def reward(group):
        result = [0] * len(ranks)
        for i in group:
            job = jobs[i]
            result[rank_id[job.rank]] += job.amount if job.rank in units else 1
        return tuple(result)

    def match(group):
        ordered = tuple(sorted(group, key=order.__getitem__, reverse=True))
        chosen = tuple(jobs[i] for i in ordered)
        allocation = allocate(chosen, sticker_only=sticker_only)
        if not allocation.complete:
            raise ValueError("条件人数与整班匹配结果不一致")
        teams = []
        arrows = [0] * (2 * len(ranks))
        fallback = sticky = 0
        for job, positions in zip(chosen, allocation.indices, strict=True):
            col = 2 * rank_id[job.rank]
            members = [job.people[pos] for pos in positions]
            teams.append(tuple(uid for uid, _ in members))
            for uid, card in members:
                arrows[col] += card.double
                arrows[col + 1] += card.base
                fallback += not card.worker
                sticky += card.base and uid in sticker_only
        return Shift(ordered, tuple(teams), reward(group), tuple(arrows), fallback, sticky)

    # 用稳定行号打破完全同分的选择。重复奖励仍对应不同任务。
    keys = tuple(sorted(jobs))
    feasible = {g for g in combinations(keys, size) if _covers(g, masks, needs)}
    if not feasible:
        return None
    best = winner = None
    splits = 0
    if two_shifts and len(keys) == 2 * size:
        # 只枚举包含首项的一侧，每对互补集合恰好出现一次。两班都能完成时才比较全天。
        for group in sorted(feasible):
            if group[0] != keys[0]:
                continue
            other = tuple(i for i in keys if i not in group)
            if other not in feasible:
                continue
            splits += 1
            first, second = match(group), match(other)
            if first.value < second.value:
                first, second = second, first
            # 所有主奖都已包含。先看全天每档双、黄，再看哪班高档主奖更多。
            key = (_plus(first.bonuses, second.bonuses), -first.fallback - second.fallback,
                   first.sticky + second.sticky, first.value)
            if best is None or key > best:
                best, winner = key, (first, second)
    if winner is not None:
        return Schedule(*winner, len(feasible), splits)

    # 只有一班可比较时，先选主奖组合，再逐档比较加成。相同主奖的组合不能提前裁掉。
    top = max(map(reward, feasible))
    now = max((match(g) for g in sorted(feasible) if reward(g) == top), key=lambda shift: shift.value)
    return Schedule(now, None, len(feasible), 0)

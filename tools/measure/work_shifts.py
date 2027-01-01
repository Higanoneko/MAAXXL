"""复核相同 12 项任务在两班可复用伙伴时的收益，不连接游戏或读取账号档案。"""

from __future__ import annotations

import json
from time import perf_counter

from tools.measure.work_allocation import observations
from tools.measure.work_crew import read
from tools.measure.work_rewards import HALF
from work.allocation import Opening, allocate
from work.planner import plan
from work.rounds import Pool
from work.vision import read_team

# 38-work-half 首次完整预览的截图序号，按同次列表的行号排列。类别由空队标题核对。
BOARD = (
    (68, "other"), (72, "survey"), (76, "survey"), (64, "fair"),
    (54, "fair"), (58, "survey"), (50, "sparring"), (28, "survey"),
    (32, "sparring"), (36, "tasting"), (40, "survey"), (44, "tasting"),
)


def sample():
    roster, _ = observations()
    offers, categories = {}, {}
    for i, (frame, kind) in enumerate(BOARD, start=1):
        team = read_team(read(HALF / f"{frame:03d}-DispatchEmpty.png"), preview=False)
        if not team or team.formed is not False or not team.need.kind or not team.need.count:
            raise ValueError(f"不能核对空队 {i}")
        offers[i], categories[i] = team, kind
    return Pool(people=dict(roster), scouted=True), offers, categories


def audit(pool, offers, categories):
    start = perf_counter()
    schedule = pool.schedule(offers, categories, 6, two_shifts=True)
    elapsed = perf_counter() - start
    if not schedule or not schedule.later:
        raise ValueError("无法核实两班同时可行")
    first, second = schedule.now, schedule.later
    rows = first.order + second.order
    if sorted(rows) != sorted(offers):
        raise ValueError("漏项或重复派遣")
    people = dict(pool.available())
    result = []
    assigned = []
    for wave in (first, second):
        team_rows, taken = [], set()
        for i, group in zip(wave.order, wave.teams, strict=True):
            job = offers[i]
            crew = [people[uid].predict(categories[i]) for uid in group]
            matches = sum(card.matches(job.need.kind) for card in crew)
            if (not 1 <= len(group) <= 5 or len(set(group)) != len(group)
                    or matches < job.need.count or set(group) & taken):
                raise ValueError(f"第 {i} 项超员、重复或条件不达标")
            if any(not c.worker and (not c.matches(job.need.kind) or matches > job.need.count)
                   for c in crew):
                raise ValueError("高阶补位过量")
            taken.update(group)
            team_rows.append(dict(row=i, reward=job.reward or job.prizes[1].grade,
                                  rank=job.prizes[1].rank, condition=job.need.kind,
                                  required=job.need.count, met=matches, members=len(group),
                                  dual=sum(c.double for c in crew), yellow=sum(c.base for c in crew)))
        assigned.append(taken)
        result.append(dict(order=wave.order, distinct=len(taken), dual=wave.doubles,
                           yellow=sum(wave.arrows[1::2]), high=wave.fallback, jobs=team_rows))
    one = plan(offers, 6)
    back = tuple(i for i in offers if i not in one)
    # 对照仅固定选单顺序。两班使用同一新版分配器，避免把卡池或权重变化计入分班收益。
    def baseline(indices):
        work = tuple(Opening(offers[i].need, offers[i].prizes[1].rank,
                             tuple((uid, person.predict(categories[i])) for uid, person in people.items()))
                     for i in indices)
        solved = allocate(work, sticker_only=pool.sticker_only())
        return {"order": indices, "missing": sum(solved.missing)}
    return dict(source="38-work-half empty offers and 76-work-half pooled sightings. Offline projection only.",
                roster=len(people), first_only=[baseline(one), baseline(back)],
                feasible=schedule.feasible, splits=schedule.splits,
                reused=len(assigned[0] & assigned[1]), elapsed_ms=round(1000 * elapsed, 1), waves=result)


if __name__ == "__main__":
    print(json.dumps(audit(*sample()), ensure_ascii=False, indent=2))

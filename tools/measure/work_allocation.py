"""从一次实录汇总各页已经看见的卡，离线检查联合分配。

仅比较同一批六个任务。不把后续才出现的卡冒充首轮可见，不连接设备，也不据此提交。
运行 python -m tools.measure.work_allocation，可加 --benchmark 计时纯分配步骤。
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
from itertools import combinations
import json
from statistics import median
from time import perf_counter

from tools.measure.work_crew import LIVE, LIVE_DETAILS, read
from work.allocation import Opening, allocate
from work.picker_vision import available
from work.roster import SLOTS
from work.rounds import Pool
from work.vision import read_team

# 这些空队截图之后紧接选人并取得在岗回执。此前为未选人的预览。
STEPS = (55, 73, 97, 121, 147, 175)


def observations():
    pool = Pool()
    sources = {}
    for path in sorted(LIVE.glob("*-DispatchPickRead.png")):
        step = int(path.name[:3])
        category = LIVE_DETAILS[max(i for i in LIVE_DETAILS if i < step)]
        for card in available(read(path)):
            uid = pool.remember(card, category)
            sources.setdefault(uid, path.name)
    if not sources or any(seen.profile and special != (seen.profile.specialty == kind)
                          for _, seen in pool.available()
                          for kind, (_, special) in seen.arrows.items()):
        raise ValueError("实拍加成与索引不一致")
    return tuple(pool.available()), sources


def _prepare(people):
    jobs = []
    details = []
    for index in STEPS:
        team = read_team(read(LIVE / f"{index:03}-DispatchEmpty.png"))
        if team is None or team.formed is not False:
            raise ValueError(f"未获得空队证据 {index}")
        kind = LIVE_DETAILS[index]
        jobs.append(Opening(team.need, team.prizes[1].rank, tuple(
            (uid, seen.predict(kind)) for uid, seen in people)))
        details.append({"frame": index, "category": kind, "need": team.need.kind,
                        "minimum": team.need.count, "reward": team.reward or team.prizes[1].grade})

    sticky = frozenset(uid for uid, seen in people if seen.profile and seen.profile.sticker_only)
    return tuple(jobs), details, sticky


def _solve(people):
    jobs, details, sticky = _prepare(people)
    allocation = allocate(jobs, sticker_only=sticky)
    used = set()
    for job, positions, row, missing in zip(jobs, allocation.indices, details, allocation.missing, strict=True):
        chosen = [job.people[i] for i in positions]
        ids = [uid for uid, _ in chosen]
        met = sum(c.matches(job.need.kind) for _, c in chosen)
        if used.intersection(ids) or len(set(ids)) != len(ids) or len(chosen) > SLOTS:
            raise ValueError("重复占用或队伍超员")
        if max(0, job.need.count - met) != missing:
            raise ValueError("复读条件与分配结果冲突")
        fallback = [(uid, c) for uid, c in chosen if c.rarity in ("XL", "XXL")]
        for uid, member in fallback:
            if member.yellow or member.special or not member.matches(job.need.kind):
                raise ValueError("补位伙伴不达标或误算加成")
            if sum(c.matches(job.need.kind) for other, c in chosen if other != uid) >= job.need.count:
                raise ValueError("存在多余的 XL/XXL 补位")
        used.update(ids)
        row.update(ids=ids, matched=met, missing=missing, paired=sum(c.double for _, c in chosen),
                   yellow=sum(c.base for _, c in chosen), fallback=[uid for uid, _ in fallback],
                   sticker_only=sorted(sticky.intersection(ids)),
                   observed=sum(LIVE_DETAILS[row["frame"]] in seen.arrows
                                for uid, seen in people if uid in ids))
    return {"available": len(people), "used": len(used), "complete": allocation.complete,
            "paired": sum(r["paired"] for r in details), "yellow": sum(r["yellow"] for r in details),
            "fallback": sum(len(r["fallback"]) for r in details),
            "workers": sum(uid in used and s.card.member.worker for uid, s in people),
            "sticker_only": len(sticky & used), "rows": details}


def measure():
    people, sources = observations()
    indexed = tuple((uid, person) for uid, person in people if person.profile is not None)
    return {"source": LIVE.name, "mode": "retrospective pooled sightings, not a live run",
            "rarities": dict(Counter(s.card.member.rarity for _, s in people)),
            "first_seen": sources, "only_indexed": _solve(indexed), "all_seen": _solve(people)}


def frontier():
    """枚举实拍中高稀有度候选的子集。每个子集允许少用人，得分只比较已完全达标的方案。"""
    people, _ = observations()
    jobs, _, sticky = _prepare(people)
    optional = tuple(uid for uid, seen in people if not seen.card.member.worker)
    unrestricted = allocate(jobs, sticker_only=sticky)
    if not unrestricted.complete:
        raise ValueError("这一批可见伙伴无法让所有队伍达标")
    by_id = set(optional)
    limit = sum(j.people[i][0] in by_id for j, indices in zip(jobs, unrestricted.indices, strict=True)
                for i in indices)
    rows = []
    for cap in range(limit + 1):
        best, tested, feasible = None, 0, 0
        for subset in combinations(optional, cap):
            blocked = by_id.difference(subset)
            restricted = tuple(replace(j, people=tuple(p for p in j.people if p[0] not in blocked)) for j in jobs)
            solution = allocate(restricted, sticker_only=sticky)
            tested += 1
            if not solution.complete:
                continue
            feasible += 1
            chosen = [j.people[i] for j, indices in zip(restricted, solution.indices, strict=True)
                      for i in indices]
            score = (sum(c.double for _, c in chosen), sum(c.base for _, c in chosen),
                     -sum(uid in by_id for uid, _ in chosen))
            if best is None or score > best:
                best = score
        row = {"cap": cap, "tested": tested, "feasible": feasible}
        if best:
            row.update(paired=best[0], yellow=best[1], single_yellow=best[1] - best[0], used=-best[2])
        rows.append(row)
    return {"mode": "retrospective subsets only, no device", "jobs": len(jobs), "candidates": len(optional),
            "subsets": sum(row["tested"] for row in rows), "results": rows}


def benchmark():
    people, _ = observations()
    jobs, _, sticky = _prepare(people)
    expected = allocate(jobs, sticker_only=sticky)
    samples = []
    for _ in range(100):
        start = perf_counter()
        actual = allocate(jobs, sticker_only=sticky)
        samples.append((perf_counter() - start) * 1000)
        if actual != expected:
            raise ValueError("相同任务与候选的分配结果不一致")
    return {"mode": "solver only, excluding images, OCR and device actions",
            "jobs": len(jobs), "people": len(people), "runs": len(samples),
            "median_ms": round(median(samples), 3), "p95_ms": round(sorted(samples)[94], 3)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--benchmark", action="store_true", help="只计时 100 次分配")
    mode.add_argument("--frontier", action="store_true", help="按 XL、XXL 人数枚举所有补位子集，耗时较长")
    args = parser.parse_args()
    run = frontier if args.frontier else benchmark if args.benchmark else measure
    print(json.dumps(run(), ensure_ascii=False, indent=2))

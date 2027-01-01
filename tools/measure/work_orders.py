"""对本地六项样本模拟逐排发现候选。只测试编队决策，不代表设备画面或游戏排序。

python -m tools.measure.work_orders --runs 300
同一批已观测的伙伴按满练度模拟，按条件、双、黄分组，打乱同组顺序。每次只交一排给 Draft。
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
import json
from random import Random

from tools.measure.work_allocation import LIVE_DETAILS, STEPS, _prepare, observations
from work.picker import MAX_ROWS
from work.picker_vision import COLUMNS
from work.rounds import Draft, Job, Pool


def _round(queue, people):
    pool = Pool()
    occupied = set()
    result = []
    for index, current in enumerate(queue):
        # 仅模拟器知道整个候选集合，生产 Draft 只能观察当前排与此前留下的名单。
        remaining = [(uid, replace(seen.card, member=seen.predict(current.category)))
                     for uid, seen in people if uid not in occupied]
        remaining.sort(key=lambda item: (item[1].member.matches(current.need.kind),
                                         item[1].member.double, item[1].member.base), reverse=True)
        draft = Draft(pool, queue[index:], lambda _: None)
        for depth in range(1, MAX_ROWS + 1):
            end = len(COLUMNS) * depth
            row = tuple(replace(card, x=x) for x, (_, card) in zip(COLUMNS, remaining[end-len(COLUMNS):end]))
            pick = draft.decide(row, depth, last=depth == MAX_ROWS or end >= len(remaining))
            if not pick.more:
                break
        if pick.more:
            raise ValueError("超出允许的搜索排数")
        ids = {uid for uid, card in remaining[:end] if any(card.same(c) for c in pick.cards)}
        if len(ids) != len(pick.cards) or ids.intersection(occupied):
            raise ValueError("选到了未见、重复或已用伙伴")
        cards = [c.member for c in pick.cards]
        met = sum(c.matches(current.need.kind) for c in cards)
        if met < current.need.count:
            raise ValueError(f"第 {index+1} 项未能达标")
        if any(not c.worker and (not c.matches(current.need.kind) or met > current.need.count) for c in cards):
            raise ValueError("高稀有度伙伴占用了自由位")
        result.append((sum(c.double for c in cards), sum(c.base for c in cards),
                       sum(not c.worker for c in cards), depth))
        # 模拟上一步已经获得回执。这里不验证点击、绿字或提交。
        occupied.update(ids)
        pool.accept(pick.cards)
    return result


def measure(runs: int, seed: int = 3072):
    if runs < 1:
        raise ValueError("至少模拟一次")
    people, _ = observations()
    jobs, _, _ = _prepare(people)
    queue = tuple(Job(job.need, job.rank, LIVE_DETAILS[i]) for i, job in zip(STEPS, jobs, strict=True))
    rng = Random(seed)
    outcomes, depths, examples = Counter(), Counter(), {}
    for index in range(runs):
        rows = _round(queue, rng.sample(people, len(people)))
        paired, yellow, fallback, depth = (sum(column) for column in zip(*rows, strict=True))
        key = (paired, yellow, fallback)
        examples.setdefault(key, index)
        outcomes[key] += 1
        depths[depth] += 1
    return {"mode": "simulated rows using max skills, no real device or submission", "seed": seed,
            "runs": runs, "jobs": len(jobs), "people": len(people), "row_limit": MAX_ROWS,
            "total_rows": dict(sorted(depths.items())),
            "outcomes": [{"paired": k[0], "yellow": k[1], "fallback": k[2], "runs": v,
                          "first_zero_based": examples[k]} for k, v in sorted(outcomes.items())]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=50)
    parser.add_argument("--seed", type=int, default=3072)
    args = parser.parse_args()
    print(json.dumps(measure(args.runs, args.seed), ensure_ascii=False, indent=2))

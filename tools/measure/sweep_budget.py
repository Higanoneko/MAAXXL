"""在内存中核对复刷总场数。只验证数字和分流，不模拟识图或点击设备。"""
from __future__ import annotations

from collections import Counter
from itertools import product
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))

from battle.material import remaining_matches
from battle.sweep import INSPECTORS, MATERIAL, parse_panel, select_batch


def quote(origin, balances, unit, maximum, count):
    """给定本批起始余额，构造窗口选一场或调整后的各列报价。"""
    values = []
    for before, cost in zip(balances, (unit, 1, 1)):
        values.extend((f"{before:,}", f"{before - cost * count:,}"))
    panel = parse_panel(origin, f"{count}/{maximum}", f"{count * unit:,}", values)
    assert panel and panel.available == maximum
    return panel


def simulate(origin, energy, tickets, attempts, batch_size, limit):
    """复用正式选量与票数递减检查。最终场数独立按初始资源和手填上限计算。"""
    restricted = origin in MATERIAL
    cost = 20 if restricted else 10
    expected = min(energy // cost, limit, attempts if restricted else limit)
    initial_attempts, initial_tickets, initial_limit = attempts, tickets, limit
    reserved = swept = manual = 0
    while energy >= cost and reserved < limit and (not restricted or attempts):
        completed = swept + manual
        if restricted:
            assert remaining_matches(initial_attempts, str(attempts), completed)
        reserved += 1
        if tickets:
            balances = (energy, tickets, attempts) if restricted else (energy, tickets)
            maximum = min(batch_size, energy // cost, *balances[1:])
            panel = quote(origin, balances, cost, maximum, 1)
            plan = select_batch(panel, limit, reserved, completed)
            assert plan and 1 <= plan.target <= maximum
            count = plan.target
            if count > 1:
                assert plan.route == ("BatchMax" if count == maximum else "BatchSlide")
                plan = plan.recheck(quote(origin, balances, cost, maximum, count))
            assert plan and plan.ready
            limit = plan.next_limit
            tickets -= count
            swept += count
        else:
            count = 1
            manual += 1
        energy -= count * cost
        if restricted:
            attempts -= count
        assert min(energy, tickets, attempts) >= 0
        assert 0 <= limit - reserved <= initial_limit - swept - manual
    assert swept == min(initial_tickets, expected) and manual == max(0, expected - initial_tickets)
    exhausted = restricted and attempts == 0
    if exhausted:
        assert not remaining_matches(initial_attempts, "0", swept + manual)
    return {
        "cases": 1, "mixed": int(bool(swept and manual)), "manual_only": int(bool(manual and not swept)),
        "multiple_sweeps": int(swept > 1), "limit_reached": int(expected == initial_limit),
        "energy_low": int(energy < cost and not exhausted),
        "attempts_exhausted": int(energy >= cost and exhausted),
        "both_low": int(energy < cost and exhausted),
    }


def verify():
    # 合成输入覆盖 10、20 的临界点、三次挑战、分批窗口、零券与大量余券。
    energy = (0, 1, 9, 10, 19, 20, 21, 29, 30, 39, 40, 41, 50, 59, 60, 61, 68, 70, 120, 128, 200, 997)
    tickets = (0, 1, 2, 3, 4, 7, 6551, 99999)
    limits = (1, 2, 3, 6, 99, 2**32 - 1)
    totals = Counter()
    for origin in sorted(INSPECTORS):
        attempts = range(4) if origin in MATERIAL else (0,)
        caps = (1, 2, 3) if origin in MATERIAL else (1, 2, 7, 12, 99)
        for case in product(energy, tickets, attempts, caps, limits):
            try:
                totals.update(simulate(origin, *case))
            except AssertionError as exc:
                raise AssertionError((origin, *case)) from exc
    return {"mode": "synthetic-arithmetic", "device": False, "origins": sorted(INSPECTORS), **totals}


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("运行检查时请勿关闭 Python 断言")
    print(json.dumps(verify(), ensure_ascii=False))

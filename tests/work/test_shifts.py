"""双班分配与派遣边界。测试只构造当前可见的伙伴，不接账号或设备。"""

from dataclasses import replace
from itertools import combinations, product
import random

import numpy as np
import pytest

from work.allocation import Opening
from work.dispatch import Dispatch
from work.offers import Prize, Requirement, STICKER, TeamInfo
from work.picker import CANCEL, MORE
from work.picker_vision import Card
from work.roster import Candidate
from work.shifts import plan_shifts
from work.vision import WorkRow


def task(rank, ids, *, need="any", n=1, pairs=(), quantity=1):
    people = tuple((i, Candidate("guard", "water" if i == 0 else "wood", "M", True, i in pairs))
                   for i in ids)
    return Opening(Requirement(need, n), (rank, 0), people, quantity)


def test_separate_two_scarce_jobs_and_choose_the_higher_tier_first():
    # 两项都必须用唯一水属性。同班先抢完高档，另一班就不能同时完成这两项。
    jobs = {0: task(0, [1]), 1: task(1, [1, 2]), 2: task(4, [0], need="water"), 3: task(5, [0], need="water")}
    result = plan_shifts(jobs, 2)
    assert result.splits == 2 and result.feasible == 5
    assert result.now.order == (0, 2) and result.later.order == (1, 3)
    assert 0 in result.now.teams[1] and 0 in result.later.teams[1]
    first_only = plan_shifts(jobs, 2, two_shifts=False)
    assert first_only.now.order == (0, 1) and first_only.later is None


def test_joint_plan_preserves_the_high_value_specialists_even_when_all_splits_are_feasible():
    jobs = {0: task(0, range(4), pairs=(0,)), 1: task(1, range(4), pairs=(0,)),
            2: task(2, range(4), pairs=(1,)), 3: task(7, range(4), pairs=(1,))}
    result = plan_shifts(jobs, 2)
    assert result.splits == 3
    assert result.now.order == (0, 2) and result.later.order == (1, 3)
    assert result.now.doubles == result.later.doubles == 2
    assert plan_shifts(dict(reversed(tuple(jobs.items()))), 2) == result
    assert plan_shifts(jobs, 2, two_shifts=False).now.doubles == 1


def test_last_shift_and_unknown_amounts_never_create_future_jobs():
    offers = {1: task(1, [0], quantity=20), 2: task(1, [1], quantity=300), 3: task(1, [2], pairs=(2,))}
    assert plan_shifts(offers, 2).now.order == (1, 2)
    offers[1] = replace(offers[1], amount=None)
    assert 3 in plan_shifts(offers, 2).now.order
    assert plan_shifts(offers, 3).later is None
    assert plan_shifts(offers, 4) is None
    assert plan_shifts({1: task(0, [0]), 2: task(1, [0])}, 2) is None
    with pytest.raises(ValueError):
        plan_shifts({1: task(1, [0, 0])}, 1)
    with pytest.raises(ValueError):
        plan_shifts({1: task(1, [0])}, 0)


def test_small_days_match_independent_brute_force_for_jobs_and_people():
    # 专门对照稀缺伙伴、任务间的不同技能、同档与不同档竞争。每一组均从零重新分配。
    rng = random.Random(404)
    for _ in range(30):
        ranks = [rng.randrange(3) for _ in range(4)]
        jobs = {i: task(rank, range(4), pairs=[u for u in range(4) if rng.randrange(2)],
                        need=rng.choice(("water", "wood", "any"))) for i, rank in enumerate(ranks)}
        feasible = {}
        for group in combinations(jobs, 2):
            best = None
            for assignment in product(group, repeat=4):
                if any(not any(owner == index and jobs[index].people[u][1].matches(jobs[index].need.kind)
                               for u, owner in enumerate(assignment)) for index in group):
                    continue
                doubles = tuple(sum(ranks[i] == r and jobs[i].people[u][1].special
                                    for u, i in enumerate(assignment)) for r in sorted(set(ranks)))
                yellow = tuple(sum(ranks[i] == r for i in assignment) for r in sorted(set(ranks)))
                score = tuple(sum(ranks[i] == r for i in group) for r in sorted(set(ranks))), doubles + yellow
                best = score if best is None else max(best, score)
            if best:
                feasible[group] = best
        both = []
        for g, a in feasible.items():
            back = tuple(i for i in jobs if i not in g)
            if back in feasible:
                both.append((tuple(x + y for x, y in zip(a[1], feasible[back][1])), a))
        result = plan_shifts(jobs, 2)
        if not feasible:
            assert result is None
        elif not both:
            assert result.later is None and result.now.value[:2] == max(feasible.values())
        else:
            total = tuple(x + y for x, y in zip(result.now.bonuses, result.later.bonuses))
            assert (total, result.now.value[:2]) == max(both)


def board(n=5, active=0):
    return tuple(WorkRow(str(i), 0, "running" if i < active else "available",
                         STICKER, (552, 297), 226 + 164*i) for i in range(n))


def scan(state, rows):
    assert state.scan(rows) == "DispatchUp"
    assert state.scan(rows) == "DispatchDown"
    return state.scan(rows)


@pytest.mark.parametrize("active", (1, 3, 5))
@pytest.mark.parametrize("quick", (False, True))
def test_wait_for_every_old_job_even_with_vacancies(active, quick):
    state = Dispatch(5, print, quick=quick, shifts=True)
    assert scan(state, board(active=active)) == "DispatchFinish"
    assert state.waiting and state.sent == 0 and state.target is None
    assert "上一班" in state.report() and str(active) in state.report("en_us")
    assert "上一班" in state.report("zh_tw") and "シフト" in state.report("ja_jp") and "이전" in state.report("ko_kr")
    if active < 5:
        assert scan(Dispatch(5, print, quick=quick), board(active=active)) == "DispatchOpenRow"


def test_short_board_is_never_a_partial_shift():
    assert scan(Dispatch(5, print, shifts=True), board(4)) == "DispatchShortfall"
    with pytest.raises(ValueError):
        Dispatch(3, print, shifts=True)


def run_simulated_shift(orders, crew):
    """只驱动打工状态机。五行窗口按三行移动，每次提交只改变当前目标一行。"""
    report = []
    state = Dispatch(len(crew), report.append, shifts=True)
    rows = [replace(row, fingerprint=str(key)) for row, key in zip(board(len(orders)), orders, strict=True)]
    offset = 0
    sent = []
    for _ in range(140):
        visible = tuple(replace(row, top=226+164*i) for i, row in enumerate(rows[offset:offset+5]))
        state.trailing_partial = offset + len(visible) < len(rows)
        step = state.scan(visible)
        if step == "DispatchFinish":
            break
        if step == "DispatchUp":
            offset = max(0, offset-3)
            continue
        if step == "DispatchDown":
            offset = min(len(rows)-5, offset+3)
            continue
        assert step == "DispatchOpenRow" and not state.waiting
        key = int(state.row_for_click(visible).fingerprint)
        assert key not in sent and state.sent == len(sent)
        state.categories[state.target] = "survey"
        empty = TeamInfo(orders[key], 0, None, None, 0, (
            Prize(STICKER, "blue", None, 1500), Prize(STICKER, "blue", None, 300)))
        route = state.review(empty)
        if route == "DispatchLeaveTeam":
            assert not sent  # 收到同屏回执后不能重新预览报价。
            continue
        assert route == "DispatchPickOpen"
        picker = state.picker
        assert len(state.details) == len(orders) - len(sent)
        if picker.survey:
            assert not sent and picker._plan(crew) == MORE
            assert picker._plan(crew) == MORE and not state.pool.scouted  # 模拟丢失一次滑动。
            assert picker._plan(crew) == CANCEL and not picker.pending and not picker.selected
            assert state.pool.scouted and not state.sent
            picker.confirmed = True
            with pytest.raises(ValueError):
                state.finish_cancel()  # 尚未核实取消。
            picker.route = CANCEL
            state.finish_cancel()
            continue
        candidates = tuple(c for c in crew if state.pool.remember(c, "survey") not in state.pool.used)
        advice = picker.draft.decide(candidates, 1, last=True)
        assert len(advice.cards) == 1 and not advice.missing
        assert advice.cards[0].member.matches(orders[key].kind)
        picker.selected = advice.cards
        full = replace(empty, members=1, base=1, extra=0, green=True, matched=1, paired=0)
        assert state.review(full) == "DispatchSubmit" and state.arm_receipt(full)
        assert not state.arm_receipt(full)
        rows[state.target] = replace(rows[state.target], status="running")
        sent.append(key)
    else:
        pytest.fail("模拟跨页派遣未收尾")
    assert state.running == state.sent == len(state.pool.used) == len(sent) == len(crew)
    assert not state.waiting
    assert sum("分班预览" in log for log in report) == 1
    assert sum("核实完整打工列表" in log for log in report) == 1
    return set(sent)


@pytest.mark.parametrize("size", (5, 6))
def test_each_shift_previews_once_and_reuses_the_only_healer_after_collection(size):
    # 各有两项需要治疗，候选中只有一名治疗。单轮必须拆开，交班后可再次使用。
    rng = np.random.default_rng(29)
    crew = tuple(Card(37+113*i, 782, Candidate("healer" if i == 0 else "guard", "water", "L", True, False),
                      rng.integers(0, 256, (134, 86, 3), np.uint8)) for i in range(size))
    medical = {size, size+1}
    orders = {i: Requirement("healer" if i in medical else "guard", 1) for i in range(2*size)}
    first = run_simulated_shift(orders, crew)
    assert len(first & medical) == 1
    # 模拟全部完工并收据确认后的列表。新任务只看到剩余行与重新可用的同一组卡。
    second = run_simulated_shift({i: req for i, req in orders.items() if i not in first}, crew)
    assert len(second & medical) == 1
    assert not first & second and first | second == set(orders)


@pytest.mark.evidence
def test_full_day_on_twelve_real_empty_teams_and_pooled_sightings():
    from tools.measure.work_shifts import sample, audit

    report = audit(*sample())
    assert report["roster"] == 43 and report["feasible"] == 714 and report["splits"] == 252
    assert report["first_only"][1]["missing"] == 1 and report["reused"] > 0
    first, second = report["waves"]
    assert 5 in first["order"] and (2 in first["order"]) != (3 in first["order"])
    assert [w["dual"] for w in (first, second)] == [18, 16]

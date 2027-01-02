"""打工整链回放使用内存截图控制器，绝不连接 ADB。"""

from collections import Counter
from dataclasses import replace
import json
import subprocess
import sys

import jsonc
import pytest
from tests import ROOT

sys.path.insert(0, str(ROOT / "agent"))
from work import dispatch
from work.dispatch import Dispatch, page_items, verify_receipt
from work.vision import WorkRow
from work.offers import Prize, Requirement, STICKER, TeamInfo

PI = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf8"))
CONFIG = json.loads((ROOT / "assets/resource/base/pipeline/daily/work_dispatch.json").read_text(encoding="utf8"))
CASES = PI["option"]["派遣数量"]["cases"]
ROWS = (WorkRow("a", 0, "available", "好宝宝贴纸", (552, 297), 226),)
FIXED = Prize(STICKER, "blue", 100, 1500)
MAIN = Prize(STICKER, "blue", 56, 300)
EMPTY = TeamInfo(Requirement("fighter", 4), 0, None, None, 0, (FIXED, MAIN))
FULL = replace(EMPTY, members=5, base=5, extra=2, paired=2, green=True, matched=4, prizes=(FIXED, replace(MAIN, chance=78)))


@pytest.mark.parametrize("index", [0, 1, 2, 3, 4])
def test_cache_updates_only_the_unique_target_including_lookalikes(index):
    board = tuple(dispatch.WorkItem(k, "好宝宝贴纸") for k in "aabaa")
    after = tuple(replace(item, status="running") if i == index else item for i, item in enumerate(board))
    assert dispatch.local_receipt(board, board, after, index) == after
    assert dispatch.local_receipt(board, board, board, index) is None
    assert dispatch.local_receipt(board, board, after, (index+1) % 5) is None
    assert dispatch.local_receipt(after, after, after, index) is None
    assert dispatch.local_receipt(board, board, after[:-1], index) is None
    assert dispatch.local_receipt(board, board, (replace(after[0], key="new"), *after[1:]), index) is None
    assert dispatch.local_receipt(board, board[:2], after[:2], index) is None
    assert dispatch.local_receipt(board, board, after, -1) is None


def test_cached_dispatch_order_is_computed_once(monkeypatch):
    rows = tuple(replace(ROWS[0], fingerprint=key, top=226+i*164) for i, key in enumerate("abaa"))
    state = Dispatch(3, lambda _: None)
    calls = []
    rank = dispatch.plan

    def choose(options, size, **kwargs):
        calls.append((tuple(sorted(options)), size))
        return rank(options, size, **kwargs)

    monkeypatch.setattr(dispatch, "plan", choose)
    assert state.scan(rows) == "DispatchUp"
    assert state.scan(rows) == "DispatchDown"
    route = state.scan(rows)
    sent = []
    while route == "DispatchOpenRow":
        index = state.target
        assert state.row_for_click(rows) == rows[index]
        action = state.review(EMPTY)
        if action == "DispatchLeaveTeam":
            route = state.scan(rows)
            continue
        assert action == "DispatchPickOpen" and index not in sent
        assert state.review(FULL) == "DispatchSubmit" and state.arm_receipt(FULL)
        sent.append(index)
        rows = tuple(replace(row, status="running") if i == index else row for i, row in enumerate(rows))
        route = state.scan(rows)
    assert route == "DispatchFinish" and len(sent) == state.sent == 3
    assert calls == [((0, 1, 2, 3), 3)]
    assert len(state.details) == 1 and not state.queue


def test_all_partial_needs_progress_before_falling_back():
    state = Dispatch("all", lambda _: None, quick=True)
    rows = (*ROWS, replace(ROWS[0], fingerprint="b", top=390))
    first = (replace(rows[0], status="running"), rows[1])
    both = tuple(replace(row, status="running") for row in rows)
    assert not state.batch_allowed()
    assert state.batch_matches(rows) and state.batch_allowed()
    assert not state.verify_all(rows, idle=False)
    assert not state.verify_all(first, idle=True)
    assert not state.verify_all(both[:1], idle=False)
    reordered = tuple(replace(row, top=slot.top) for row, slot in zip(reversed(both), both))
    assert not state.verify_all(reordered, idle=True)
    with pytest.raises(ValueError, match="间距"):
        state.verify_all(tuple(reversed(both)), idle=True)
    assert state.verify_all(first, idle=False)
    assert not state.quick and not state.batch_allowed()
    assert not state.batch_matches(rows) and not state.verify_all(both, idle=True)
    assert state.scan(first) == "DispatchUp"
    assert state.scan(first) == "DispatchDown"
    assert state.scan(first) == "DispatchOpenRow" and state.goal == 2 and state.target == 1


def test_all_with_quick_off_and_no_six_job_cutoff():
    state = Dispatch("all", lambda _: None)
    state.board = tuple(dispatch.WorkItem(str(i), STICKER) for i in range(12))
    state.details = dict.fromkeys(range(12), EMPTY)
    assert state.goal == 12 and not state.batch_matches(ROWS)
    first = state._select()
    assert sorted((first, *state.queue)) == list(range(12))


def test_safe_defaults():
    task = next(t for t in PI["task"] if t["entry"] == "WorkAuto")
    assert not any(t["entry"] == "WorkDispatch" for t in PI["task"])
    assert task["default_check"] is False and task["option"] == ["派遣数量"]
    assert not any(t["entry"] == "WorkClaimRewards" for t in PI["task"])
    assert PI["option"]["派遣数量"]["default_case"] == CASES[0]["name"] == "打工列表上限的一半"
    assert [c["name"] for c in CASES] == ["打工列表上限的一半", *(f"在岗 {n} 项" for n in range(1, 7)), "全打工"]
    assert CASES[0]["pipeline_override"] == {
        "WorkQuotaStart": {"enabled": True},
        "WorkDispatch": {"attach": {"limit": "half"}},
    }
    assert CONFIG["DispatchSubmit"]["max_hit"] == 6
    assert CONFIG["WorkDispatch"]["attach"]["limit"] == "half"
    assert CONFIG["DispatchSubmit"]["enabled"] is True
    for limit, case in enumerate(CASES[1:-1], 1):
        assert case["pipeline_override"] == {
            "WorkDispatch": {"attach": {"limit": limit}},
            "WorkQuotaStart": {"enabled": False},
        }
    for case in CASES:
        switch, = case["option"]
        assert switch == ("全打工一键派遣" if case["name"] == "全打工" else "计算最优打工方案")
        definition = PI["option"][switch]
        assert definition["default_case"] == "Yes"
        for choice in definition["cases"]:
            quick = (choice["name"] == "Yes") == (case["name"] == "全打工")
            patch = choice["pipeline_override"]
            assert patch["WorkAuto"]["attach"]["quick"] is quick
            assert patch["WorkAutoMatch"]["enabled"] is patch["WorkAutoConfirm"]["enabled"] is (quick and case["name"] == "全打工")
    for node in CONFIG.values():
        if "routes" in node.get("attach", {}):
            attach = node["attach"]
            first = [attach["guard"]] if "guard" in attach else []
            assert [*first, *attach["routes"]] == node["next"]


@pytest.mark.parametrize("bad", [True, 0, -1, 7, 0.1, "1", None])
def test_invalid_limit_rejected(bad):
    with pytest.raises(ValueError):
        Dispatch(bad, print)


def test_details_recheck_the_destination_without_waiting_for_unrelated_animation():
    wait = CONFIG["WorkDispatch"]["post_wait_freezes"]
    assert wait["target"] == [173, 1176, 371, 73]
    assert 0 < wait["time"] <= wait["timeout"] <= 2250
    for node, after in (("DispatchOpenRow", "DispatchEmpty"), ("DispatchLeaveTeam", "DispatchScan")):
        assert not CONFIG[node].get("post_wait_freezes")
        assert CONFIG[node]["next"] == ["WorkRefreshGem", after]
        assert CONFIG[after]["recognition"]["param"]["custom_recognition"] == "Work.View"


def prepare(limit=1):
    state = Dispatch(limit, print)
    assert state.scan(ROWS) == "DispatchUp"
    assert state.scan(ROWS) == "DispatchDown"
    assert state.scan(ROWS) == "DispatchOpenRow"
    assert state.row_for_click(ROWS) == ROWS[0]
    assert state.row_for_click((replace(ROWS[0], status="completed"),)) is None
    assert state.review(EMPTY) == "DispatchPickOpen"
    return state


def test_insufficient_candidates_fails_instead_of_reporting_success():
    state = prepare(2)
    state.review(FULL)
    assert state.arm_receipt(FULL)
    running = (replace(ROWS[0], status="running"),)
    assert state.scan(running) == "DispatchShortfall"
    assert "还差 1 项" in state.summary
    assert state.summary == state.report("zh-CN", shortfall=True) == state.report("unknown", shortfall=True)
    for language, term in (("zh_tw", "還差 1 項"), ("en-US", "1 more needed"), ("ja_jp", "あと1件"), ("ko_kr", "1건이 더")):
        assert term in state.report(language, shortfall=True)
        assert term not in state.report(language)
    assert state.sent == 1 and not state.arm_receipt(FULL)


def board(*statuses):
    return tuple(replace(ROWS[0], top=226 + i * 164, fingerprint=str(i), status=status)
                 for i, status in enumerate(statuses))


def survey(state, rows):
    assert state.scan(rows) == "DispatchUp"
    assert state.scan(rows) == "DispatchDown"
    return state.scan(rows)


def test_limited_mode_never_uses_unverified_batch_even_when_everything_fits():
    rows = board("running", "running", "available", "available", "available")
    for limit in range(1, 7):
        state = Dispatch(limit, print, quick=True)
        route = survey(state, rows)
        assert not state.batch_matches(rows) and not state.batch_allowed()
        if limit <= 2:
            assert route == "DispatchFinish"
        else:
            assert route == "DispatchOpenRow" and state.target == 2 and state.quick


@pytest.mark.parametrize("change", ["unchanged", "missing", "replaced", "reset"])
def test_batch_rejects_ambiguous_receipt(change):
    before = page_items(board("running", "available", "available"))
    after = {"unchanged": before, "missing": before[:2], "replaced": (*before[:2], replace(before[2], key="x")),
             "reset": page_items(board("available", "running", "running"))}[change]
    with pytest.raises(ValueError):
        dispatch.batch_receipt(before, after, 2)


def test_red_text_is_rejected_even_when_there_is_a_vacancy():
    for kind in ("four", "fighter", None):
        state = Dispatch(1, print)
        rows = (replace(ROWS[0], reward=None),)
        assert survey(state, rows) == "DispatchOpenRow"
        empty = replace(EMPTY, need=Requirement(kind, 4), prizes=(FIXED, Prize(None, "blue", 56, 400)))
        full = replace(empty, members=4, base=4, extra=0, matched=3, green=False, paired=0)
        assert state.review(empty) == ("DispatchPickOpen" if kind else "DispatchForm")
        assert state.review(full) == "DispatchLeaveTeam"
        assert not state.arm_receipt(full)
        assert state.scan(rows) == "DispatchShortfall"
        assert ("four" in state.scarce) == (kind == "four")


def test_empty_offers_only_until_all_seen_then_one_team_and_reuse_after_reorder():
    rows = board("available", "available", "available")
    state = Dispatch(2, print)
    hard = replace(EMPTY, need=Requirement("healer", 5))
    assert survey(state, rows) == "DispatchOpenRow"
    for i, sample in enumerate((EMPTY, hard, EMPTY)):
        assert state.target == i and state.review(sample) == "DispatchLeaveTeam"
        assert state.scan(rows) == "DispatchOpenRow"
    assert state.target == 1 and state.review(hard) == "DispatchPickOpen"
    team = replace(FULL, need=hard.need, matched=5)
    assert state.review(team) == "DispatchSubmit" and state.arm_receipt(team)
    after = (replace(rows[2], top=226), replace(rows[0], top=390), replace(rows[1], top=554, status="running"))
    assert survey(state, after) == "DispatchOpenRow"
    assert state.target == 0 and state.details == {0: EMPTY, 1: EMPTY} and state.selected is None
    assert state.review(EMPTY) == "DispatchPickOpen"
    assert state.review(FULL) == "DispatchSubmit"


@pytest.mark.parametrize("active", [0, 2, 4, 5, 6, 7])
def test_fixed_six_submits_exactly_the_shortfall_and_checks_every_receipt(active):
    # 离散行模型独立验证每份回执。分页与已在岗数另用实拍覆盖。
    state = Dispatch(6, lambda _: None)
    rows = board(*(["running"] * active + ["available"] * 8))
    route = survey(state, rows)
    sent = []
    for _ in range(24):
        if route == "DispatchFinish":
            break
        assert route == "DispatchOpenRow"
        index = state.target
        assert index is not None and rows[index].status == "available"
        route = state.review(EMPTY)
        if route == "DispatchLeaveTeam":
            route = state.scan(rows)
            continue
        assert route == "DispatchPickOpen" and state.review(FULL) == "DispatchSubmit"
        assert state.arm_receipt(FULL) and not state.arm_receipt(FULL)
        assert state.sent == len(sent)  # 仍未核对，不可提前计数。
        sent.append(index)
        rows = tuple(replace(row, status="running") if i == index else row for i, row in enumerate(rows))
        route = state.scan(rows)
    assert route == "DispatchFinish"
    assert state.sent == len(set(sent)) == max(0, 6 - active)
    assert state.running == max(6, active)


def test_mixed_conditions_cannot_be_reused_for_identical_rows_after_sort():
    d = Dispatch(2, print)
    rows = board("available", "available", "available")
    rows = (rows[0], replace(rows[1], fingerprint=rows[0].fingerprint), rows[2])
    d.board = page_items(rows)
    d.details = {0: EMPTY, 1: replace(EMPTY, need=Requirement("healer", 4)), 2: EMPTY}
    d._reuse(tuple(reversed(d.board)))
    assert d.details == {0: EMPTY}
    d.details = {0: EMPTY, 1: EMPTY, 2: EMPTY}
    d._reuse(tuple(reversed(d.board)))
    assert d.details == {0: EMPTY, 1: EMPTY, 2: EMPTY}


def test_incomplete_formation_is_only_accepted_when_stable_and_not_empty():
    state = prepare()
    partial = replace(FULL, members=1, matched=1, base=1, extra=0, green=False, paired=0)
    assert not state.observe_formation(partial, 1)
    assert not state.observe_formation(FULL, 1.1)
    assert not state.observe_formation(partial, 1.2)
    assert state.observe_formation(partial, 1.5)
    assert state.review(partial) == "DispatchLeaveTeam"
    assert not state.arm_receipt(FULL)
    assert not state.arm_receipt(partial)


def test_assignment_failure_does_not_retry_same_team_or_report_success():
    state = prepare()
    assert not state.observe_formation(EMPTY, 0)
    assert not state.observe_formation(EMPTY, 4.99)
    assert state.observe_formation(EMPTY, 5)
    assert state.review(EMPTY) == "DispatchLeaveTeam"
    assert state.scan(ROWS) == "DispatchShortfall"
    assert state.sent == 0 and state.rejected == {0}


def test_probability_alone_never_changes_dispatch_or_discards_a_formed_team():
    state = prepare()
    state.details[1] = replace(EMPTY, prizes=(FIXED, replace(MAIN, chance=100, amount=999)))
    unknown = replace(FULL, prizes=(FIXED, replace(MAIN, chance=None)))
    assert not state.observe_formation(FULL, 0)
    assert state.observe_formation(unknown, 1)
    assert state.review(unknown) == "DispatchSubmit"
    assert not state.arm_receipt(replace(FULL, base=0))
    assert not state.arm_receipt(replace(FULL, extra=0))
    assert state.arm_receipt(replace(FULL, prizes=(FIXED, replace(MAIN, chance=1))))


def test_second_review_before_submit_and_guard():
    state = prepare()
    assert state.review(FULL) == "DispatchSubmit"
    for key, value in (("extra", 3), ("base", 4), ("need", Requirement("wood", 4)),
                       ("prizes", (FIXED, replace(MAIN, name=None))), ("members", 0)):
        assert not state.arm_receipt(replace(FULL, **{key: value}))
    assert state.arm_receipt(FULL)
    assert not state.arm_receipt(FULL)
    running = (replace(ROWS[0], status="running"),)
    assert state.scan(running) == "DispatchFinish"
    assert state.sent == 1


def test_no_transition_does_not_retry():
    state = prepare()
    state.review(FULL)
    assert state.arm_receipt(FULL)
    state.scan(ROWS)
    state.scan(ROWS)
    with pytest.raises(ValueError, match="未确认目标"):
        state.scan(ROWS)
    assert state.sent == 0 and not state.arm_receipt(FULL)


def test_reset_blocks_commit(monkeypatch):
    state = prepare()
    state.review(FULL)
    monkeypatch.setattr(dispatch, "server_day", lambda: "new day")
    with pytest.raises(ValueError, match="跨服日"):
        state.arm_receipt(FULL)


def test_receipt_preserves_counts_and_checks_target():
    a, = page_items(ROWS)
    b = replace(a, key="b")
    board = (a, a, b)
    assert verify_receipt(board, (b, a, replace(a, status="running")), 1)
    for after in ((a, replace(a, status="running")), (a, a, replace(b, status="running")), board):
        assert not verify_receipt(board, after, 1)


def test_partial_board_and_unknown_rows():
    state = prepare()
    with pytest.raises(ValueError):
        state.scan((replace(ROWS[0], status="unknown"),))
    with pytest.raises(ValueError):
        state.scan((*ROWS, replace(ROWS[0], top=555)))


def test_same_reward_different_condition():
    state = prepare()
    with pytest.raises(ValueError, match="条件"):
        state.review(replace(FULL, need=Requirement("wood", 4)))


def test_stuck_scroll_at_partial_row_never_used():
    state = Dispatch(1, print)
    state.trailing_partial = True
    state.scan(ROWS)
    state.scan(ROWS)
    assert state.scan(ROWS) == state.scan(ROWS) == "DispatchDown"
    with pytest.raises(ValueError, match="截断行"):
        state.scan(ROWS)
    assert not state.board and not state.sent


def test_one_pass_keeps_duplicate_offers_separate_and_never_forms_before_bottom():
    state = Dispatch(5, lambda _: None, shifts=True)
    def window(keys):
        return tuple(replace(ROWS[0], fingerprint=k, top=226 + i * 164) for i, k in enumerate(keys))

    # 第一、三、四行同名同奖，第三和第六行的条件不同。交叠两行不能重复进详情。
    pages = tuple(map(window, ("abaac", "acdef", "efghi")))
    state.trailing_partial = True
    assert state.scan(pages[0]) == "DispatchUp"
    for n, (page, expected) in enumerate(zip(pages, (range(5), range(5, 8), range(8, 10)))):
        state.trailing_partial = n != 2
        step = state.scan(page)
        for i in expected:
            assert step == "DispatchOpenRow" and state.target == i
            assert not state.board and not state.can_send(FULL)
            hit = state.row_for_click(page)
            assert hit is page[i - len(state.prefix) + len(page)]
            empty = replace(EMPTY, need=Requirement("healer" if i == 2 else "fighter", 4))
            assert state.review(empty) == "DispatchLeaveTeam"
            step = state.scan(page)
        assert step == "DispatchDown" and not state.picker and not state.board
    assert state.scan(pages[-1]) == "DispatchOpenRow" and state.target == 10
    assert not state.prefix and len(state.board) == 11
    assert state.review(EMPTY) == "DispatchPickOpen" and state.picker.survey
    assert state.details[0] == state.details[3] != state.details[2]
    assert tuple(state.details) == tuple(range(11))


@pytest.mark.parametrize("resolved", [True, False])
def test_ambiguous_overlap_restarts_once_and_discards_previews(resolved):
    def window(keys):
        return tuple(replace(ROWS[0], fingerprint=k, top=226 + i * 164) for i, k in enumerate(keys))

    first, middle, last = map(window, ("xyaba", "yabac", "abaca"))
    state = Dispatch(5, lambda _: None, shifts=True)
    state.trailing_partial = True
    assert state.scan(first) == "DispatchUp"
    for i in range(5):
        assert state.scan(first) == "DispatchOpenRow" and state.target == i
        assert state.review(EMPTY) == "DispatchLeaveTeam"
    assert state.scan(first) == "DispatchDown"
    state.trailing_partial = False
    assert state.scan(last) == "DispatchUp"
    assert not state.details and not state.prefix and not state.board and not state.sent
    assert state.row_for_click(last) is None
    state.trailing_partial = True
    assert state.scan(first) == "DispatchUp"
    assert state.scan(first) == "DispatchDown"
    if resolved:
        assert state.scan(middle) == "DispatchDown"
    state.trailing_partial = False
    assert state.scan(last) == "DispatchDown" and not state.board
    if resolved:
        assert state.scan(last) == "DispatchOpenRow" and state.target == 2
        assert "".join(row.key for row in state.board) == "xyabaca"
    else:
        with pytest.raises(ValueError, match="重叠有歧义"):
            state.scan(last)
    assert not state.sent and not state.can_send(FULL)


def test_skipped_page_only_restarts_the_read_only_scan():
    first = board(*["available"] * 5)
    skipped = tuple(replace(row, fingerprint=f"new{i}") for i, row in enumerate(first))
    state = Dispatch(1, lambda _: None)
    assert state.scan(first) == "DispatchUp"
    assert state.scan(first) == state.scan(skipped) == "DispatchDown"
    assert state.scan(skipped) == "DispatchUp"
    assert state.rescanned and not state.board and not state.sent


def test_ambiguous_receipt_never_restarts_dispatch():
    first, last = (tuple(replace(ROWS[0], fingerprint=k, top=226 + i * 164)
                         for i, k in enumerate(keys)) for keys in ("xyaba", "abaca"))
    state = Dispatch(5, lambda _: None, confirming=True, board=page_items(first), target=0)
    assert state.scan(first) == "DispatchUp"
    assert state.scan(first) == state.scan(last) == "DispatchDown"
    with pytest.raises(ValueError, match="重叠有歧义"):
        state.scan(last)
    assert state.confirming and not state.rescanned and not state.sent


def test_late_running_job_blocks_the_entire_shift_after_read_only_visits():
    state = Dispatch(5, lambda _: None, shifts=True)
    rows = board(*["available"] * 5)
    state.trailing_partial = True
    assert state.scan(rows) == "DispatchUp"
    for i in range(5):
        assert state.scan(rows) == "DispatchOpenRow" and state.target == i
        assert state.review(EMPTY) == "DispatchLeaveTeam"
    assert state.scan(rows) == "DispatchDown"
    last = tuple(replace(r, fingerprint=str(i+2), status="running" if i == 4 else "available")
                 for i, r in enumerate(rows))
    state.trailing_partial = False
    assert state.scan(last) == "DispatchDown"
    assert state.scan(last) == "DispatchFinish" and state.waiting
    assert not state.sent and not state.picker and not state.queue and not state.planned


def test_preview_rechecks_content_and_tolerates_only_measured_border_jitter():
    rows = board(*["available"] * 5)
    state = Dispatch(5, lambda _: None, shifts=True)
    state.trailing_partial = True
    assert state.scan(rows) == "DispatchUp"
    assert state.scan(rows) == "DispatchOpenRow"
    jittered = tuple(replace(r, top=r.top-(i < 2)) for i, r in enumerate(rows))
    assert state.row_for_click(jittered) is jittered[0]
    assert state.row_for_click(tuple(replace(r, top=r.top+2) for r in rows)) is None
    changed = (*rows[:-1], replace(rows[-1], status="running"))
    assert state.row_for_click(changed) is None
    assert state.review(EMPTY) == "DispatchLeaveTeam"
    with pytest.raises(ValueError, match="窗口发生变化"):
        state.scan(changed)
    assert not state.board and not state.sent and not state.can_send(FULL)


def test_interrupted_survey_discards_partial_pool_retries_once_and_returns_to_list():
    import numpy as np
    from work.picker import CANCEL

    rows = board(*["available"] * 5)
    state = Dispatch(5, lambda _: None, shifts=True)
    assert survey(state, rows) == "DispatchOpenRow"
    for _ in range(4):
        assert state.review(EMPTY) == "DispatchLeaveTeam"
        assert state.scan(rows) == "DispatchOpenRow"
    for attempt in range(2):
        assert state.review(EMPTY) == "DispatchPickOpen"
        picker = state.picker
        assert picker.survey and not state.pool.scouted
        picker.unexpected = np.empty((0,))
        picker.route = CANCEL
        with pytest.raises(ValueError, match="未确认"):
            state.finish_cancel()
        picker.confirmed = True
        pool = state.pool
        state.finish_cancel()
        assert state.pool is not pool and not state.pool.scouted
        assert state.scan(rows) == ("DispatchOpenRow" if not attempt else "DispatchShortfall")
    assert state.sent == 0 and not state.queue and not state.can_send(FULL)


def test_long_traversal_reuses_quotes_without_repeating_team_formation():
    from tools.simulate_work import exercise
    sample = exercise(13, 0, 5, quick=False, spread=True)
    assert sample["running"] == sample["new"] == 5
    # 联合配队预读完整的 13 个可派条件，不在每次派出后重复预选。
    assert sample["verified_previews"] == 13 and sample["exhaustive_previews"] == 55
    assert sample["formations"] == 5
    assert 0 < sample["operations"]["DispatchDown"] <= CONFIG["DispatchDown"]["max_hit"]


def test_no_progress_retries_only_the_scroll():
    state = Dispatch(5, print)
    first = board(*["available"] * 5)
    lower = tuple(replace(r, fingerprint=str(i+3), status="available") for i, r in enumerate(first))
    assert state.scan(first) == "DispatchUp"
    assert state.scan(first) == state.scan(lower) == "DispatchDown"
    assert state.scan(lower) == "DispatchOpenRow"
    for i in range(3, 8):
        assert state.target == i and state.review(EMPTY) == "DispatchLeaveTeam"
        assert state.scan(lower) == ("DispatchOpenRow" if i < 7 else "DispatchUp")
    assert state.target == 2
    assert state.scan(lower) == state.scan(lower) == "DispatchUp"
    assert state.scan(first) == "DispatchOpenRow"
    assert state.row_for_click(first) == first[2] and state.scroll_retries == 0

    stuck = Dispatch(5, print)
    stuck.board, stuck.phase, stuck.target = page_items(first) + page_items(lower)[2:], "inspect", 0
    for _ in range(3):
        assert stuck.scan(lower) == "DispatchUp"
    with pytest.raises(ValueError, match="两次重试"):
        stuck.scan(lower)
    assert not stuck.sent and not stuck.confirming


def test_seek_rejects_scroll_in_wrong_direction():
    state = Dispatch(5, print)
    rows = board(*["available"] * 10)
    state.board = page_items(rows)
    state.phase = "inspect"
    state.target = 0
    assert state.scan(rows[3:8]) == "DispatchUp"
    with pytest.raises(ValueError, match="滑动方向异常"):
        state.scan(rows[4:9])


def test_one_pixel_rebound_requires_a_new_stable_read_before_counting():
    state = Dispatch(1, print)
    steady = (replace(ROWS[0], status="running"),)
    shifted = (replace(steady[0], top=225),)
    assert state.scan(steady) == "DispatchUp"
    assert state.scan(steady) == "DispatchDown"
    assert state.scan(shifted) == "DispatchDown"
    assert not state.board
    assert state.scan(shifted) == "DispatchFinish"
    assert state.running == 1

    wobble = Dispatch(1, print)
    for page in (steady, steady, shifted, steady):
        wobble.scan(page)
    with pytest.raises(ValueError, match="两次重试"):
        wobble.scan(shifted)
    assert not wobble.board and not wobble.sent


def test_short_terminal_movement_only_retries_the_swipe():
    rows = board(*["running"] * 5)
    end = (329, 493, 658, 822, 986)
    initial = (350, 514, 679, 843, 1008)
    page = page_items(rows)
    assert dispatch.short_advance(page, initial, end)
    assert not dispatch.short_advance(page, end, initial)
    assert not dispatch.short_advance(page, initial, (*end[:-1], 985))  # 部分行位移不同
    assert not dispatch.short_advance(page, initial, tuple(y - 164 for y in initial))
    assert not dispatch.short_advance(page, initial, end[:-1])
    assert not dispatch.short_advance((page[0],) * 5, initial, end)
    assert not dispatch.short_advance((*page[:4], page[0]), initial, end)
    state = Dispatch(5, print)
    assert state.scan(rows) == "DispatchUp"
    assert state.scan(rows) == "DispatchDown"

    def moved(dy):
        return tuple(replace(row, top=row.top - dy) for row in rows)

    for shift in (4, 8):
        assert state.scan(moved(shift)) == "DispatchDown"
        assert not state.board and not state.sent and len(state.pages) == 1
    with pytest.raises(ValueError, match="两次重试"):
        state.scan(moved(12))
    assert not state.board and not state.sent


def test_content_repeated_at_new_offset_never_used():
    state = Dispatch(1, print)
    state.scan(ROWS)
    state.scan(ROWS)
    with pytest.raises(ValueError, match="位置未稳定"):
        state.scan((replace(ROWS[0], top=329),))
    assert not state.board and not state.sent


def test_multiple_pages_and_seek_back_to_target():
    state = Dispatch(5, print)
    def make(keys):
        return tuple(replace(ROWS[0], fingerprint=k, top=226 + i * 164) for i, k in enumerate(keys))
    first, middle, bottom = map(make, ("abcde", "defgh", "fghij"))
    assert state.scan(first) == "DispatchUp"
    assert state.scan(first) == state.scan(middle) == state.scan(bottom) == "DispatchDown"
    # 从末屏直接开始预读，前五行也要在随后向上定位时找到。
    assert state.scan(bottom) == "DispatchOpenRow"
    for i in range(5, 10):
        assert state.target == i
        assert state.review(EMPTY) == "DispatchLeaveTeam"
        assert state.scan(bottom) == ("DispatchOpenRow" if i < 9 else "DispatchUp")
    for i in (4, 3):
        assert state.scan(middle) == "DispatchOpenRow" and state.target == i
        assert state.review(EMPTY) == "DispatchLeaveTeam"
    assert state.scan(middle) == "DispatchUp"
    assert len(state.board) == 10
    assert state.scan(first) == "DispatchOpenRow"
    assert state.row_for_click(first) == first[2]


@pytest.mark.evidence
def test_unlisted_conditions_are_kept_by_position_through_exit(monkeypatch):
    from types import SimpleNamespace
    from custom.reco.dispatch import DispatchView
    from tools.measure.work_dispatch import DISPATCH, read
    from work import vision

    # 模拟还没有图标模板的两项。其余识别均使用实拍，两个任务的奖励完全相同。
    monkeypatch.setattr(vision, "condition_scores", lambda image, offset=0: {})
    board_image = read(DISPATCH / "01-board.png")
    rows = vision.read_rows(board_image)
    state = Dispatch(5, print)
    session = SimpleNamespace(dispatch=state)
    assert survey(state, rows) == "DispatchOpenRow"

    def hit(node, image):
        return DispatchView.check(None, session, node, image) is not None

    for index, first, other in ((0, "05-ticket", "21-ticket-two"), (1, "21-ticket-two", "05-ticket")):
        before = read(DISPATCH / f"{first}.png")
        assert state.target == index and hit("DispatchOpenRow", board_image)
        assert not hit("DispatchEmpty", read(DISPATCH / "06-ticket-formed.png"))
        assert hit("DispatchEmpty", before) and state.team.need.kind is None
        assert state.review(state.team) == "DispatchLeaveTeam"
        assert not hit("DispatchFormAllowed", before)
        assert not hit("DispatchCanLeave", read(DISPATCH / f"{other}.png"))
        assert hit("DispatchCanLeave", before)
        assert state.scan(rows) == "DispatchOpenRow"
    assert set(state.unknown_conditions) == {(0, False), (1, False)}


def test_quick_rechecks_list_and_day(monkeypatch):
    rows = board("running", "running", "available", "available", "available")
    state = Dispatch("all", print, quick=True)
    assert not state.batch_allowed()
    assert state.batch_matches(rows) and state.batch_allowed()
    assert not state.batch_matches(())
    assert not state.batch_matches(board("completed", "available"))
    state.limit = 5
    assert not state.batch_matches(rows) and not state.batch_allowed()
    monkeypatch.setattr(dispatch, "server_day", lambda: "tomorrow")
    with pytest.raises(ValueError, match="跨服日"):
        state.batch_allowed()


def test_count_and_optimality_across_reordered_boards():
    from tools.simulate_work import scenarios
    cases = list(scenarios())
    assert len(cases) == 50
    assert sum(case["exit"] == "DispatchShortfall" for case in cases) == 2
    assert all(row["verified_previews"] <= row["exhaustive_previews"] for row in cases)
    assert sum(row["verified_previews"] for row in cases) < sum(row["exhaustive_previews"] for row in cases)
    for row in cases:
        for node, hits in row["operations"].items():
            if node in CONFIG and "max_hit" in CONFIG[node]:
                assert hits <= CONFIG[node]["max_hit"], (node, row)


@pytest.mark.evidence
def test_replay_with_framework():
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", __name__],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=85,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from device import DEFAULT_RESOURCE, load_bundle, register_agent_customs
    from tools.measure.startup import LoginSlides, bind
    from probe_pipeline import read_frame

    evidence = ROOT / "DevDocs/evidence/dispatch-20261226"
    frames = {int(p.name[:2]): read_frame(p) for p in evidence.glob("??-*.png")
              if int(p.name[:2]) in (1, 2, 3, 5, 6, 8, 9, 18, 21, 22, 24, 25, 30)}
    frames[86] = read_frame(evidence.parent / "assistant-20261226/86-work-entry.png")
    resource = load_bundle(DEFAULT_RESOURCE)
    register_agent_customs(resource)

    def swipe(controller, x1, y1, x2, y2, duration):
        controller.inputs.append(["swipe", x1, y1, x2, y2])
        controller.frame = next(controller.frames, controller.frame)
        return True

    LoginSlides.swipe = swipe
    controller, tasker = bind(resource, [frames[18]])
    fast = {key: {"timeout": 1300, "rate_limit": 75, "post_wait_freezes": 0, "post_delay": 0}
            for key in (*CONFIG, *json.loads((ROOT / "assets/resource/base/pipeline/daily/work_picker.json").read_text(encoding="utf8")))}
    for key in ("WorkAutoOpen", "WorkAutoInspect", "WorkAutoClaim", "WorkAutoAfterReceipt", "QuestCloseReward"):
        fast[key] = {"timeout": 1450, "rate_limit": 75, "post_wait_freezes": 0}
    # 主页与收尾都屏蔽旧昵称 ROI。必须只依赖主页拳头、饮料和打工定位针。
    frames[18][68:104, 118:263] = 0

    def run(limit, steps, success=True, *, quick=False, check=None):
        controller.inputs.clear()
        controller.frame = frames[18]
        controller.frames = iter(frames[num] for num in steps)
        opts = CASES[limit]["pipeline_override"]
        switch = PI["option"]["计算最优打工方案"]
        parent, = (c for c in switch["cases"] if c["name"] == ("No" if quick else "Yes"))
        opts = {**parent["pipeline_override"], **opts}
        overrides = {**opts, **{k: {**v, **opts.get(k, {})} for k, v in fast.items()}}
        result = tasker.post_task("WorkAuto", overrides).wait().get()
        names = [node.name for node in result.nodes]
        assert result.status.succeeded == success, (names, controller.inputs)
        assert names.count("WorkAutoOpen") == 1 and names.count("WorkDispatch") <= 1, names
        assert not set(names).intersection({"DispatchHome", "DispatchNickname", "DispatchIdentity"}), names
        assert sum(1 for event in controller.inputs if event[0] == "click"
                   and abs(event[1] - 659) <= 6 and abs(event[2] - 469) <= 4) == 1, controller.inputs
        if success:
            assert names[-1] == "AtHomepage_Template" and names.count("NavReturn") == 1, names
            middle = names[names.index("WorkAutoOpen"):names.index("DispatchFinish")]
            assert not {"AtHomepage_Template", "BackToHomepage_Template", "NavReturn"}.intersection(middle), names
        if check is not None:
            check(names)
            assert len(steps) == len(controller.inputs)
        return Counter(names)

    # 只替换首行和计时条。选人步骤均为 16608 连续实拍，没有使用模拟的绿字授权。
    from tools.measure.work_picker import frame as shot
    from work.vision import read_rows, read_team
    frames[96] = read_frame(evidence.parent / "ci-pipelines-20261227/07b-empty-2.png")
    for limit in (1, 5):
        finished = run(limit, [96, 18])
        assert finished["WorkBoardCleared"] == finished["DispatchFinish"] == 1
        assert not any(finished[k] for k in ("DispatchScan", "DispatchPickOpen", "DispatchSubmit", "WorkAutoClaim"))
        assert len(controller.inputs) == 2
    home = evidence.parent / "guild-20261229/51-tour-empty.png"
    frames[51] = read_frame(home)
    for i in range(1, 8):
        frames[200+i] = shot(i)
    board = frames[1].copy()
    board[226:367] = shot(27)[493:634]
    frames[90] = board
    frames[91] = board.copy()
    frames[91][275:353, 240:612] = frames[25][933:1011, 240:612]
    assert read_rows(frames[91])[0].status == "running"
    survey = [90, 90, 90, 51]
    picks = list(range(201, 207))
    names = run(1, [*survey, *picks, 207, 91, 18])
    assert names["DispatchSubmit"] == names["DispatchPickConfirm"] == 1
    assert names["DispatchPickMember"] == 5 and names["DispatchScan"] == 4
    assert not names["DispatchForm"] and not names["WorkAutoMatch"]
    assert controller.inputs.count(["click", 452, 1211]) == 2  # 选人确定和派遣各一次
    names = run(1, [*survey, 207, 91, 18], quick=True)
    assert names["DispatchSubmit"] == names["DispatchForm"] == 1
    assert not names["DispatchPickOpen"] and not names["WorkAutoMatch"]

    # 原始列表前三行是困难券，末行是贴纸。只剩一格时应直接点贴纸，核对绿字和原行回执。
    rows = read_rows(frames[1])
    assert [r.reward for r in rows] == ["困难模式入场券"] * 3 + [None, STICKER]
    names = run(1, [1, 1, 1, 2, 3, 25, 18], quick=True)
    assert names["DispatchOpenRow"] == names["DispatchForm"] == names["DispatchSubmit"] == 1
    assert [event for event in controller.inputs if event[:2] == ["click", rows[-1].click[0]]] == [
        ["click", *rows[-1].click]
    ]
    # 打开详情时丢失一次点击，重新识别原列表并定位同一项。派遣仍只有一次。
    names = run(1, [1, 1, 1, 1, 2, 3, 25, 18], quick=True)
    assert names["DispatchOpenRow"] == names["FlowReenterFirst"] == names["DispatchSubmit"] == 1
    assert controller.inputs.count(["click", *rows[-1].click]) == 2

    # 先领报酬。左上角昵称不可见也能完成，已在岗任务不重复提交。
    fresh = evidence.parent / "refresh-20261227/34-work-search-frames"
    observed = (4, 5, 6, 15, 17, 19, 21, 23, 27)
    for i in observed:
        frames[100 + i] = read_frame(next(fresh.glob(f"{i:03}-*.png")))
    frames[127][68:104, 118:263] = 0
    names = run(5, [100 + i for i in observed])
    assert names["WorkAutoClaim"] == names["WorkDispatch"] == names["DispatchFinish"] == 1
    assert not names["WorkAutoMatch"] and not names["WorkAutoConfirm"] and not names["DispatchSubmit"]

    # 合成 4 项在岗、1 项待派。红字 0/4、五人双箭头仍须退出并报缺额。
    frames[92] = board.copy()
    for y in (391, 555, 720, 884):
        frames[92][y+49:y+127, 240:612] = frames[25][933:1011, 240:612]
    frames[93] = frames[207].copy()
    frames[93][920:975, 94:545] = frames[51][920:975, 94:545]
    red = read_team(frames[93])
    assert red.green is False and red.paired == 5
    for quick in (True, False):
        names = run(5, [92, 92, 92, 51, *([] if quick else picks), 93, 92], success=False, quick=quick)
        assert names["DispatchShortfall"] and names["DispatchLeaveTeam"] == 1
        assert not names["DispatchSubmit"] and not names["WorkAutoMatch"]
    # 同一完整任务内做两队，用真实选人卡、绿字以及不同加成的回执确认。
    from tools.replay.work_round import two_jobs, verify as verify_round
    series = list(two_jobs())
    frames.update(enumerate(series, 400))
    run(5, list(range(401, 400 + len(series))), check=verify_round)

    # 送达确认失败时只核表，不能重复点击同坐标的提交键。
    names = run(1, [*survey, *picks, 207, 90, 90, 90], success=False)
    assert names["DispatchSubmit"] == names["DispatchPickConfirm"] == 1
    names = run(1, [86, 86, 86], success=False)
    assert names["WorkAutoClaim"] == 1 and not names["WorkDispatch"]
    assert not names["DispatchOpenRow"] and not names["DispatchSubmit"]


if __name__ == "__main__":
    replay()

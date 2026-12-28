"""实拍列表跨屏去噪、计数、提交复查与拒绝分支。"""

from collections import Counter
from dataclasses import replace

import pytest

from tools.measure.work_pages import BOARD, STARTS, measure, read, scan_frames, vision
from work.dispatch import Dispatch, locate


@pytest.fixture
def state():
    return Dispatch(5, lambda _: None)


def test_refresh_reorders_duplicates_and_damps_moving_rows(state):
    from tools.measure.work_dispatch import ROUTINES
    from tools.measure.work_pages import measure_refresh

    info = measure_refresh()
    assert (info["rows"], info["same"], info["different"]) == (375, 9503, 60622)
    assert info["coach_33"][4] > 1.25 and info["coach_33"][5] > 1.75
    moved = vision.read_rows(read(ROUTINES / "33-work-topup-frames/019-DispatchScan.png"))
    settled = vision.read_rows(read(ROUTINES / "33-work-topup.png"))
    assert not state.observe(moved, True)
    assert not state.observe(settled, True)
    assert not state.rows and not state.samples
    assert state.observe(settled, True) and state.rows == settled
    assert not state.observe(settled, True)
    assert not state.observe(settled, False)
    changed = (replace(settled[0], status="running"), *settled[1:])
    assert not state.observe(changed, False)
    assert not state.observe((), True)
    assert not state.observe(changed, False)
    assert state.observe(changed, False)


def test_measure_real_same_and_different_pairs():
    data = measure()
    assert data["bit_deltas"] == [3, 0, 0]
    assert (data["same"], data["different"]) == (38, 397)


@pytest.mark.parametrize("prefix", ["91", "92"])
def test_live_list_keeps_all_rows_and_stops_without_dispatch(state, prefix):
    observed = []
    for path in scan_frames(prefix):
        frame = read(path)
        rows = vision.read_rows(frame)
        state.trailing_partial = vision.has_trailing_partial(frame, rows)
        observed.append(state.scan(rows))
    assert observed[-1] == "DispatchFinish"
    assert set(observed[:-1]) == {"DispatchDown", "DispatchUp"}
    assert len(state.board) == 13
    assert Counter(row.status for row in state.board) == {"completed": 3, "running": 10}
    assert len(state.samples) == len(set(BOARD)) == 10
    assert [locate(state.board, page) for page in state.pages] == list(dict.fromkeys(STARTS))
    assert state.sent == 0 and not state.details


def scan_pair():
    paths = scan_frames()
    first = vision.read_rows(read(paths[1]))[4]
    second = vision.read_rows(read(paths[2]))[1]
    assert first.fingerprint != second.fingerprint
    return tuple(replace(row, status="available", top=226) for row in (first, second))


def test_recheck_before_click_and_after_submit_uses_first_sample(state):
    a, b = scan_pair()
    assert state.scan((a,)) == "DispatchUp"
    assert state.scan((a,)) == "DispatchDown"
    assert state.scan((a,)) == "DispatchOpenRow"
    assert state.row_for_click((b,)) is b
    assert len(state.samples) == len(state.aliases) == 1
    assert state.samples[a.fingerprint][1] is a.sample
    state.confirming, state.phase, state.limit, state.previous = True, "top", 1, ()
    after = (replace(b, status="running"),)
    assert state.scan(after) == "DispatchUp"
    assert state.scan(after) == "DispatchDown"
    assert state.scan(after) == "DispatchFinish"
    assert state.sent == 1 and len(state.samples) == len(state.aliases) == 1


def test_collision_reward_change_and_unknown_after_scan_fail_closed(state):
    a, b = scan_pair()
    state.scan((a,))
    state.scan((a,))
    state.scan((a,))
    with pytest.raises(ValueError, match="冲突"):
        state.row_for_click((replace(a, reward=None),))
    changed = replace(b.sample, count=tuple(value + 0.3 for value in b.sample.count))
    with pytest.raises(ValueError, match="冲突"):
        state.row_for_click((replace(a, sample=changed),))
    with pytest.raises(ValueError, match="全表以外"):
        state.row_for_click((replace(b, sample=changed),))
    assert len(state.samples) == 1


def test_ambiguous_overlap_and_chained_drift_cannot_authorize_click(state):
    a, _ = scan_pair()
    def shifted(delta, key):
        title = (a.sample.title[0] + delta, *a.sample.title[1:])
        return replace(a, fingerprint=key, sample=replace(a.sample, title=title))
    state.scan((a,))
    state.scan((shifted(0.6, "near"),))
    assert len(state.samples) == 1
    assert state.scan((shifted(1.2, "new"),)) == "DispatchDown"
    assert len(state.samples) == 2
    with pytest.raises(ValueError, match="多个参照"):
        state.scan((shifted(0.6, "near"),))


def test_single_visit_rechecks_real_board_and_rejects_old_reentry():
    from tools.measure.work_dispatch import ROUTINES
    from tools.measure.work_visit import measure_visit

    result = measure_visit(ROUTINES / "43-work-single-visit.json")
    assert result["rounds"] == [{"rows": 14, "running": 5, "after": "WorkDispatch"}]
    assert result["visits"] == 1 and not result["claim"] and result["new"] == result["submitted"] == 0
    with pytest.raises(ValueError, match="途中"):
        measure_visit(ROUTINES / "34-work-settled.json")


def test_one_visit_claims_then_fills_real_vacancies_and_rechecks_every_dispatch():
    from tools.measure.work_dispatch import ROUTINES
    from tools.measure.work_visit import measure_visit, replay_frames

    path = ROUTINES / "44-work-claim-and-fill.json"
    result = measure_visit(path)
    assert result["visits"] == 1 and result["claim"]
    assert result["target"] == 5 and result["new"] == result["submitted"] == 2
    assert [(r["rows"], r["running"], r["after"]) for r in result["rounds"]] == [
        (12, 3, "WorkDispatch"), (12, 4, "DispatchSubmit"), (12, 5, "DispatchSubmit"),
    ]
    assert [(r["base"], r["extra"]) for r in result["rounds"][1:]] == [(4, 2), (3, 1)]
    trace, frames = replay_frames(path)
    assert len(trace) == 185 and len(frames) == 90
    assert trace.count("NavReturn") == 1 and trace.count("WorkAutoOpen") == 1
    assert trace.index("WorkAutoClaim") < trace.index("WorkAutoAfterReceipt") < trace.index("WorkDispatch")


def test_real_terminal_scroll_does_not_create_a_page_or_authorize_dispatch():
    from tools.measure.work_pages import measure_last_scroll

    result = measure_last_scroll()
    rows = result["scans"]
    assert rows[-2]["shift"] == [21, 21, 21, 21, 22]
    assert rows[-3]["pages"] == rows[-2]["pages"] == rows[-1]["pages"] == 3
    assert all(not row["board"] and not row["simulated_repeat"] for row in rows[:-1])
    assert rows[-2]["next"] == "DispatchDown"
    assert rows[-1]["simulated_repeat"] and rows[-1]["next"] == "DispatchFinish"
    assert rows[-1]["board"] == 12 and result["running"] == 5 and not result["new"]
    real = measure_last_scroll(recovered=True)
    assert not any(row["simulated_repeat"] for row in real["scans"])
    assert real["scans"][-2]["shift"] == [19, 19, 18, 19, 19]
    assert real["scans"][-2]["next"] == "DispatchDown" and not real["scans"][-2]["board"]
    assert real["scans"][-1]["next"] == "DispatchFinish" and real["scans"][-1]["board"] == 12
    assert real["running"] == 5 and not real["new"]


def test_title_to_work_visits_and_all_actual_submissions():
    from tools.measure.work_dispatch import EVIDENCE
    from tools.measure.work_visit import measure_visit, replay_frames

    root = EVIDENCE / "work-20261228"
    report = root / "22-title-to-work.json"
    audit = measure_visit(report)
    assert audit["visits"] == 1 and audit["claim"]
    assert [r["running"] for r in audit["rounds"]] == [2, 3, 4, 5]
    assert audit["formations"] == audit["new"] == audit["submitted"] == 3
    assert [(row["condition"], row["initial_chance"], row["final_chance"])
            for row in audit["rounds"][1:]] == [("wood", 56, 78), ("four", 56, 78), ("four", 44, 62)]
    nodes, frames = replay_frames(report)
    assert len(nodes) == 109 and len(frames) == 53 and nodes.count("DispatchLeaveTeam") == 7
    assert nodes.index("TapToStart") < nodes.index("WorkAutoClaim") < nodes.index("DispatchForm")
    assert not {"WorkAutoMatch", "WorkAutoConfirm"}.intersection(nodes)
    again = measure_visit(root / "24-no-vacancies.json")
    assert again["rounds"] == [{"rows": 9, "running": 5, "after": "WorkDispatch"}]
    assert again["formations"] == again["submitted"] == again["empty_views"] == 0

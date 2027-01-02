"""实拍列表跨屏去噪、计数、提交复查与拒绝分支。"""

from collections import Counter
from dataclasses import replace

import pytest

from tools.measure.work_pages import BOARD, STARTS, measure, read, scan_frames, vision
from work.dispatch import Dispatch, locate

pytestmark = pytest.mark.evidence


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


@pytest.mark.parametrize("attempt,tops,visible", [(35, [354, 518, 682, 847], True),
                                                    (37, [224, 388, 552, 716, 880], False)])
def test_partial_last_row_disambiguates_monthly_list_without_becoming_clickable(attempt, tops, visible):
    from tools.measure.work_pages import measure_tail

    report = measure_tail(attempt)
    assert report["rows"] == 12 and report["running"] == 0
    assert report["scans"][3]["tops"] == tops
    assert report["scans"][4]["amount_visible"] == visible
    assert report["scans"][4]["next_matches"] == [4]
    assert report["scans"][4]["next"] == "DispatchDown"
    assert report["scans"][5]["next"] == "DispatchOpenRow"


def test_three_identical_surveys_use_the_clipped_amount_before_previewing_rows_nine_and_ten():
    from tools.measure.work_pages import OVERLAP, REFERENCE, measure_leading
    from work.offers import Prize, Requirement, STICKER, TeamInfo

    report = measure_leading()
    assert report["edges"][:2] == (305, 329)
    assert [item["top"] for item in report["reference"] if item["match"]] == [555, 720]
    assert not any(item["match"] for item in report["last"])
    last = vision.read_rows(read(OVERLAP))
    assert len(last) == 5 and all(row.preceding_count is None for row in last[1:])
    # 导出只有末屏。用同机历史行补前五项，第五项保留完整的 750，第二屏末三项取自实拍。
    ref = vision.read_rows(read(REFERENCE))

    def window(rows):
        return tuple(replace(row, top=slot.top, click=slot.click, preceding_count=None)
                     for row, slot in zip(rows, ref, strict=True))

    first = window((ref[0], ref[1], ref[2], ref[4], ref[3]))
    middle = window((*first[-2:], *last[:3]))
    state = Dispatch(5, lambda _: None, shifts=True)
    changed = (replace(last[0], preceding_count=last[1].sample.count), *last[1:])
    assert not state.observe(changed, False)
    assert not state.observe(last, False)
    assert state.observe(last, False)
    assert state.scan(first) == "DispatchUp"
    for page, targets in ((first, range(5)), (middle, range(5, 8)), (last, range(8, 9))):
        state.trailing_partial = page is not last
        for index in targets:
            assert state.scan(page) == "DispatchOpenRow" and state.target == index
            row = state.row_for_click(page)
            assert row is page[index - len(state.prefix) + len(page)]
            prizes = (Prize(STICKER, "blue", None, 1500), Prize(row.reward, row.grade, None, None))
            assert state.review(TeamInfo(Requirement("four", 4), 0, None, None, 0, prizes)) == "DispatchLeaveTeam"
        assert state.scan(page) == "DispatchDown" and not state.board
    assert state.scan(last) == "DispatchOpenRow" and state.target == 9
    assert state.row_for_click(last) is last[-1]
    assert len(state.board) == 10 and state.board[5] == state.board[7] == state.board[9]
    assert state.sent == 0


def test_half_board_once_with_monthly_pass_and_six_local_receipts():
    from tools.measure.work_dispatch import EVIDENCE
    from tools.measure.work_visit import measure_visit, replay_frames

    report = EVIDENCE / "guild-20261229/38-work-half.json"
    summary = measure_visit(report, 6)
    assert summary["visits"] == 1 and summary["new"] == summary["submitted"] == 6
    checks = summary["rounds"]
    assert [r["running"] for r in checks] == list(range(7))
    assert [r["verified_row"] for r in checks[1:]] == [5, 4, 8, 11, 1, 12]
    assert [(r["base"], r["extra"]) for r in checks[1:]] == [(5, 5), (5, 0), (5, 2), (5, 1), (3, 0), (4, 0)]
    names, frames = replay_frames(report)
    assert len(names) == 132 and len(frames) == 65
    assert names.index("NavReturn") < names.index("WorkQuotaLevel") < names.index("WorkDispatch")
    assert names.count("DispatchLeaveTeam") == 12 and names.count("DispatchForm") == 6
    assert names.count("WorkAutoMatch") == names.count("WorkAutoConfirm") == 0


def test_manual_roster_and_readonly_cap_use_real_receipts_once():
    from tools.measure.work_dispatch import EVIDENCE
    from tools.measure.work_visit import measure_visit, replay_frames

    root = EVIDENCE / "work-picker-20261229"
    first = measure_visit(root / "76-work-half.json", 6)
    teams = first["rounds"][1:]
    assert first["visits"] == 1 and first["submitted"] == first["new"] == 6
    assert [r["running"] for r in teams] == [1, 2, 3, 4, 5, 6]
    assert all(r["green"] and r["mode"] == "picker" for r in teams)
    assert sum(r["paired"] for r in teams) == 7
    assert sum(r["base"] for r in teams) == 27
    assert sum(r["member_clicks"] for r in teams) == 29
    path = root / "81-readonly-six.json"
    followup = measure_visit(path, 6)
    assert followup["visits"] == 1 and followup["new"] == followup["submitted"] == 0
    assert followup["rounds"][0]["running"] == 6
    names, frames = replay_frames(path)
    assert not set(names).intersection({"DispatchOpenRow", "DispatchSubmit", "WorkAutoClaim"})
    assert len(names) == 29 and len(frames) == 13


def test_six_jobs_recomputed_from_the_pool_of_real_sightings():
    from tools.measure.work_allocation import measure

    result = measure()
    assert result["rarities"] == {"M": 15, "L": 12, "XL": 7, "XXL": 9}
    limited, full = result["only_indexed"], result["all_seen"]
    assert not limited["complete"]
    assert [(r["need"], r["missing"]) for r in limited["rows"] if r["missing"]] == [("healer", 1)]
    assert full["complete"] and full["used"] == 30
    assert len({uid for row in full["rows"] for uid in row["ids"]}) == 30
    # 园游会、试吃各有 5 位专属。两份问卷各只剩 1 个自由位，5 位专属中
    # 只有 2 位满足守护或火焰，所以本轮双箭头上界是 5 + 5 + 2 + 2。
    # 同样 14 个双箭头时，先让 T0 观光券获得 5 个双箭头，再比较普通黄箭头。
    assert full["rows"][0]["reward"] == "观光工坊入场券" and full["rows"][0]["paired"] == 5
    assert (full["paired"], full["yellow"]) == (14, 25)
    assert (full["workers"], full["fallback"]) == (25, 5)
    assert all(r["matched"] == r["minimum"] for r in full["rows"] if r["fallback"])
    assert sum(len(r["fallback"]) for r in full["rows"]) == 5
    assert all(row["matched"] >= row["minimum"] for row in full["rows"])
    assert sum(row["observed"] for row in full["rows"]) < full["used"]


def test_short_first_row_keeps_the_tasting_specialist_for_later():
    from tools.measure.work_orders import measure as compare_orders

    # 默认种子的第 36 组曾提前占用试吃辅助。
    result = compare_orders(36, seed=3072)
    assert result["jobs"] == 6 and result["people"] == 43
    assert result["outcomes"] == [
        {"paired": 14, "yellow": 25, "fallback": 5, "runs": 36, "first_zero_based": 0}]

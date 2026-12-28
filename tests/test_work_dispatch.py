"""打工整链回放使用内存截图控制器，绝不连接 ADB。"""

from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import sys

import jsonc
import pytest

ROOT = Path(__file__).resolve().parents[1]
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
FULL = replace(EMPTY, members=5, base=5, extra=2, matched=4, prizes=(FIXED, replace(MAIN, chance=78)))


def test_safe_defaults():
    task = next(t for t in PI["task"] if t["entry"] == "WorkAuto")
    assert not any(t["entry"] == "WorkDispatch" for t in PI["task"])
    assert task["default_check"] is False and task["option"] == ["派遣数量", "一键打工"]
    assert not any(t["entry"] == "WorkClaimRewards" for t in PI["task"])
    assert PI["option"]["派遣数量"]["default_case"] == CASES[-1]["name"] == "在岗 5 项"
    assert len(CASES) == 5
    assert CONFIG["WorkDispatch"]["attach"]["limit"] == 5
    assert CONFIG["DispatchSubmit"]["enabled"] is True
    for limit, case in enumerate(CASES, 1):
        assert case["pipeline_override"] == {"WorkDispatch": {"attach": {"limit": limit}}}
    for node in CONFIG.values():
        if "routes" in node.get("attach", {}):
            assert node["attach"]["routes"] == node["next"]


@pytest.mark.parametrize("bad", [True, 0, -1, 6, 0.1, "1", None])
def test_invalid_limit_rejected(bad):
    with pytest.raises(ValueError):
        Dispatch(bad, print)


def test_waits_on_board_footer_instead_of_animated_home_marker():
    for node in ("WorkDispatch", "DispatchOpenRow"):
        wait = CONFIG[node]["post_wait_freezes"]
        assert wait["target"] == [173, 1176, 371, 73]
        assert 0 < wait["time"] <= wait["timeout"] <= 2250


def prepare(limit=1):
    state = Dispatch(limit, print)
    assert state.scan(ROWS) == "DispatchUp"
    assert state.scan(ROWS) == "DispatchDown"
    assert state.scan(ROWS) == "DispatchOpenRow"
    assert state.row_for_click(ROWS) == ROWS[0]
    assert state.row_for_click((replace(ROWS[0], status="completed"),)) is None
    assert state.review(EMPTY) == "DispatchForm"
    return state


def test_insufficient_candidates_fails_instead_of_reporting_success():
    state = prepare(2)
    state.review(FULL)
    assert state.arm_receipt(FULL)
    running = (replace(ROWS[0], status="running"),)
    assert survey(state, running) == "DispatchShortfall"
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


def test_quick_respects_target_and_receipt():
    rows = board("running", "running", "available", "available", "available")
    for limit in range(1, 6):
        state = Dispatch(limit, print, quick=True)
        route = survey(state, rows)
        if limit <= 2:
            assert route == "DispatchFinish"
        elif limit < 5:
            assert route == "DispatchOpenRow" and state.target == 2 and not state.quick
        else:
            assert route == "WorkAutoMatch"
            assert survey(state, board(*["running"] * 5)) == "DispatchFinish"
            assert (state.sent, state.running) == (3, 5)
    state = Dispatch(5, print, quick=True)
    assert survey(state, rows) == "WorkAutoMatch"
    assert survey(state, board("running", "running", "available", "running", "available")) == "DispatchOpenRow"
    assert (state.sent, state.running) == (1, 3)
    assert not state.quick and not state.batching and not state.confirming


@pytest.mark.parametrize("change", ["unchanged", "missing", "replaced", "reset"])
def test_batch_rejects_ambiguous_receipt(change):
    before = page_items(board("running", "available", "available"))
    after = {"unchanged": before, "missing": before[:2], "replaced": (*before[:2], replace(before[2], key="x")),
             "reset": page_items(board("available", "running", "running"))}[change]
    with pytest.raises(ValueError):
        dispatch.batch_receipt(before, after, 2)


def test_nonpriority_or_lower_bonus_is_still_used_to_fill():
    for kind in ("four", "fighter", None):
        state = Dispatch(1, print)
        rows = (replace(ROWS[0], reward=None),)
        assert survey(state, rows) == "DispatchOpenRow"
        empty = replace(EMPTY, need=Requirement(kind, 4), prizes=(FIXED, Prize(None, "blue", 56, 400)))
        full = replace(empty, members=4, base=4, extra=0, matched=3)
        assert state.review(empty) == "DispatchForm"
        assert state.review(full) == "DispatchSubmit"
        assert not state.arm_receipt(replace(full, extra=None))
        assert state.arm_receipt(full)
        assert ("four" in state.scarce) == (kind == "four")


def test_empty_offers_only_until_all_seen_then_one_team_and_reuse_after_reorder():
    rows = board("available", "available", "available")
    state = Dispatch(2, print)
    hard = replace(EMPTY, need=Requirement("healer", 5))
    assert survey(state, rows) == "DispatchOpenRow"
    for i, sample in enumerate((EMPTY, hard, EMPTY)):
        assert state.target == i and state.review(sample) == "DispatchLeaveTeam"
        assert state.scan(rows) == "DispatchOpenRow"
    assert state.target == 1 and state.review(hard) == "DispatchForm"
    team = replace(FULL, need=hard.need)
    assert state.review(team) == "DispatchSubmit" and state.arm_receipt(team)
    after = (replace(rows[2], top=226), replace(rows[0], top=390), replace(rows[1], top=554, status="running"))
    assert survey(state, after) == "DispatchOpenRow"
    assert state.target == 0 and state.details == {0: EMPTY, 1: EMPTY} and state.selected is None
    assert state.review(EMPTY) == "DispatchForm"
    assert state.review(FULL) == "DispatchSubmit"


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
    partial = replace(FULL, members=1, matched=1, base=1, extra=0)
    assert not state.observe_formation(partial, 1)
    assert not state.observe_formation(FULL, 1.1)
    assert not state.observe_formation(partial, 1.2)
    assert state.observe_formation(partial, 1.5)
    assert state.review(partial) == "DispatchSubmit"
    assert not state.arm_receipt(FULL)
    assert state.arm_receipt(partial)


def test_assignment_failure_does_not_retry_same_team_or_report_success():
    state = prepare()
    assert not state.observe_formation(EMPTY, 0)
    assert not state.observe_formation(EMPTY, 4.99)
    assert state.observe_formation(EMPTY, 5)
    assert state.review(EMPTY) == "DispatchLeaveTeam"
    assert state.scan(ROWS) == "DispatchShortfall"
    assert state.sent == 0 and state.rejected == {0}


def test_second_review_before_submit_and_guard():
    state = prepare()
    assert state.review(FULL) == "DispatchSubmit"
    for key, value in (("extra", 3), ("base", 4), ("need", Requirement("wood", 4)),
                       ("prizes", (FIXED, replace(MAIN, name=None))), ("members", 0)):
        assert not state.arm_receipt(replace(FULL, **{key: value}))
    assert state.arm_receipt(FULL)
    assert not state.arm_receipt(FULL)
    running = (replace(ROWS[0], status="running"),)
    assert state.scan(running) == "DispatchUp"
    assert state.scan(running) == "DispatchDown"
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


def test_long_traversal_reuses_quotes_without_repeating_team_formation():
    from tools.simulate_work import exercise
    sample = exercise(13, 0, 5, quick=False, spread=True)
    assert sample["running"] == sample["new"] == 5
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


def test_unlisted_conditions_are_kept_by_position_through_exit(monkeypatch):
    from types import SimpleNamespace
    from custom.reco.dispatch import DispatchView
    from tools.measure.work_dispatch import DISPATCH, read
    from work import vision

    # 模拟还没有图标模板的两项。其余识别均使用实拍，两个任务的奖励完全相同。
    monkeypatch.setattr(vision, "condition_scores", lambda image: {})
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
    state = Dispatch(5, print, quick=True)
    assert not state.batch_allowed()
    assert survey(state, rows) == "WorkAutoMatch"
    assert state.batch_allowed() and state.batch_matches(rows)
    assert not state.batch_matches(rows[:-1])
    assert not state.batch_matches(board("running", "available", "available", "available", "available"))
    state.limit = 4
    assert not state.batch_allowed()
    state.limit = 5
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


def test_replay_with_framework():
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "tests.test_work_dispatch"],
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
            for key in CONFIG}
    for key in ("WorkAutoOpen", "WorkAutoInspect", "WorkAutoClaim", "WorkAutoAfterReceipt", "QuestCloseReward"):
        fast[key] = {"timeout": 1450, "rate_limit": 75, "post_wait_freezes": 0}
    # 主页与收尾都屏蔽旧昵称 ROI。必须只依赖主页拳头、饮料和打工定位针。
    frames[18][68:104, 118:263] = 0

    def run(limit, steps, success=True, *, quick=False):
        controller.inputs.clear()
        controller.frame = frames[18]
        controller.frames = iter(frames[num] for num in steps)
        opts = CASES[limit - 1]["pipeline_override"]
        switch = PI["option"]["一键打工"]
        parent, = (c for c in switch["cases"] if c["name"] == ("Yes" if quick else "No"))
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
        return Counter(names)

    # 三项同图票分别读到四星、木、四星。第五项贴纸胜出，只有此时才需要系统编队。
    survey = [1, 1, 1, 5, 1, 21, 1, 5, 1, 8, 1]
    frames[96] = read_frame(evidence.parent / "ci-pipelines-20261227/07b-empty-2.png")
    for limit in (1, 5):
        finished = run(limit, [96, 18])
        assert finished["WorkBoardCleared"] == finished["DispatchFinish"] == 1
        assert not any(finished[k] for k in ("DispatchScan", "DispatchForm", "DispatchSubmit", "WorkAutoClaim"))
        assert len(controller.inputs) == 2
    # 截图串联。一键前确认为五项，完成态沿用实拍倒计时区域，原始标题和奖励不改变。
    frames[15] = read_frame(evidence.parent / "refresh-20261227/15-work-in-game.png")
    frames[97] = frames[1].copy()
    for y in (226, 391, 555, 720, 884):
        frames[97][y+49:y+127, 240:612] = frames[25][933:1011, 240:612]
    names = run(5, [1, 1, 1, 15, 97, 97, 97, 18], quick=True)
    assert names["WorkAutoMatch"] == names["WorkAutoConfirm"] == names["WorkAutoSent"] == 1
    assert names["DispatchFinish"] == 1 and not names["DispatchSubmit"]
    names = run(1, [*survey, 2, 3, 24, 25, 25, 18], quick=True)
    assert names["DispatchSubmit"] == 1 and not names["WorkAutoMatch"]
    # 左上角昵称不可见也能同页领取、核对完整列表和收尾，已在岗的任务不重复派遣。
    fresh = evidence.parent / "refresh-20261227/34-work-search-frames"
    observed = (4, 5, 6, 15, 17, 19, 21, 23, 27)
    for i in observed:
        frames[100 + i] = read_frame(next(fresh.glob(f"{i:03}-*.png")))
    frames[127][68:104, 118:263] = 0
    names = run(5, [100 + i for i in observed])
    assert names["WorkAutoClaim"] == names["WorkDispatch"] == names["DispatchFinish"] == 1
    assert not names["WorkAutoMatch"] and not names["WorkAutoConfirm"] and not names["DispatchSubmit"]
    names = run(1, [*survey, 2, 3, 24, 25, 25, 18])
    assert names["DispatchSubmit"] == 1 and names["DispatchScan"] == 10 and names["DispatchForm"] == 1
    assert ["click", 452, 1211] in controller.inputs
    # 实拍空槽覆盖成队图的后四栏，保留亮起的橙色提交键，模拟系统只配出一人。
    from tests.test_work_rewards import synthetic_team
    frames[99] = synthetic_team(1)
    names = run(1, [*survey, 2, 99, 24, 25, 25, 18])
    assert names["DispatchForm"] == names["DispatchSubmit"] == 1
    # 第 45 组的最后五行再次上移 21～22 像素。用相同画面补一次稳定检查后才能回家。
    short = evidence.parent / "routines-20261228/45-extended-after-work-frames/07-WorkAuto"
    for index in (8, 10, 12, 14, 16):
        frames[200 + index] = read_frame(short / f"{index:03d}-DispatchScan.png")
    names = run(5, [208, 210, 212, 214, 216, 216, 18])
    assert names["DispatchScan"] == 6 and names["DispatchDown"] == 4 and names["DispatchFinish"] == 1
    assert not names["WorkAutoClaim"] and not names["DispatchSubmit"] and not names["WorkAutoMatch"]
    assert [op[0] for op in controller.inputs] == ["click", *(["swipe"] * 5), "click"]
    # 合成回执只把第二次胜出的食物行换为已派状态。三个同名异条件项须重新核对空队。
    frames[98] = frames[25].copy()
    frames[98][769:847, 240:612] = frames[30][769:847, 240:612]
    second = [5, 25, 21, 25, 5, 25, 8, 9, 98, 98, 98, 18]
    names = run(2, [*survey, 2, 3, 24, 25, 25, *second])
    assert names["DispatchSubmit"] == names["DispatchForm"] == 2
    names = run(1, [86, 86, 86], success=False)
    assert names["WorkAutoClaim"] == 1 and not names["WorkDispatch"]
    assert not names["DispatchOpenRow"] and not names["DispatchSubmit"]
    names = run(1, [*survey, 2, 3, 1, 1, 1], success=False)
    assert names["DispatchSubmit"] == 1
    names = run(1, [*survey, 5], success=False)
    assert names["DispatchSubmit"] == 0


if __name__ == "__main__":
    replay()

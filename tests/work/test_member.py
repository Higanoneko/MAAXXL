"""选人决策与实际点击之间的回弹。原生回放只连接内存控制器。"""

from dataclasses import replace
import json
import subprocess
import sys

import numpy as np
import pytest

from tests import ROOT
from tools.measure.work_picker import MEMBER, MEMBER_CASES, frame, measure_member, read, shifted_cards
from work import picker as flow
from work.offers import Requirement
from work.picker import ADD, CANCEL, CONFIRM, READ, STALE, TOP, Picker
from work.picker_vision import Card, available, picker_slots
from work.roster import Candidate

LIVE = MEMBER / "mumu8/default/frames"


@pytest.fixture
def planned(monkeypatch):
    """给无私有截图的 CI 一张已规划卡。保留真实的头像比对、稳定判据和分支状态。"""
    image = np.full((1280, 720, 3), 105, np.uint8)
    face = np.random.default_rng(1).integers(1, 255, (134, 86, 3), np.uint8)
    card = Card(37, 796, Candidate("guard", "water", "L", True, False), face)
    state = {"card": card, "slots": (), "page": True}
    monkeypatch.setattr(flow, "picker_page", lambda _: state["page"])
    monkeypatch.setattr(flow, "picker_slots", lambda _: state["slots"])
    monkeypatch.setattr(flow, "seated", lambda _, cards: state["slots"] == tuple(range(len(cards))))
    monkeypatch.setattr(flow, "agrees", lambda *a, **kw: True)
    monkeypatch.setattr(flow, "available", lambda _: (card,))

    def column(_, x):
        assert x == 37
        return state["card"]

    monkeypatch.setattr(flow, "read_card", column)
    picker = Picker(Requirement("water", 4), (), lambda _: None, moves=1,
                    whole_shift=True, pending=(card,))
    assert not picker.check(READ, image, 0)
    assert picker.check(READ, image, .1) and picker.route == ADD
    return picker, image, card, state


def test_wait_for_same_card_after_motion_glare_or_incomplete_page(planned):
    picker, image, card, state = planned
    for y in (790, 786, 782):
        state["card"] = replace(card, y=y)
        assert not picker.check(ADD, image, .2)
    state["page"] = False
    assert not picker.check(ADD, image, .3)
    state["page"] = True
    assert not picker.check(ADD, image, .4)
    for other in (None, replace(card, portrait=255 - card.portrait),
                  replace(card, member=replace(card.member, special=True))):
        state["card"] = other
        assert not picker.check(ADD, image, .5) and not picker.check(ADD, image, .6)
        state["card"] = replace(card, y=782)
        assert not picker.check(ADD, image, .7)
    state["card"] = replace(card, y=783)
    assert picker.check(ADD, image, .8) == state["card"].click
    assert picker.focus == state["card"] and picker.clicked_at == .8
    for name in (ADD, STALE, CANCEL, CONFIRM):
        assert not picker.check(name, image, .9)


@pytest.mark.parametrize("conflict", ["title", "seat", "page"])
def test_stale_cancel_cannot_reclaim_a_changed_window(planned, conflict):
    picker, image, card, state = planned
    assert not picker.check(STALE, image, .1)
    state["card"] = None
    assert not picker.check(ADD, image, .2)
    assert picker.check(STALE, image, 8) and picker.route == CANCEL
    changed = image.copy()
    if conflict == "title":
        changed[144:194, 129:591] = 0
    elif conflict == "seat":
        state["slots"] = (0,)
    else:
        state["page"] = False
    assert not picker.check(CANCEL, changed, 8.1)
    state.update(page=True, slots=(), card=card)
    assert picker.lost_window and not picker.check(CANCEL, image, 8.2)
    assert not picker.check(ADD, image, 8.3) and not picker.confirmed


@pytest.mark.parametrize("conflict", ["fixed", "retry", "clicked", "selected", "slots", "survey"])
def test_stale_only_allows_an_untouched_shift(planned, conflict):
    picker, image, card, state = planned
    state["card"] = None
    assert not picker.check(ADD, image, .2)
    if conflict == "fixed":
        picker.whole_shift = False
    elif conflict == "retry":
        picker.retries = 1
    elif conflict == "clicked":
        picker.clicked_at = 1
    elif conflict == "selected":
        picker.selected = (card,)
    elif conflict == "slots":
        state["slots"] = None
    else:
        picker.survey = True
    assert not picker.check(STALE, image, 8)
    assert not picker.check(CANCEL, image, 9)
    assert not picker.check(CONFIRM, image, 9)


@pytest.mark.evidence
def test_all_visible_workers_use_the_current_coordinates_once():
    reports = measure_member()
    assert [result["workers"] for result in reports] == [6, 2]
    for result in reports:
        cases = result["synthetic_previous_positions"]
        assert len(cases) == result["workers"] * 5
        for row in cases:
            click = row["target"]
            assert row["clicks"] == ([click, None, None] if row["dy"] <= 2 else [None, click, None])


@pytest.mark.evidence
def test_eighth_instance_rebound_through_five_seats_and_green_detail():
    from work.vision import read_team

    def shot(index):
        path, = LIVE.glob(f"{index:03}-*.png")
        return read(path)

    # 取现场已规划的五张卡，从第二排选择两人，再回顶选三人。重复提供同帧模拟稳定采样。
    first, second, moved = (available(shot(i)) for i in (162, 164, 165))
    timeout = available(read(MEMBER / MEMBER_CASES[1][0]))
    assert len(second) == len(moved) == len(timeout) == 6
    assert all(a.same(b) and b.same(c) for a, b, c in zip(second, moved, timeout, strict=True))
    assert (second[0].y, moved[0].y) == (796, 793)
    picks = (*second[:2], first[1], first[2], first[4])
    picker = Picker(Requirement("four", 4), (), print, moves=1, whole_shift=True,
                    rows=[first, second], pending=picks)
    seats = 0
    for index, action in enumerate((ADD, ADD, TOP, ADD, ADD, ADD, CONFIRM)):
        before, current = shot(164 + index*2), shot(165 + index*2)
        assert picker_slots(before) == tuple(range(seats))
        if picker.settling:
            assert not picker.check(READ, before, index)
        assert picker.check(READ, before, index + .1) and picker.route == action
        if index == 0:
            assert not picker.check(ADD, current, .2)
        click = picker.check(action, current, index + .3)
        assert click
        if action == ADD:
            target, = (c for c in available(current) if c.same(picks[seats]))
            assert click == target.click and not picker.check(ADD, current, index + .4)
            seats += 1
    detail = shot(178)
    team = read_team(detail, preview=False)
    assert picker.matches_detail(detail) and team.eligible and team.green and team.matched == 5


@pytest.mark.evidence
def test_native_member_timeout_and_rebound():
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", __name__],
                            cwd=ROOT, capture_output=True, encoding="utf8", errors="replace", timeout=60)
    assert result.returncode == 0, (result.stdout + result.stderr)[-2600:]


def replay():
    from maa.context import ContextEventSink
    from maa.event_sink import NotificationType
    from maa.tasker import TaskerEventSink
    from tools.device import DEFAULT_RESOURCE, load_bundle, register_agent_customs
    from tools.measure.startup import bind
    from utils.session import session_of
    from work.dispatch import Dispatch
    from work.vision import crop_reward, read_rows, read_team

    resource = load_bundle(DEFAULT_RESOURCE)
    register_agent_customs(resource)
    frames = [read(MEMBER / name) for name, _ in MEMBER_CASES]
    controller, tasker = bind(resource, frames)
    assert tasker.controller.uuid == "maaxxl-offline"

    class SetUp(TaskerEventSink):
        def on_tasker_task(self, tasker, event, detail):
            if event == NotificationType.Starting:
                session_of(detail.task_id).dispatch = dispatch

    class Rebound(ContextEventSink):
        def on_node_action(self, context, event, detail):
            if event == NotificationType.Succeeded and detail.name == READ:
                controller.frame = final

    tasker.add_sink(SetUp())
    tasker.add_context_sink(Rebound())
    # 截止于一次点击，保留实际 READ 路由、超时、on_error 顺序和所有点击判据。
    patch = {ADD: {"next": []}, CANCEL: {"next": []}}
    for index, (_, kind) in enumerate(MEMBER_CASES):
        image = frames[index]
        initial = shifted_cards(image, 13)
        before, after = available(initial)[0], available(image)[0]
        for missing in (False, True):
            final = image.copy()
            if missing:
                final[758:1163] = frames[1-index][758:1163]
                assert not available(final)[0].same(before)
            controller.frame, controller.frames, controller.inputs = initial, iter(()), []
            messages = []
            picker = Picker(Requirement(kind, 4), (), messages.append, moves=1,
                            whole_shift=True, pending=(before,))
            dispatch = Dispatch(5, messages.append, shifts=True, phase="forming", picker=picker)
            job = tasker.post_task(READ, patch).wait()
            names = [step.name for step in job.get().nodes if step.name]
            print(json.dumps(dict(need=kind, missing=missing, succeeded=job.succeeded, nodes=names,
                                  inputs=controller.inputs, messages=messages), ensure_ascii=False), flush=True)
            assert job.succeeded and names == ([READ, STALE, CANCEL] if missing else [READ, ADD])
            assert controller.inputs == [["click", 267, 1211] if missing else
                                         ["click", after.click[0]+3, after.click[1]+3]]
            assert not picker.selected and not dispatch.sent

    # 复用原始观光券空队和对应列表行，走完取消后的真实分支。五项中排除一项，
    # 剩余四项不能凑足一班，必须在列表上明确报告缺额。
    board = read(next((MEMBER.parent / "dispatch-20261226").glob("01-*.png")))
    board[226:367] = frame(27)[493:634]
    detail = read(MEMBER.parent / "guild-20261229/51-tour-empty.png")
    team = read_team(detail, preview=False)
    initial = frame(1)
    final = initial.copy()
    final[758:1163] = frames[0][758:1163]
    controller.frame, controller.frames, controller.inputs = initial, iter((detail, board)), []
    messages = []
    picker = Picker(team.need, (), messages.append, whole_shift=True, pending=(available(initial)[0],))
    dispatch = Dispatch(5, messages.append, shifts=True, picker=picker, target=0, planned=0,
                        team=team, crop=crop_reward(board, 226))
    dispatch.board = dispatch._page(read_rows(board))
    dispatch.details = dict.fromkeys(range(5), team)
    dispatch.phase = "forming"
    dispatch.pool.scouted = True
    job = tasker.post_task(READ).wait()
    names = [step.name for step in job.get().nodes if step.name]
    print(json.dumps(dict(case="cancel-to-list", succeeded=job.succeeded, nodes=names,
                          inputs=controller.inputs, messages=messages), ensure_ascii=False), flush=True)
    assert not job.succeeded and names == [READ, STALE, CANCEL, "DispatchLeaveTeam",
                                            "DispatchScan", "DispatchShortfall"]
    assert dispatch.rejected == {0} and dispatch.picker is None and not dispatch.sent
    cancel, back = controller.inputs
    assert cancel == ["click", 267, 1211] and back[0] == "click"
    assert abs(back[1]-33) <= 3 and abs(back[2]-1212) <= 3


if __name__ == "__main__":
    replay()

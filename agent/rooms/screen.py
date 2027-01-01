"""将 Pipeline 的单帧识别和契合度条、卡片组合成选舱信息。"""

from __future__ import annotations

import re

from rooms.plan import Plan, Room, same_card
from rooms.vision import PITCH, Card, RosterKey, bar_state, cards, roster_key, selection
from utils.recognition import local_ocr, single_text

PickerView = tuple[str, tuple[Card, ...], RosterKey]
RosterView = tuple[RosterKey, RosterKey]
RoomView = tuple[Room, ...] | PickerView | RosterView

NAMES = ("First", "Second", "Third")


def detected(context, image, node):
    result = context.run_recognition(node, image)
    return list(result.box) if result and result.hit else None


def read_bond(context, image, number):
    # 同时保留五语前缀和数值。MAX 在解除前再次读取，等级只在比较时读取。
    for suffix in ("Base", "Korean"):
        key = "SessionBondLevel" + suffix
        params = dict(context.get_node_data(key)["recognition"]["param"])
        x, y, w, h = params.pop("roi")
        result = local_ocr(context, image, (x, y + PITCH*(number-1), w, h), **params)
        match = re.search(r"(MAX|[0-9]{1,2})\s*$", single_text(result).upper())
        if match:
            return match.group(1)
    return None


def room_status(context, image, number):
    key = "Session" + NAMES[number-1]
    if detected(context, image, key+"Entry"):
        return bar_state(image, number)
    if detected(context, image, key+"Vacant"):
        return "empty"
    if number != 1 and detected(context, image, key+"Locked"):
        return "locked"
    return None


def read_rooms(context, image, plan: Plan) -> tuple[Room, ...] | None:
    if not detected(context, image, "SessionFinalBoard"):
        return None
    states = tuple(room_status(context, image, i) for i in (1, 2, 3))
    if None in states:
        return None
    # 仅剩一间未探查时，如果它也是全加速时的首选，则不必退出再进一次。
    active = {i for i, status in enumerate(states, 1) if status == "active"}
    compare = (plan.manage and not plan.fixed and not plan.submitted and len(active) > 1
               and len(active - plan.accelerated) <= 1)
    levels = {i: read_bond(context, image, i) for i in active} if compare else {}
    return tuple(Room(i, status, int(levels[i]) if (levels.get(i) or "").isdigit() else None)
                 for i, status in enumerate(states, 1))


def read_roster(context, image) -> RosterView | None:
    if not detected(context, image, "SessionRosterPage"):
        return None
    visible = cards(image, roster=True)
    if not visible:
        return None
    return roster_key(image, (c for c in visible if c.eligible)), roster_key(image, visible)


def ready_after_release(context, image, plan):
    if not plan.after_release or not plan.target or not plan.spare:
        return None
    rooms = read_rooms(context, image, plan)
    if not rooms:
        return None
    expected = tuple("empty" if r.number == plan.target else r.status for r in plan.rooms)
    if tuple(r.status for r in rooms) == expected:
        return detected(context, image, "SessionSetupOrange")
    return None


def picker_status(context, image):
    if not detected(context, image, "SessionPickerPage"):
        return None
    return room_status(context, image, 1)


def read_picker(context, image, plan: Plan) -> PickerView | None:
    status = picker_status(context, image)
    if not status or plan.after_release and status != "empty":
        return None
    visible = cards(image, full=False)
    if not visible:
        return None
    full = tuple(c for c in visible if 585 <= c.y <= 945)
    if any(selection(image, c) for c in full):
        return None
    return status, full, roster_key(image, visible)


def guarded_click(context, image, plan, node):
    """每个带输入节点都重新读取当前图。业务分支本身不能直接发出输入。"""
    if node in {"SessionPlanProbe", "SessionPlanUse"}:
        if not plan.target or not detected(context, image, "SessionFinalBoard"):
            return None
        if plan.fixed and plan.target != plan.fixed:
            return None
        entry = detected(context, image, "Session"+NAMES[plan.target-1]+"Entry")
        return entry if entry and bar_state(image, plan.target) == "active" else None
    if not plan.manage or plan.submitted or not plan.configuring:
        return None
    if node == "SessionPlanRelease":
        if (not plan.spare or plan.release_requested or plan.after_release or not plan.target
                or not detected(context, image, "SessionDone") or read_rooms(context, image, plan) != plan.rooms
                or plan.rooms[plan.target-1].status != "max" or read_bond(context, image, plan.target) != "MAX"):
            return None
        return detected(context, image, "Session" + NAMES[plan.target-1] + "Remove")
    if node == "SessionPlanConfirmRelease":
        if not plan.release_requested or not plan.spare or plan.after_release:
            return None
        return detected(context, image, "SessionReleaseSafe")
    if node == "SessionPlanReopen":
        return ready_after_release(context, image, plan)
    status = picker_status(context, image)
    if status != "empty":
        return None
    visible = cards(image)
    if node == "SessionPlanSubmit":
        chosen = [c for c in visible if selection(image, c)]
        if (len(chosen) == 1 and same_card(plan.pick, chosen[0])
                and chosen[0].score >= .95 and chosen[0].margin >= .009):
            return detected(context, image, "SessionPickerAccept")
        return None
    if any(selection(image, c) for c in visible):
        return None
    for card in visible:
        if not (card.eligible and same_card(plan.pick, card)):
            continue
        if node == "SessionPlanPick":
            return card.box
    return None

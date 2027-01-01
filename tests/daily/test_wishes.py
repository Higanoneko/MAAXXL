"""限时礼包授权和会员许愿单的离线边界。跨页与配额用例不需要账号截图。"""

from dataclasses import replace
from itertools import product
import subprocess
import sys

import numpy as np
import pytest

from tests import ROOT
from tools.pipeline_nodes import load_pipeline, read_json

sys.path.insert(0, str(ROOT / "agent"))

from guild.wishes import (
    HIT, ZERO, Member, Preview, Wishes, list_end_visible, parse_row, progress_row, quantities, stock_counts,
)
from utils.session import finish_session, session_of
from utils.transition import REENTER

PI = read_json(ROOT / "assets/interface.json")
TASKS = {task["entry"]: task for task in PI["task"]}
NODES = load_pipeline(ROOT / "assets/resource/base/pipeline")
PRICES = ("0", "300", "400")
PACKS = PI["option"]["限时金酒铃礼包"]
SAMPLES = ROOT / "DevDocs/evidence/wishes-20270101"


def test_optional_tasks_are_isolated_from_both_daily_profiles():
    from tools.replay.policy import BLOCKED_NODES

    assert {"BellPay0", "BellPay300", "BellPay400", "GuildGiftSubmit"} <= BLOCKED_NODES
    assert TASKS["GuildGiveWishes"]["group"] == ["special_features"]
    assert TASKS["BellShop"]["option"] == ["限时金酒铃礼包"]
    for entry in ("BellShop", "GuildGiveWishes"):
        task = TASKS[entry]
        assert not task["default_check"] and not task.get("pipeline_override")
        selected = [(preset["name"], step) for preset in PI["preset"] for step in preset["task"]
                    if step["name"] == task["name"]]
        assert selected == [("特殊功能", {"name": task["name"], "enabled": False})]
    assert PACKS["type"] == "checkbox" and PACKS["default_case"] == ["0"]
    assert [c["name"] for c in PACKS["cases"]] == list(PRICES)


@pytest.mark.parametrize("choices", list(product((False, True), repeat=3)))
def test_only_the_selected_prices_can_open_and_confirm(choices):
    enabled = {p for p, include in zip(PRICES, choices) if include}
    patches = {name: fields for c in PACKS["cases"] if c["name"] in enabled
               for name, fields in c["pipeline_override"].items()}
    assert patches == {k + p: {"enabled": True} for k in ("BellCheck", "BellPay") for p in enabled}
    for p in PRICES:
        for name in ("BellCheck" + p, "BellPay" + p):
            assert NODES[name]["enabled"] is False and NODES[name]["max_hit"] == 1
        opened, pay = NODES["BellOpen" + p], NODES["BellPay" + p]
        assert opened["anchor"] == {"BellAuthorize": "BellPay" + p, "BellVerifySold": "BellSold" + p}
        assert opened["next"] == ["BellPanelLoaded"] and opened["max_hit"] == 1
        wallet = [] if p == "0" else ["BellEnough" + p]
        assert opened["recognition"]["param"]["all_of"] == [
            "BellShelf", "BellStock" + p, "BellGem" + p, "BellQuote" + p, "BellArt" + p, *wallet]
        assert pay["recognition"]["param"]["all_of"] == [
            "BellPanel", "BellPack" + p, "BellUnits" + p, "BellTotal" + p, "BellBuyFill", *wallet]
        assert pay["next"] == ["BellReceipt"]
        assert NODES["BellSold" + p]["recognition"]["param"]["all_of"] == [
            "BellShelf", "BellEmpty" + p, "BellGone" + p]
    assert NODES["BellReceipt"]["next"] == ["[Anchor]BellVerifySold"]
    assert NODES["BellPanelLoaded"]["next"] == ["[Anchor]BellAuthorize", "BellCancel"]
    assert NODES["BellRejected"]["next"] == ["FlowTransitionFailed"]


def test_no_resubmission_or_daily_donation_from_member_flow():
    assert not any(n.startswith(("Bell", "GuildGift", "QuestEventSecond")) for n in REENTER)
    for name, node in NODES.items():
        if name.startswith(("GuildGift", "GuildGive")):
            assert not set(node.get("next", ())).intersection(
                {"GuildPoolSubmit", "GuildEscapeSubmit", "GuildOpenPool", "GuildWishReceive", "GuildOpenEscape"})
            if node.get("action", {}).get("type") in ("Click", "Swipe"):
                assert node["recognition"]["type"] == "And" and node["max_hit"] > 0
    submit = NODES["GuildGiftSubmit"]
    assert submit["recognition"]["param"]["all_of"] == ["GuildDonationPanel", "GuildPanelConfirm", "GuildGiftReady"]
    assert submit["next"] == ["GuildGiftReward", "GuildGiftAfterSubmit"]
    assert NODES["GuildGiftReward"]["next"] == ["GuildGiftAfterSubmit"]
    assert NODES["GuildGiftAfterSubmit"]["recognition"]["param"]["all_of"] == ["GuildPoolCard", "GuildGiftReceived"]


def test_fill_each_wish_without_exceeding_stock_demand_or_daily_cap():
    assert quantities((17, 8, 20), (14, 14, 1), 6) == (5, 0, 1)
    assert quantities((17, 8, 20), (0, 8, 0), 6) == (0, 6, 0)
    for stock, gaps, limit in product(product((0, 1, 5, 20), repeat=3), product((0, 1, 4, 20), repeat=3), range(7)):
        request = quantities(stock, gaps, limit)
        available = [min(a, b) for a, b in zip(stock, gaps)]
        assert sum(request) == min(sum(available), limit)
        assert all(0 <= n <= cap for n, cap in zip(request, available))


@pytest.mark.parametrize("value", ["", "12", "2/0", "2+1/2", "9/8", "0+6/6/6", "-1/4", "1+2/3a"])
def test_ambiguous_progress_is_never_submitted(value):
    assert parse_row(value) is None
    assert parse_row("12 ＋ 6 ／ 20") == (12, 6, 20)


@pytest.mark.parametrize("readings, expected", [
    (("8/20", "8/20"), (8, 0, 20)),
    (("8/20", "", "8/20"), (8, 0, 20)),
    (("", "9+6/20", "9 ＋ 6 ／ 20"), (9, 6, 20)),
    (("8/20", "", ""), None),
    (("", "", "8/20"), None),
    (("8/20", "9/20", "8/20"), None),
    (("8/20", "8/0", "8/20"), None),
    (("8/20", "", "8/21"), None),
    (("9+6/20", "9/20", "9+6/20"), None),
])
def test_progress_requires_two_matching_valid_reads(readings, expected):
    boxes = []
    def read(box):
        boxes.append(box)
        return readings[len(boxes)-1]

    assert progress_row(read, 719) == expected
    assert len(set(boxes)) == len(boxes)
    assert all(x+w == 298 and y+h//2 == 719 for x, y, w, h in boxes)


def test_empty_and_ambiguous_inventory_are_distinct():
    image = np.zeros((1280, 720, 3), np.uint8)
    assert stock_counts(image, lambda _: "0") is None
    for x in (210, 377, 544):
        image[208:221, x-5:x+5] = 245
    assert stock_counts(image, lambda _: "0") == ZERO
    assert stock_counts(image, lambda _: "o") is None
    values = iter(("0", "1"))
    assert stock_counts(image, lambda _: next(values)) is None
    image[208:221, 226:230] = 245
    assert stock_counts(image, lambda _: "0") is None


def card(index, y=468, active=False):
    rng = np.random.default_rng(index)
    label = rng.integers(0, 255, (29, 249), dtype=np.uint8)
    shard = rng.integers(0, 255, (58, 58, 3), dtype=np.uint8)
    return Member(367, y, label, shard, active)


def test_scroll_must_overlap_and_end_on_a_complete_row_twice():
    state = Wishes()
    stock = (5, 0, 4)
    first, edge = card(1), card(2, 1054)
    assert state.list_step("Done", None, (first,)) is None
    assert state.list_step("Done", stock, ()) is None
    assert state.list_step("Done", stock, (), end_visible=True) == HIT
    assert state.list_step("Done", ZERO, (first,)) == HIT
    for _ in range(3):
        assert state.list_step("Done", stock, (first, edge)) is None
        assert state.list_step("Scroll", stock, (first, edge)) == HIT
    for step in ("Pick", "Scroll", "Done"):
        assert state.list_step(step, stock, (card(9, active=True),)) is None
    full = replace(edge, y=627, available=True)
    assert state.list_step("Pick", stock, (full,)) == full.button
    assert state.list_step("Pick", stock, (full,)) is None
    assert state.returned(stock, False) == HIT
    for _ in range(2):
        assert state.list_step("Pick", stock, (full,)) is None
        assert state.list_step("Done", stock, (full,)) is None
        assert state.list_step("Scroll", stock, (full,)) == HIT
    assert state.list_step("Done", stock, (full,)) is None
    assert state.list_step("Done", stock, (full,), end_visible=True) == HIT


def test_blank_roster_and_unreadable_partial_rows_do_not_look_alike():
    frame = np.zeros((1280, 720, 3), np.uint8)
    assert not list_end_visible(frame, ())
    assert list_end_visible(frame, (), own=True)
    assert list_end_visible(frame, (card(1, 932),))
    assert not list_end_visible(frame, (card(1, 1054),))
    frame[1132:1142, 91:350] = (208, 223, 24)
    assert not list_end_visible(frame, (), own=True)
    assert not list_end_visible(frame, (card(1, 860),))


def test_only_exact_debit_releases_pending_member_and_state_does_not_leak():
    task_id, other = -50121, -50122
    try:
        state = Wishes()
        session_of(task_id).wishes = state
        assert session_of(other).wishes is None
        member = card(4, active=True)
        assert state.list_step("Pick", (17, 8, 20), (member,)) == member.button
        assert not state.returned((17, 8, 20), True)
        view = Preview(0, 6, ((6, 20), (6, 20), (19, 20)), (0, 0, 1))
        state.expected = view
        assert not state.returned((17, 8, 19), True)
        assert not state.returned((17, 8, 20), False)
        state.expected = replace(view, pending=(5, 0, 1))
        for invalid in (None, ZERO, (17, 8, 20), (17, 3, 19), (12, 8, 20)):
            assert not state.returned(invalid, True)
            assert state.list_step("Pick", (17, 8, 20), (member,)) is None
        assert state.returned((12, 8, 19), True) == HIT
        assert not state.returned((12, 8, 19), True)
        assert state.list_step("Pick", (12, 8, 19), (member,)) is None
        finish_session(task_id)
        assert session_of(task_id).wishes is None
    finally:
        finish_session(task_id)
        finish_session(other)


@pytest.mark.evidence
def test_native_replay():
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", "tools.measure.wishes_replay", "both"],
                            cwd=ROOT, capture_output=True, encoding="utf8", errors="replace", timeout=350)
    assert result.returncode == 0, (result.stdout + result.stderr)[-4000:]

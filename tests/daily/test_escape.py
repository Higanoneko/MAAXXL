"""密室独立入口、消费条件和提交后的只读复核。实机样本仅用于末尾的离线测试。"""
from dataclasses import replace
from itertools import product
import subprocess
import sys

import numpy as np
import pytest

from guild.escape import Explore, HIT, Step, Sweep, select
from guild.escape_map import Board, ENERGY, board, energy, enemy_row, forward_button, picked_up, transition
from tests import ROOT
from tools.pi_input import input_patch
from tools.pipeline_nodes import load_pipeline, read_json
from tools.replay.policy import BLOCKED_NODES
from utils.images import read_image
from utils.paths import IMAGE_DIR
from utils.session import finish_session, session_of
from utils.transition import REENTER

PI = read_json(ROOT / "assets/interface.json")
NODES = load_pipeline(ROOT / "assets/resource/base/pipeline")
ROOM = (333, 947)
MOB = (590, 818)
BAG = (590, 559)
MAP = Board(50, frozenset({"bottom", "left"}), (ROOM,), (MOB,), ())
LIMIT = PI["option"]["密室逃脱能量上限"]


def test_standalone_off_by_default_with_an_integer_per_run_limit():
    task, = [task for task in PI["task"] if task["entry"] == "GuildExplore"]
    assert task["group"] == ["special_features"] and task["default_check"] is False
    assert task["option"] == ["密室逃脱能量上限"] and not task.get("pipeline_override")
    enabled = [(preset["name"], item) for preset in PI["preset"] for item in preset["task"]
               if item["name"] == task["name"]]
    assert enabled == [("特殊功能", {"name": task["name"], "enabled": False})]
    assert input_patch(LIMIT) == {"GuildExplore": {"attach": {"energy_limit": 50}}}
    assert NODES["GuildExplore"]["attach"] == {"energy_limit": 50}
    for limit in range(151):
        assert input_patch(LIMIT, {"energy": str(limit)}) == {"GuildExplore": {"attach": {"energy_limit": limit}}}
    for invalid in ("", "-1", "150.1", "151", "00", "４０", 40, None):
        with pytest.raises(ValueError):
            input_patch(LIMIT, {"energy": invalid})
    for invalid in (None, -1, 151, 5.0, True, "10"):
        with pytest.raises(ValueError):
            Explore(invalid)


def test_only_whitelisted_guild_transitions_and_no_resubmissions():
    assert {"EscapeNextFloor", "EscapeBag", "EscapeOpen", "EscapePreview", "EscapeFight"} <= BLOCKED_NODES
    assert NODES["EscapeNextFloor"]["next"] == ["EscapeArrived"]
    assert NODES["EscapeArrived"]["next"] == ["EscapeScan"]
    for wait in ("EscapeMapLoaded", "EscapeNextFloor"):
        assert NODES[wait]["post_wait_freezes"]["target"] == [220, 598, 222, 120]
    assert not any(n.startswith("Escape") for n in REENTER)
    assert "EscapeMap" in NODES["NavHasHome"]["recognition"]["param"]["any_of"]
    for name, node in NODES.items():
        if not (name.startswith("Escape") or name == "GuildExplore"):
            continue
        assert all(k.startswith("Escape") or k == "[JumpBack]NavGuildSignClose" for k in node.get("next", []))
        if "action" in node:
            assert node["action"]["type"] in ("Click", "Swipe") and node["max_hit"] > 0
            checks = node["recognition"]["param"]["all_of"]
            if name in ("EscapeNextFloor", "EscapeBag", "EscapeRoom", "EscapeMob",
                        "EscapeLeft", "EscapeRight", "EscapeUp", "EscapeDown"):
                assert checks == ["EscapeMap", name.replace("Escape", "EscapeCheck")]
    for name, checks, target in (
        ("Open", ["EscapePrompt", "EscapeQuote", "EscapePrice"], "EscapeReward"),
        ("Preview", ["EscapeSkull", "EscapeFee"], "EscapeFight"),
        ("Fight", ["EscapeTeamFee", "EscapeTeam"], "EscapeVictory"),
    ):
        node = NODES["Escape" + name]
        parts = node["recognition"]["param"]["all_of"]
        assert parts[0] == "EscapeBolt" and set(checks) <= set(parts) and parts[-1] == "EscapeCheck" + name
        assert node["next"] == [target]
    for name in ("EscapeReward", "EscapeVictory", "EscapeBag"):
        assert NODES[name]["next"] == ["EscapeReceipt"]
    assert not NODES["EscapeInactive"].get("next") and not NODES["EscapeDone"].get("next")


@pytest.mark.parametrize("text", ["", "50", "50/0", "50/100", "05/150", "-3/150", "151/150", "10/150+1", "1O/150"])
def test_unknown_energy_never_becomes_permission_to_act(text):
    assert energy(lambda _: text) is None
    assert board(np.empty((1280, 720, 3), np.uint8), lambda _: text) is None
    assert board(np.empty((1920, 1080, 3), np.uint8), lambda _: "50/150") is None


def test_selection_considers_both_actual_energy_and_unspent_allowance():
    for value, remaining in product((0, 1, 4, 5, 9, 10, 50, 149, 150), range(151)):
        assert energy(lambda _: f"{value}/150") == value
        view = replace(MAP, energy=value, rooms=((49, 1050), ROOM))
        if value == 0:
            for mode in (Sweep(), Sweep("left"), Sweep(hunting=True)):
                assert select(replace(view, bags=(BAG,)), remaining, mode) == (Step("Done"), Sweep())
                assert select(replace(view, forward=(360, 1211)), remaining, mode) == (Step("Done"), Sweep())
            continue
        budget = min(value, remaining)
        step, _ = select(view, remaining, Sweep())
        assert step == (Step("Room", 5, ROOM) if budget >= 5 else Step("Right"))
        assert select(replace(view, rooms=()), remaining, Sweep())[0] == Step("Right")
        step, _ = select(replace(view, rooms=()), remaining, Sweep(hunting=True))
        assert step == (Step("Mob", 10, MOB) if budget >= 10 else Step("Right"))
        choice, _ = select(replace(view, bags=(BAG,)), remaining, Sweep("left"))
        assert choice == (Step("Room", 5, ROOM) if budget >= 5 else Step("Bag", 0, BAG))


def test_zero_balance_overrides_all_targets_and_requires_no_footer_or_tile_reading():
    image = np.zeros((1280, 720, 3), np.uint8)
    image[1187:1235, 283:438] = (60, 215, 247)

    def read(roi):
        assert roi == ENERGY
        return "0/150"

    empty = board(image, read)
    assert empty == Board(0, frozenset(), (), (), ())
    run = Explore(50)
    assert run.observe(MAP)
    assert not run.confirm("Room", empty) and run.changed(empty)
    assert run.observe(empty) and not run.confirm("Done", MAP)
    assert run.confirm("Done", empty) == HIT
    assert "能量已用完" in run.summary() and run.spent == 0
    pending = Explore(5)
    assert pending.observe(MAP) and pending.confirm("Room", MAP)
    assert not pending.observe(empty) and not pending.changed(empty)
    assert not pending.confirm("Done", empty)


def test_floor_change_precedes_room_bag_and_mob_and_keeps_debits():
    state = Explore(50)
    state.receipts.append(Step("Room", 5, ROOM))
    source = replace(MAP, energy=45, forward=(360, 1211), bags=(BAG,), floor_cells=frozenset(range(75)))
    assert select(source, 0, Sweep(hunting=True))[0] == Step("NextFloor", 0, (360, 1211))
    assert state.observe(source) and state.confirm("Room", source) is None
    assert state.confirm("NextFloor", MAP) is None
    assert state.confirm("NextFloor", source) == (340, 1191, 40, 40)
    assert not state.arrived(source)
    assert not state.arrived(replace(source, forward=None, floor_cells=frozenset(range(72))))
    assert not state.observe(source) and not state.confirm("NextFloor", source)
    assert not state.arrived(MAP)  # 余额变了
    next_view = replace(MAP, energy=45)
    assert state.arrived(next_view) and not state.arrived(next_view)
    assert state.spent == 5 and state.balance == 45 and state.floors == 1
    assert state.observe(next_view) and state.confirm("Room", next_view)


def test_a_minion_is_not_a_fallback_until_every_row_has_been_scanned():
    visible = replace(MAP, rooms=())
    step, first = select(visible, 50, Sweep())
    assert step == Step("Right") and first.saw_mob and not first.hunting
    # 右侧发现暗房，放弃下方喽啰，并让下一轮从头检查。
    assert select(MAP, 50, first) == (Step("Room", 5, ROOM), Sweep())
    cursor = first
    for edges, action in (({"right", "bottom"}, "Up"), ({"right", "top"}, "Left"), ({"left", "top"}, "Down")):
        step, cursor = select(replace(visible, edges=frozenset(edges), minions=()), 50, cursor)
        assert step == Step(action)
    assert cursor.hunting
    assert select(MAP, 50, cursor) == (Step("Room", 5, ROOM), Sweep())
    assert select(visible, 50, cursor) == (Step("Mob", 10, MOB), Sweep())
    assert select(replace(visible, bags=(BAG,)), 50, cursor) == (Step("Bag", 0, BAG), cursor)


def test_a_late_floor_or_unlock_cancels_a_planned_fight_and_needs_a_fresh_scan():
    run = Explore(50, sweep=Sweep(hunting=True))
    combat = replace(MAP, rooms=())
    floor = replace(MAP, forward=(360, 1211))
    assert run.observe(combat) and not run.changed(combat)
    assert run.changed(MAP) and run.changed(floor)
    assert not run.changed(replace(floor, energy=45))
    assert run.confirm("Mob", floor) is None and run.confirm("NextFloor", floor) is None
    assert run.observe(floor) and run.confirm("NextFloor", floor)
    assert not run.changed(MAP) and not run.observe(combat)


def test_scan_aligns_at_the_bottom_and_turns_only_at_a_matching_edge():
    sweep = Sweep()
    for edges, expected in [
        ({"top", "right"}, "Down"), (set(), "Down"), ({"bottom"}, "Left"),
        ({"bottom", "left"}, "Right"), ({"bottom"}, "Right"), ({"right", "bottom"}, "Up"),
        ({"right"}, "Left"), (set(), "Left"), ({"left"}, "Up"), ({"left", "top"}, "Right"),
        ({"top"}, "Right"), ({"right", "top"}, "Done"),
    ]:
        step, sweep = sweep.advance(frozenset(edges))
        assert step == Step(expected)
    assert Sweep().advance(frozenset({"bottom", "right"}))[0] == Step("Left")


def test_a_stuck_pan_never_enables_combat_or_implies_an_edge():
    state = Explore(50)
    static = replace(MAP, rooms=())
    for _ in range(4):
        assert state.observe(static) and state.confirm("Right", static) == HIT
    assert state.observe(static)
    assert state.confirm("Right", static) is None and not state.sweep.hunting
    assert state.confirm("Mob", static) is None and state.confirm("Done", static) is None
    changed = replace(static, floor_cells=frozenset(range(20)))
    assert state.confirm("Right", changed) == HIT


def test_a_hidden_top_cannot_cause_endless_turns_or_unlock_combat():
    state = Explore(50)
    left = replace(MAP, rooms=(), edges=frozenset({"left"}))
    right = replace(left, edges=frozenset({"right"}))
    bottom = replace(MAP, rooms=())
    assert state.observe(bottom) and state.confirm("Right", bottom) == HIT
    for i in range(6):
        edge = left if i % 2 else right
        assert state.observe(edge) and state.confirm("Up", edge) == HIT
        assert state.observe(edge) and state.confirm("Right" if i % 2 else "Left", edge) == HIT
    assert state.observe(right) and state.confirm("Up", right) is None
    assert not state.sweep.hunting and not state.pending and state.spent == 0
    assert state.confirm("Done", right) is None and state.confirm("Mob", right) is None


def test_the_lock_and_floor_title_block_every_choice_even_with_a_visible_footer():
    image = np.zeros((1280, 720, 3), np.uint8)
    image[1187:1235, 283:438] = (60, 215, 247)
    assert not transition(image)
    assert forward_button(image, reader(25, "前往下一层")) == (360, 1211)
    for label in ("回到上一层", "前往下", ""):
        with pytest.raises(ValueError):
            board(image, reader(25, label))
    for area, color in ((np.s_[477:807, 12:708], (20, 40, 70)),
                        (np.s_[605:681, 180:540], (220, 200, 175))):
        scene = image.copy()
        scene[area] = color
        assert transition(scene) and board(scene, reader(25, "前往下一层")) is None


def test_tactical_overlay_and_a_missing_top_border_are_distinct():
    image = np.zeros((1280, 720, 3), np.uint8)
    image[206:300, 623:715] = (70, 65, 25)
    assert "top" not in board(image, reader(25)).edges
    ref = read_image(IMAGE_DIR / "escape/top.png")
    image[208:254, 42:607] = ref
    assert "top" in board(image, reader(25)).edges


def test_bundled_art_only_a_lit_empty_tile_a_live_skull_and_a_bright_bag_are_targets():
    # 在空画布上排列随包的小模板，公开 CI 不需要本机游戏截图。
    image = np.zeros((1280, 720, 3), np.uint8)
    for key, x, y in (("frontier", 86, 303), ("frontier", 222, 303), ("skull", 350, 473),
                      ("bag", 508, 712), ("empty_bag", 366, 712), ("bag", 508, 113)):
        sample = read_image(IMAGE_DIR / "escape" / f"{key}.png")
        h, w = sample.shape[:2]
        image[y-h//2:y+h//2, x-w//2:x+w//2] = sample
    image[281:333, 200:242] = 255  # 第二格内部有物体，虚线仍亮也不能选。
    assert board(image, reader(30)) == Board(30, frozenset(), ((86, 303),), ((350, 498),), ((508, 737),))
    assert not picked_up(image, (508, 737)) and picked_up(image, (366, 737))
    state = Explore(0)
    view = board(image, reader(30))
    assert state.observe(view) and state.confirm("Bag", view)
    assert not state.receipt(image, reader(30))
    image[656:768, 454:562] = image[656:768, 312:420]
    assert state.receipt(image, reader(30)) and not state.receipt(image, reader(30))
    assert state.spent == 0 and "免费束口袋 1 个" in state.summary()


def reader(balance, price=""):
    return lambda roi: f"{balance}/150" if roi == ENERGY else price


def test_two_frames_price_and_receipt_are_all_required_even_across_retries():
    state = Explore(9)
    assert state.confirm("Room", MAP) is None and state.observe(MAP)
    for changed in (replace(MAP, rooms=()), replace(MAP, bags=(BAG,), rooms=()), replace(MAP, energy=49),
                    replace(MAP, rooms=((352, 947),))):
        assert state.confirm("Room", changed) is None
    assert state.confirm("Mob", MAP) is None
    assert state.confirm("Room", replace(MAP, rooms=((334, 948),))) == (314, 928, 40, 40)
    assert not state.observe(MAP) and state.confirm("Room", MAP) is None
    image = np.zeros((1280, 720, 3), np.uint8)
    for kind, balance, price in (("Preview", 50, "10"), ("Open", 45, "5"), ("Open", 50, "15"),
                                 ("Open", 50, ""), ("Open", 50, "05"), ("Open", 50, "5+")):
        assert not state.approve(kind, image, reader(balance, price))
    assert state.approve("Open", image, reader(50, "5"))
    assert not state.approve("Open", image, reader(50, "5"))
    assert not state.receipt(image, reader(45))
    image[907:990, 290:380] = (50, 50, 25)
    assert not state.receipt(image, reader(50)) and not state.receipt(image, reader(40))
    assert not state.observe(MAP) and state.spent == 0
    assert state.receipt(image, reader(45))
    assert not state.receipt(image, reader(45)) and state.spent == 5
    assert not state.observe(MAP)
    current = replace(MAP, energy=45)
    assert state.observe(current) and state.confirm("Right", current) == HIT
    assert state.confirm("Right", current) is None
    assert "开图 1 格" in state.summary() and "消耗 5/9" in state.summary()


def test_minion_cannot_skip_preview_or_reuse_any_previous_task():
    task, other = -85011, -85012
    try:
        state = Explore(10, sweep=Sweep(hunting=True))
        session_of(task).explore = state
        assert session_of(other).explore is None
        view = replace(MAP, rooms=())
        assert state.observe(view) and state.confirm("Mob", view)
        image = np.zeros((1280, 720, 3), np.uint8)
        assert not state.approve("Open", image, reader(50, "5"))
        assert not state.approve("Fight", image, reader(50, "10"))
        for price in ("", "5", "20", "110", "10.0", "1O"):
            assert not state.approve("Preview", image, reader(50, price))
        assert not state.receipt(image, reader(40))
        finish_session(task)
        assert session_of(task).explore is None
    finally:
        finish_session(task)
        finish_session(other)


def test_every_enemy_and_both_quotes_must_match_before_one_fight():
    view = replace(MAP, rooms=(), energy=10)
    room = np.random.default_rng(80).integers(0, 255, (1280, 720, 3), dtype=np.uint8)
    team = np.zeros_like(room)
    for i, icon in enumerate(enemy_row(room)):
        x = 95 + i * 112
        team[509:586, x:x+76] = icon
    state = Explore(10, sweep=Sweep(hunting=True))
    assert state.observe(view) and state.confirm("Mob", view)
    assert state.approve("Preview", room, reader(10, "10"))
    assert not state.approve("Preview", room, reader(10, "10"))
    for i in range(5):
        other = team.copy()
        x = 95 + i * 112
        other[509:586, x:x+76] = 0
        assert not state.approve("Fight", other, reader(10, "10"))
    assert not state.approve("Fight", team, reader(10, "20"))
    assert not state.approve("Fight", team, reader(5, "10"))
    assert state.approve("Fight", team, reader(10, "10"))
    assert not state.approve("Fight", team, reader(10, "10"))
    assert state.confirm("Mob", view) is None


@pytest.mark.evidence
@pytest.mark.parametrize("module", [("tools.measure.escape",), ("tools.measure.escape_replay", "--agent")])
def test_measured_pages_and_native_replay(module):
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", *module], cwd=ROOT,
                            capture_output=True, encoding="utf8", errors="replace", timeout=480)
    assert result.returncode == 0, (result.stdout + result.stderr)[-3500:]

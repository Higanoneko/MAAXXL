"""药剂只用于双推关。费用、入账和点击时序都要核实。"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import jsonc
import pytest

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "tools")]

from battle.potion import GAINS, PORTALS, check_cost, restored
BASE = ROOT / "assets/resource/base"
LIVE = ROOT / "DevDocs/evidence/event-i18n-20261227"
INTERFACE = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
SWITCH = "是否使用体力药剂推关"
NODES = {k: v for p in (BASE / "pipeline/battle").glob("*.json")
         for k, v in json.loads(p.read_text(encoding="utf-8")).items() if not k.startswith("$")}


def test_potions_disabled_outside_eligible_progression_tasks():
    assert {t["entry"] for t in INTERFACE["task"] if SWITCH in t.get("option", [])} == {
        "CheckHomepage_Auto_Main_Story", "CheckHomepage_Auto_Event_Story", "CheckIfAtBattleLevel_Auto_Battle_Only"
    }
    option = INTERFACE["option"][SWITCH]
    assert option["type"] == "switch" and option["default_case"] == "No"
    targets = {*PORTALS, "StoryPotionConfirm"}
    assert {c["name"]: c["pipeline_override"] for c in option["cases"]} == {
        value: {key: {"enabled": value == "Yes"} for key in targets} for value in ("No", "Yes")
    }
    assert all(NODES[k]["enabled"] is False for k in targets)
    assert not any(SWITCH in t.get("option", {}) for p in INTERFACE["preset"] for t in p["task"])
    for mode in ("Main", "Event"):
        portal = f"StoryPotion{mode}Open"
        assert NODES[portal]["anchor"]["StoryPotionResume"] == f"StartBattle_Auto_{mode}_Story"
        refs = {name for file in (BASE / "pipeline").rglob("*.json")
                for name, node in jsonc.loads(file.read_text(encoding="utf-8")).items()
                if not name.startswith("$") and portal in (*node.get("next", []), *node.get("on_error", []))}
        assert refs == {f"CheckIsBattle_Auto_{mode}_Story"}
        extra = f"StoryPotionContinue{mode}"
        assert extra in NODES["CheckIfAtBattleLevel_Auto_Battle_Only"]["next"]
        assert NODES[extra]["anchor"]["StoryPotionResume"] == "StartBattleCheckIfAtBattleLevel_Auto_Battle_Only"
    assert NODES["StoryPotionConfirm"]["next"] == ["StoryPotionVerified", "StoryPotionDismiss"]
    assert NODES["StoryPotionDismiss"]["next"] == ["StoryPotionVerified"]
    assert NODES["StoryPotionVerified"]["next"] == ["[Anchor]StoryPotionResume"]


@pytest.mark.parametrize("portal", PORTALS)
@pytest.mark.parametrize("kind", GAINS)
def test_exact_single_unit_and_receipt(portal, kind):
    for energy in range(10):
        after = energy + GAINS[kind]
        small = kind == "Small"
        values = ["1", "0", str(energy), str(after)]
        receipt = check_cost(portal, [kind], small, False, values)
        assert receipt and restored(receipt, f"{after}/120")
        assert not restored(receipt, f"{after - 1}/120")
        assert not restored(receipt, f"{after + 1}/120")
        assert not restored(receipt, f"{after}/9")
        assert not restored(receipt, str(after))
        assert not check_cost(portal, [kind], small, True, values)
        assert not check_cost(portal, [kind], not small, False, values)
        assert not check_cost("Sweep", [kind], small, False, values)
        assert not check_cost(portal, ["Small", "Large"], small, False, values)
        assert not check_cost(portal, ["Gem"], small, False, values)


@pytest.mark.parametrize("digits", [
    [], ["", "1", "2", "12"], ["0", "0", "1", "11"], ["02", "1", "1", "11"],
    ["2", "0", "2", "22"], ["2", "0", "2", "12"], ["2", "1", "10", "20"],
    ["2", "1", "2", "62"], ["1", "0", "2", "12", "3"], ["15", "14", "3", "13.0"],
    ["1", "0", "3", "1O"], ["15", "14", "3", "3"],
])
def test_reject_bad_amounts(digits):
    assert not check_cost("StoryPotionEventOpen", ["Small"], True, False, digits)
    assert not restored(None, "13/120")


def test_full_refill_replay():
    result = subprocess.run(
        [sys.executable, "-m", "tests.test_potions"], cwd=ROOT, encoding="utf-8", errors="replace",
        capture_output=True, timeout=175,
    )
    assert result.returncode == 0, (result.stderr + result.stdout)[-1900:]


def replay():
    from device import register_agent_customs
    from tools.measure.startup import LoggingLevelEnum, Tasker, bind, load_bundle
    from probe_pipeline import read_frame

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(BASE)
    register_agent_customs(resource)
    benefit = LIVE / "72-cn-potion-use-frames"
    low = read_frame(benefit / "002-StoryPotionEventOpen.png")
    large = read_frame(benefit / "003-StoryPotionSelectSmall.png")
    selected = read_frame(benefit / "004-StoryPotionConfirm.png")
    credited = read_frame(LIVE / "73-cn-after-confirm.png")
    ready = read_frame(LIVE / "74-cn-dose-dismiss.png")
    # 002 是 CLEAR 动画中的半暗帧。静态控制器只在点击后翻页，结算使用亮星稳定帧。
    won = read_frame(LIVE / "75-cn-dose-return-battle-frames/003-BattleEventThreeStars.png")
    home = read_frame(LIVE / "75-cn-dose-return-battle.png")
    nav = LIVE.parent / "navigation-20261226"
    main = read_frame(nav / "11-prepare.png")
    controller, tasker = bind(resource, [low])
    switch = {c["name"]: c["pipeline_override"] for c in INTERFACE["option"][SWITCH]["cases"]}

    def run(sequence, mode="Event", *, enabled=True, failure=False, at_confirmation=False):
        controller.inputs.clear()
        controller.frame = sequence[0]
        controller.frames = iter(sequence[1:])
        options = {n: {"timeout": 120, "rate_limit": 10, "post_wait_freezes": 0} for n in NODES}
        for name, value in switch["Yes" if enabled else "No"].items():
            options[name].update(value)
        if at_confirmation:
            options["StoryPotionConfirm"]["next"] = []
        entry = ("CheckIfAtBattleLevel_Auto_Battle_Only" if mode == "Continue"
                 else "CheckIsBattle_Auto_" + mode + "_Story")
        job = tasker.post_task(entry, options).wait()
        path = [n.name for n in job.get().nodes]
        clicks = [tuple(event[1:]) for event in controller.inputs]
        assert job.succeeded is not failure, (mode, path, clicks)
        return path, clicks

    attack, small, pay, close, back = (483, 1211), (401, 504), (460, 883), (260, 883), (687, 1214)
    path, clicks = run([low, home], enabled=False)
    assert clicks == [back] and "StoryPotionEventOpen" not in path
    # 只取一份回执，把实拍下一关按钮遮掉以检查自然结束。
    won[1187:1235, 376:531] = 0
    actual = [low, large, selected, credited, ready, won, home]
    path, clicks = run(actual)
    assert clicks == [attack, small, pay, close, attack, back], (path, clicks)
    assert path.count("StoryPotionConfirm") == 1 and path.count("StoryPotionVerified") == 1
    assert path.count("BattleEventThreeStars") == 1 and path[-1] == "AtHomepage_Template"
    path, clicks = run(actual, "Continue")
    assert clicks == [attack, small, pay, close, attack, back], (path, clicks)
    assert "StoryPotionContinueEvent" in path and "StartBattleCheckIfAtBattleLevel_Auto_Battle_Only" in path
    # 用主线实拍页头替换活动页头，验证路由隔离。不是主线低体力实拍。
    alternate = [image.copy() for image in actual[:5]]
    for image in alternate:
        image[0:146, 0:105] = main[0:146, 0:105]
    final_main = read_frame(nav / "14-three-star.png")
    final_main[1187:1235, 376:531] = 0
    path, clicks = run([*alternate, final_main, home], "Main")
    assert clicks == [attack, small, pay, close, attack, back], (path, clicks)
    assert "StartBattle_Auto_Main_Story" in path and "StartBattle_Auto_Event_Story" not in path
    # 直返准备页时避免补点取消。仅在余额核对无误时可继续。
    path, clicks = run([low, selected, ready, won, home])
    assert clicks == [attack, pay, attack, back], (path, clicks)
    for sequence in ([low, selected, selected], [low, selected, credited, read_frame(nav / "26-event-prepare.png")]):
        path, clicks = run(sequence, failure=True)
        assert clicks.count(pay) == clicks.count(attack) == 1, (path, clicks)
        assert "StoryPotionVerified" not in path and "StartBattle_Auto_Event_Story" not in path
    # 选药没有生效、费用被遮挡、数量不明或出现虹石时均只能取消。
    for area in ((822, 864, 428, 497), (607, 652, 176, 216), (691, 737, 166, 224),
                 (613, 645, 286, 347), (703, 735, 308, 347), (613, 645, 504, 545), (703, 735, 482, 545)):
        damaged = selected.copy()
        y1, y2, x1, x2 = area
        damaged[y1:y2, x1:x2] = 0
        path, clicks = run([low, damaged, ready, home])
        assert pay not in clicks and clicks[:2] == [attack, close], (area, path, clicks)
    path, clicks = run([low, large, large, ready, home])
    assert clicks == [attack, small, close, back], (path, clicks)
    # 用真实虹石模板覆盖费用区旁的空白，保留看似正常的药品及数字，单验否决分支。
    import cv2
    gem = cv2.imread(str(BASE / "image/daily/market_currency_diamond.png"))
    bad = selected.copy()
    h, w = gem.shape[:2]
    bad[786:786+h, 190:190+w] = gem
    path, clicks = run([low, bad, ready, home])
    assert "StoryPotionGemStop" in path and pay not in clicks and close in clicks, (path, clicks)
    # 模拟只剩大药。截断在确认动作，未伪造大药到账证据。
    only_large = large.copy()
    only_large[458:566, 362:475] = 0
    path, clicks = run([low, only_large], at_confirmation=True)
    assert clicks == [attack, pay], (path, clicks)


if __name__ == "__main__":
    replay()

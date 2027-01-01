"""推关补给只看弹窗类型与实际出击条件。实拍回放在内存控制器上运行。"""

from __future__ import annotations

import subprocess
import sys
import time

import pytest

from tests import ROOT
from tools.pipeline_nodes import load_pipeline, read_json

if __name__ == "__main__":
    sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "tools")]

PORTALS = ("StoryPotionMainOpen", "StoryPotionEventOpen")
CONTINUE = "CheckIfAtBattleLevel_Auto_Battle_Only"
LAUNCH = "StartBattleCheckIfAtBattleLevel_Auto_Battle_Only"
ORDER = "体力药剂顺序"
BASE = ROOT / "assets/resource/base"
LIVE = ROOT / "DevDocs/evidence/event-i18n-20261227"
INTERFACE = read_json(ROOT / "assets/interface.json")
SWITCH = "是否使用体力药剂推关"
NODES = load_pipeline(BASE / "pipeline/battle")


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
    pipeline = load_pipeline(BASE / "pipeline")
    for mode, other in (("Main", "Event"), ("Event", "Main")):
        portal = f"StoryPotion{mode}Open"
        prep = f"CheckIsBattle_Auto_{mode}_Story"
        refs = {name for name, node in pipeline.items()
                if portal in (*node.get("next", []), *node.get("on_error", []))}
        assert refs == {prep, CONTINUE}
        assert NODES[prep]["anchor"] == {
            f"StoryPotionResume{mode}": f"StartBattle_Auto_{mode}_Story", f"StoryPotionResume{other}": "",
        }
        assert NODES[CONTINUE]["anchor"][f"StoryPotionResume{mode}"] == f"BattleOnly{mode}Ready"
    resume = ["BattleEnergyLow", "[Anchor]StoryPotionResumeMain", "[Anchor]StoryPotionResumeEvent"]
    assert NODES["StoryPotionConfirm"]["next"] == ["StoryPotionPaidRemainder", "StoryPotionDismiss", *resume]
    assert NODES["StoryPotionDismiss"]["next"] == resume


def test_preference_only_controls_first_choice_and_is_nested_under_yes():
    choices = {c["name"]: c for c in INTERFACE["option"][SWITCH]["cases"]}
    assert choices["Yes"]["option"] == [ORDER] and not choices["No"].get("option")
    order = INTERFACE["option"][ORDER]
    assert order["default_case"] == "小药优先"
    assert {c["name"]: c["pipeline_override"] for c in order["cases"]} == {
        case: {f"StoryPotionSelect{kind}": {"enabled": kind == preferred} for kind in ("Small", "Large")}
        for case, preferred in (("小药优先", "Small"), ("大药优先", "Large"), ("沿用当前选择", None))
    }
    for key, value in order["cases"][0]["pipeline_override"].items():
        assert NODES[key]["enabled"] == value["enabled"]
    for portal in PORTALS:
        assert NODES[portal]["next"] == ["StoryPotionChoose"]
    for kind in ("Small", "Large"):
        assert NODES[f"StoryPotionSelect{kind}"]["next"] == ["GemDialog", "StoryPotionWait"]
    wait = NODES["StoryPotionWait"]
    assert wait["action"]["param"]["custom_action_param"]["time"] == 2000
    assert wait["next"] == ["GemDialog", "StoryPotionConfirm"]
    assert wait["on_error"] == ["StoryPotionAbort"]
    assert NODES["StoryPotionAbort"]["next"] == ["GemDialog", "BattleRefillStop"]
    assert NODES["StoryPotionChoose"]["next"][0] == "GemDialog"


def test_refill_uses_panel_icons_and_can_start_without_reading_counters():
    for key, node in NODES.items():
        if key.startswith(("StoryPotion", "BattleRefill")):
            assert node.get("recognition", {}).get("type") not in ("OCR", "Custom"), key
    assert NODES["StoryPotionWait"]["recognition"]["param"]["all_of"] == ["BattleRefillDrinkPanel"]
    assert NODES["StoryPotionConfirm"]["recognition"]["param"] == {
        "all_of": ["BattleRefillDrinkPanel", "BattleRefillAccept"], "box_index": 1,
    }
    assert NODES["StoryPotionPaidRemainder"]["next"] == ["GemDialogCancel"]
    assert NODES["StoryPotionResume"]["next"] == NODES["StoryPotionDismiss"]["next"]


@pytest.mark.evidence
@pytest.mark.parametrize("server", [False, True], ids=["native", "agent"])
def test_full_refill_replay(server):
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", __name__, *(["--server"] if server else [])],
        cwd=ROOT, encoding="utf-8", errors="replace",
        capture_output=True, timeout=175,
    )
    assert result.returncode == 0, (result.stderr + result.stdout)[-1900:]


def replay(server):
    from tests.native_agent import registered
    from tools.measure.startup import LoggingLevelEnum, Tasker, load_bundle

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(BASE)
    with registered(resource, server, "Flow.WaitStable"):
        exercise(resource)


def exercise(resource):
    import cv2
    from tests.native_agent import static_wait_overrides
    from tools.measure.startup import Tasker, LoginSlides
    from probe_pipeline import read_frame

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
    paid = read_frame(LIVE.parent / "potion-20261231/05-refill.png")

    class SwitchSlides(LoginSlides):
        # 选小药后人为切换到另一帧，不向框架注入点击。
        manual = None
        selected_at = changed_at = confirmed_at = 0.0

        def click(self, x, y):
            if (x, y) == small:
                self.selected_at = time.monotonic()
            if (x, y) == pay:
                self.confirmed_at = time.monotonic()
            return super().click(x, y)

        def screencap(self):
            if self.manual is not None and self.frame is selected and time.monotonic() - self.selected_at > .7:
                self.frame = self.manual
                self.changed_at = time.monotonic()
                self.manual = None
            return super().screencap()

    controller = SwitchSlides([low])
    controller.set_screenshot_target_short_side(720)
    tasker = Tasker()
    assert controller.post_connection().wait().succeeded and tasker.bind(resource, controller)
    order = {c["name"]: c["pipeline_override"] for c in INTERFACE["option"][ORDER]["cases"]}
    switch = {c["name"]: c["pipeline_override"] for c in INTERFACE["option"][SWITCH]["cases"]}

    def run(sequence, mode="Event", *, enabled=True, preference="小药优先", manual=None,
            failure=False, at_confirmation=False, entry=None):
        controller.inputs.clear()
        controller.manual = manual
        controller.selected_at = controller.changed_at = controller.confirmed_at = 0.0
        controller.frame = sequence[0]
        controller.frames = iter(sequence[1:])
        options = {n: {"timeout": 120, "rate_limit": 10, "post_wait_freezes": 0} for n in NODES}
        for name, value in switch["Yes" if enabled else "No"].items():
            options[name].update(value)
        for name, value in order[preference].items():
            options[name].update(value)
        keep = ("StoryPotionWait",) if manual is not None else ()
        for name, patch in static_wait_overrides(NODES, keep=keep).items():
            options.setdefault(name, {}).update(patch)
        if at_confirmation:
            options["StoryPotionConfirm"]["next"] = []
        if failure:
            options["FlowRetryFirst"] = {"enabled": False}
        entry = entry or (CONTINUE if mode == "Continue" else f"CheckIsBattle_Auto_{mode}_Story")
        job = tasker.post_task(entry, options).wait()
        path = [n.name for n in job.get().nodes]
        clicks = [tuple(event[1:]) for event in controller.inputs]
        assert job.succeeded is not failure, (mode, path, clicks)
        return path, clicks

    attack, small, pay, close, back = (483, 1211), (401, 504), (460, 883), (260, 883), (687, 1214)
    path, clicks = run([low, home], enabled=False)
    assert clicks == [back] and "StoryPotionEventOpen" not in path
    # 只取一份回执，把实拍下一关按钮遮掉以检查自然结束。
    next_level = won.copy()
    won[1187:1235, 376:531] = 0
    actual = [low, large, selected, credited, ready, won, home]
    path, clicks = run(actual)
    assert clicks == [attack, small, pay, close, attack, back], (path, clicks)
    assert path.count("StoryPotionConfirm") == 1 and path.count("StartBattle_Auto_Event_Story") == 1
    assert path.count("BattleEventThreeStars") == 1 and path[-1] == "AtHomepage_Template"
    path, clicks = run(actual, "Continue")
    assert clicks == [attack, small, pay, close, attack, back], (path, clicks)
    assert path.count("StoryPotionEventOpen") == path.count("BattleOnlyEventReady") == path.count(LAUNCH) == 1
    assert "BattleOnlyMainReady" not in path
    # 用主线实拍页头替换活动页头，验证路由隔离。不是主线低体力实拍。
    alternate = [image.copy() for image in actual[:5]]
    for image in alternate:
        image[0:146, 0:105] = main[0:146, 0:105]
    final_main = read_frame(nav / "14-three-star.png")
    final_main[1187:1235, 376:531] = 0
    path, clicks = run([*alternate, final_main, home], "Main")
    assert clicks == [attack, small, pay, close, attack, back], (path, clicks)
    assert "StartBattle_Auto_Main_Story" in path and "StartBattle_Auto_Event_Story" not in path
    # 连续推关也必须按主线来源返回。主线低体力使用上面的组合画面。
    path, clicks = run([*alternate, final_main, home], "Continue")
    assert clicks == [attack, small, pay, close, attack, back], (path, clicks)
    assert path.count("StoryPotionMainOpen") == path.count("BattleOnlyMainReady") == path.count(LAUNCH) == 1
    assert "BattleOnlyEventReady" not in path
    # 直返准备页、体力余额与预览不同、遮掉全部数字，均按当前能否出击处理。
    no_digits = selected.copy()
    for y in (613, 703):
        no_digits[y:y+32, 244:350] = 0
        no_digits[y:y+32, 435:545] = 0
    no_digits[776:819, 341:518] = 0
    no_digits[824:858, 468:506] = 0
    no_digits[530:559, 276:441] = 0
    no_balance = ready.copy()
    no_balance[76:135, 594:702] = 0
    for panel, prepared in [(selected, ready), (selected, read_frame(nav / "26-event-prepare.png")),
                            (no_digits, no_balance)]:
        path, clicks = run([low, panel, prepared, won, home])
        assert clicks == [attack, pay, attack, back], (path, clicks)
        assert path.count("StartBattle_Auto_Event_Story") == 1
    # 残留面板只点取消，仍无法出击时不得再开补给或重复提交。
    for sequence in ([low, selected, low, home], [low, selected, selected, low, home]):
        path, clicks = run(sequence)
        assert clicks.count(pay) == clicks.count(attack) == 1 and clicks[-1] == back, (path, clicks)
        assert "BattleEnergyLow" in path and "StartBattle_Auto_Event_Story" not in path
    # 只有优先的另一种药在场时才点选药。缺少首选时保留游戏已经选中的药。
    only_large = large.copy()
    only_large[458:566, 362:475] = 0
    only_small = selected.copy()
    only_small[458:566, 261:357] = 0
    for panel, preference in ((only_large, "小药优先"), (only_small, "大药优先"),
                              (large, "大药优先"), (large, "沿用当前选择"), (selected, "沿用当前选择")):
        path, clicks = run([low, panel], preference=preference, at_confirmation=True)
        assert clicks == [attack, pay], (path, clicks)
    path, clicks = run([low, selected, large], preference="大药优先", at_confirmation=True)
    assert clicks == [attack, (304, 504), pay], (path, clicks)
    # 在真实的两秒等待窗口内手换，确认前不会再切回小药。
    path, clicks = run([low, large, selected], manual=large, at_confirmation=True)
    assert clicks == [attack, small, pay] and controller.frame is large, (path, clicks)
    assert 0 < controller.changed_at < controller.confirmed_at
    assert controller.confirmed_at - controller.changed_at >= 1.9
    # 手动更换后即便余额与首选预览不符也照常出击。
    path, clicks = run([low, large, selected, no_balance, won, home], manual=large)
    assert clicks == [attack, small, pay, attack, back] and path.count("StoryPotionConfirm") == 1, (path, clicks)
    # 无药实拍、价格变成两位数和报价无法辨认。保留面板内虹石图标。
    other_price = paid.copy()
    for x, y, w, h in [(600, 55, 90, 45), (240, 484, 103, 125), (345, 652, 20, 41),
                       (234, 709, 231, 32), (468, 759, 47, 32)]:
        other_price[y:y+h, x:x+w] = 0
    gem_close = (199, 816)
    higher = other_price.copy()
    for pos in ((345, 679), (468, 782)):
        cv2.putText(higher, "30", pos, cv2.FONT_HERSHEY_SIMPLEX, .55, (255, 255, 255), 2)
    # 遮住两行余额和正文的虹石，只保留确认键上方的图标。
    single_gem = higher.copy()
    single_gem[475:623, 160:239] = 0
    single_gem[650:695, 300:345] = 0
    for popup in (paid, higher, other_price, single_gem):
        path, clicks = run([low, popup, low, home])
        assert clicks == [attack, gem_close, back] and "GemDialog" in path, (path, clicks)
        path, clicks = run([popup, home], entry="BattleRefillCancel")
        assert clicks == [gem_close], (path, clicks)
    # 同一连续任务内两次缺体力。每关可各用一次，第三次遇虹石兑换即取消并收尾。
    path, clicks = run([low, selected, ready, next_level, low, large, selected, credited, ready,
                        next_level, low, higher, low, home], "Continue")
    assert clicks == [attack, pay, attack, (456, 1204), attack, small, pay, close,
                      attack, (456, 1204), attack, gem_close, back], (path, clicks)
    assert path.count("BattleOnlyEventReady") == path.count("StoryPotionConfirm") == path.count(LAUNCH) == 2
    assert path.count("BattleOnlyThreeStars") == 2 and path.count("GemDialog") == 1
    # 等待时变成虹石也必须取消，药剂确认后变成虹石则关掉并检查可否出击。
    path, clicks = run([low, large, selected, low, home], manual=paid)
    assert clicks == [attack, small, gem_close, back] and "StoryPotionConfirm" not in path, (path, clicks)
    path, clicks = run([low, selected, paid, ready, won, home])
    assert clicks == [attack, pay, gem_close, attack, back], (path, clicks)
    path, clicks = run([low, selected, higher, low, home])
    assert clicks == [attack, pay, gem_close, back] and path.count("StoryPotionConfirm") == 1, (path, clicks)
    # 确认只依赖药剂窗。当前药品图标无法分类时，沿用该选择，不强行换药。
    other_drink = selected.copy()
    other_drink[600:659, 172:230] = 0
    path, clicks = run([low, other_drink, ready, won, home])
    assert clicks == [attack, pay, attack, back], (path, clicks)
    # 免费购买面板里有零价虹石。遮掉它后，缺少虹石仍不能替代对药剂窗的正向识别。
    market_panel = read_frame(nav / "03-free-panel.png")
    for covered in (False, True):
        if covered:
            market_panel[748:785, 431:472] = 0
        sequence = [low, market_panel] if covered else [low, market_panel, low, home]
        path, clicks = run(sequence, failure=covered)
        assert ("GemDialogCancel" in path) == (not covered), path
        assert clicks == ([attack] if covered else [attack, (199, 809), back])
        assert "StoryPotionConfirm" not in path, (path, clicks)
    # 仅顶栏有虹石时照常，弹窗中出现虹石时优先取消。
    gem = cv2.imread(str(BASE / "image/daily/market_currency_diamond.png"))
    upper, bad = selected.copy(), selected.copy()
    h, w = gem.shape[:2]
    upper[76:76+h, 574:574+w] = gem
    bad[786:786+h, 190:190+w] = gem
    path, clicks = run([low, upper], at_confirmation=True)
    assert clicks == [attack, pay], (path, clicks)
    path, clicks = run([low, bad, ready, home])
    assert "GemDialog" in path and clicks == [attack, (199, 884), back], (path, clicks)


if __name__ == "__main__":
    replay("--server" in sys.argv)

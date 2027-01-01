"""挑战任务离线回放。所有输入只推进内存截图，不打开模拟器。"""

from __future__ import annotations

import pytest
import json
import subprocess
import sys

import jsonc
from tests import ROOT


EVIDENCE = ROOT / "DevDocs/evidence"
DISCOVERY = EVIDENCE / "discovery-20261226"
TRIAL = EVIDENCE / "assistant-20261226"
DISPATCH = EVIDENCE / "dispatch-20261226"
NAV = EVIDENCE / "navigation-20261226"
BASE = ROOT / "assets/resource/base"
PI = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
NODES = {
    key: node
    for name in ("challenge", "trial", "trial_climb", "tower", "auto_battle_only_level", "shortage", "sweep")
    for key, node in json.loads((BASE / f"pipeline/battle/{name}.json").read_text(encoding="utf-8")).items()
    if not key.startswith("$")
}


def option_case(option, case):
    return next(item["pipeline_override"] for item in PI["option"][option]["cases"] if item["name"] == case)


def test_material_defaults_and_one_off_trials():
    texts = json.loads((ROOT / "assets/i18n/zh_cn.json").read_text(encoding="utf8"))
    tasks = {t["entry"]:t for t in PI["task"]}
    for name, stem in (("工坊", "BattleWorkshop"), ("健身", "BattleGym")):
        task = tasks[stem+"Preview"]
        assert not task["default_check"] and name+"出击" not in PI["option"]
        assert task["option"] == [name+"分类", "日常通关方式", "素材刷取限制"]
        assert PI["option"][name+"分类"]["default_case"] == "按开放情况选择"
        assert NODES[stem+"Ready"]["next"] == ["GemDialog", stem+"Mode"]
        assert NODES[stem+"Start"]["max_hit"] == 3
        select = stem + "Select"
        choices = PI["option"][name+"分类"]["cases"]
        assert NODES[select]["next"] == choices[0]["pipeline_override"][select]["next"]
        locked = []
        for case in choices[1:]:
            opened, closed = case["pipeline_override"][select]["next"]
            assert closed == opened + "Locked"
            assert opened.startswith(stem) and opened in NODES[select]["next"][:-1]
            lock = NODES[closed]
            page, padlocks, icon = lock["recognition"]["param"]["all_of"]
            assert page == stem + "Page" and padlocks == "BattleMaterialPadlock"
            assert lock["recognition"]["param"]["box_index"] == 2
            assert icon["sub_name"] == "MaterialIcon"
            assert icon["recognition"]["param"]["roi"] == padlocks
            assert icon["recognition"]["param"]["roi_offset"] == [-154, -14, 47, 32]
            assert icon["recognition"]["type"] == "TemplateMatch"
            assert icon["recognition"]["param"]["template"] == [
                "battle/material_" + opened.removeprefix(stem).lower() + "_icon.png"
            ]
            assert "action" not in lock and lock["next"] == ["CheckHomepage_Template"]
            notice = lock["focus"]["Node.Action.Starting"]
            message = texts[notice["content"].removeprefix("$")]
            assert "关卡未开放" in message and case["name"] in message
            assert set(notice["display"]) == {"log", "toast"}
            locked.append(closed)
        assert NODES[stem+"AllLocked"]["recognition"]["param"]["all_of"] == locked
        assert NODES[select]["next"][-1] == "BattleMaterialUnavailable"
    assert PI["option"]["素材刷取限制"]["default_case"] == "当前体力上限"
    assert PI["option"]["手填素材场数"]["inputs"][0]["verify"] == "^[1-3]$"
    assert PI["option"]["日常通关方式"]["default_case"] == "速通"
    assert "BattleTrial" not in tasks
    assert tasks["BattleTrialClimb"]["option"] == ["试炼区域", "允许试炼空位"]
    regions = PI["option"]["试炼区域"]
    assert regions["default_case"] == "极限山岳"
    assert [case["name"] for case in regions["cases"]] == ["极限山岳", "地热峡谷", "激流群岛", "古树林地"]
    for node, override in option_case("试炼区域", "极限山岳").items():
        assert NODES[node]["recognition"] == override["recognition"]
    assert PI["option"]["允许试炼空位"]["default_case"] == "No"
    for key in ("BattleTrialClimbStart", "BattleTrialClimbNext"):
        assert "max_hit" not in NODES[key]


def trial_region(area):
    # 这些旧的直接查卡路径只在内部回归中保留，不给用户暴露试炼预览。
    zone, icon = {"极限山岳": ("Mountain", "Fist"), "地热峡谷": ("Fire", "Flame"),
                  "激流群岛": ("Water", "Wave"), "古树林地": ("Forest", "Leaf")}[area]
    return {"BattleTrialSelect": {"next": ["BattleTrial"+zone]},
            "BattleTrialTargetCard": {"recognition": {"type": "And", "param": {"all_of": ["BattleTrial"+icon]}}},
            "BattleTrialOpenTop": {"next": ["BattleTrialForestPreview" if zone == "Forest" else "BattleTrialReady"]}}


@pytest.mark.evidence
def test_material_templates_reproduce_from_recorded_frames():
    import numpy as np
    from PIL import Image

    from tools.measure.battle_challenge import template_path, templates

    for name, pixels in templates():
        with Image.open(template_path(name)) as template:
            assert np.array_equal(np.asarray(template.convert("RGB")), pixels), name


@pytest.mark.evidence
def test_challenges_in_isolated_runtime():
    result = subprocess.run(
        [sys.executable, "-m", __name__], cwd=ROOT, capture_output=True,
        encoding="utf-8", errors="replace", timeout=210,
    )
    assert result.returncode == 0, result.stderr + result.stdout


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    sys.path.insert(0, str(ROOT / "agent"))
    from custom.reco.material import MaterialBudget
    from tools.measure.startup import bind
    from probe_pipeline import DEFAULT_RESOURCE, LoggingLevelEnum, Tasker, load_bundle, read_frame

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    from tests.native_agent import add_battle_replays, shorten_static_waits
    add_battle_replays(resource)
    shorten_static_waits(resource, register=True)
    assert resource.register_custom_recognition(MaterialBudget.name, MaterialBudget())
    fast = {name: {"timeout": 180, "rate_limit": 20} for name in NODES}
    fast.update({name: {"timeout": 180, "rate_limit": 20} for name in resource.node_list
                 if name.startswith(("BattleSingle", "BattleTrial"))})

    def run(entry, frames, success, *, override=None):
        controller, tasker = bind(resource, frames)
        options = {k: v.copy() for k, v in fast.items()}
        if entry in ("BattleWorkshopPreview", "BattleGymPreview"):
            # 定位用例在指定子页面开始。主页全流程用例会执行真实前置检查。
            if frames[0] is not home:
                options["TaskStartHome"] = {"enabled": False}
            base = entry.removesuffix("Preview")
            if base+"Mode" not in (override or {}):
                options[base+"Ready"]["next"] = []
        for k, v in (override or {}).items():
            options.setdefault(k, {}).update(v)
        result = tasker.post_task(entry, options).wait()
        names = [node.name for node in result.get().nodes]
        assert result.succeeded == success, (entry, controller.inputs, names)
        assert all(action[0] == "click" for action in controller.inputs)
        return [tuple(action[1:]) for action in controller.inputs], names

    def frame(name):
        return read_frame(DISCOVERY / f"{name}.png")

    home, go = frame("01-home"), frame("19-go")
    menu, scrolled = frame("20-challenges"), frame("29-challenge-scroll")
    dual = {
        "Workshop": read_frame(TRIAL / "25-workshop-prepare.png"),
        "Gym": read_frame(TRIAL / "30-gym-prepare.png"),
    }
    normal = read_frame(NAV / "11-prepare.png")
    daily = EVIDENCE / "daily-20261227"

    def daily_frame(number):
        return read_frame(next(daily.glob(f"{number:02d}-*.png")))

    # 补充面板先确认两行闪电和箭头，绝不触碰右侧的确认或道具。
    for popup, prepared in [(83, 82), (91, 90)]:
        inputs, names = run("CheckHomepage_Template", [daily_frame(popup), daily_frame(prepared), home], True)
        assert inputs == [(260, 883), (687, 1214)] and names.count("BattleRefillCancel") == 1
        for x, y in [(377, 607), (377, 697), (336, 656), (180, 856)]:
            invalid = daily_frame(popup).copy()
            invalid[y:y+42, x:x+48] = 0
            inputs, _ = run("BattleRefillCancel", [invalid], False)
            assert inputs == []
    for entry in ("SweepFarmSelected", "CheckIfAtBattleLevel_Auto_Battle_Only",
                  "CheckIsBattle_Auto_Event_Story", "CheckIsBattle_Auto_Main_Story",
                  "EnergyNotEnough_Daily_Event_Battle", "BattleSingle"):
        inputs, names = run(entry, [daily_frame(90), home], True)
        assert inputs == [(687, 1214)] and names[-1] == "AtHomepage_Template"
    for kind, row, folded, expanded, target, moved, arrow in (
        ("Workshop", "Jelly", "21-workshop", "22-workshop-list", (366, 503), (366, 356), (595, 298)),
        ("Gym", "Fight", "24-gym", "25-gym-list", (345, 734), (345, 586), (597, 210)),
    ):
        base = "Battle" + kind
        entry = base + "Preview"
        closed, opened = frame(folded), frame(expanded)
        level = base + row + "Verify"
        card = (413, 425) if kind == "Workshop" else (413, 338)
        start, ready = base + "Start", base + "Ready"
        prepared = dual[kind]
        low_list, low_ready = (81, 82) if kind == "Workshop" else (86, 87)
        for initial, seq, expected, skip in (
            (entry, [daily_frame(low_list), home], [], "BattleMaterialLow"),
            (entry, [opened, daily_frame(low_ready), home], [card], base + "Shortage"),
        ):
            inputs, names = run(initial, seq, True)
            assert inputs == [*expected, (687, 1214)] and skip in names, (inputs, names)
            location = "Row" if skip == "BattleMaterialLow" else "Start"
            reason = "BothLow" if kind == "Gym" else "NoEnergy"
            assert names.count("BattleMaterial" + location + reason) == 1
            assert start not in names and base + "SweepOpen" not in names
            assert start not in names
        if kind == "Gym":
            # 单独模拟有体力、没有入场券的卡片。数字以外仍用原始记录。
            no_ticket = opened.copy()
            no_ticket[371:394, 461:489] = daily_frame(86)[371:394, 461:489]
            inputs, names = run(entry, [no_ticket, home], True)
            assert inputs == [(687, 1214)] and "BattleMaterialLow" in names
        inputs, names = run(entry, [home, go, menu, closed, opened, prepared], True)
        assert inputs == [(365, 1072), (583, 794), target, arrow, card]
        assert names[-1] == ready and start not in names
        inputs, _ = run(entry, [scrolled, closed, opened, prepared], True)
        assert inputs == [moved, arrow, card]
        inputs, _ = run(entry, [go, menu, closed, opened, prepared], True)
        assert inputs == [(583, 794), target, arrow, card]
        inputs, _ = run(entry, [closed, opened, prepared], True)
        assert inputs == [arrow, card]
        # 推荐分类已经展开时不能再次点击折叠。
        inputs, _ = run(entry, [menu, opened, prepared], True)
        assert inputs == [target, card]
        from pi_input import input_patch
        execute = {**input_patch(PI["option"]["手填素材场数"], {"runs": "1"}),
                   **option_case("日常通关方式", "逐场战斗")}
        won = read_frame(TRIAL / ("47-workshop-result.png" if kind == "Workshop" else "49-gym-result.png"))
        partial = won.copy()
        partial[904:944, 534:574] = 0
        # 在已选逐场战斗时禁用出击节点，核对准备页不会改点速通。
        inputs, names = run(entry, [opened, prepared], False, override={**execute, start: {"enabled": False}})
        assert inputs == [card] and start not in names
        inputs, names = run(entry, [opened, prepared, won, home], True, override=execute)
        assert inputs == [card, (500, 1200), (687, 1214)]
        assert names.count(start) == 1 and names[-1] == "AtHomepage_Template"
        if kind == "Workshop":
            # 以实拍中的数字替换顶栏余额。每场从已确认的三星结算回主页，复查原菜单，不点再战。
            three = option_case("日常通关方式", "逐场战斗")
            second, last = prepared.copy(), prepared.copy()
            second[87:121, 476:512] = daily_frame(82)[87:121, 476:512]
            last[87:121, 476:512] = daily_frame(21)[87:121, 627:663]
            reload_stage = [home, go, menu, opened]
            inputs, names = run(entry, [opened, prepared, won, *reload_stage, second, won,
                                        *reload_stage, last, won, home], True, override=three)
            assert names.count("BattleMaterialThreeStars") == names.count(start) == 3
            assert names.count("BattleMaterialReplayHome") == 2
            assert inputs.count((500, 1200)) == inputs.count((687, 1214)) == 3
            for frame_after, end in ((prepared, []), (second, [partial])):
                inputs, names = run(entry, [opened, prepared, won, *reload_stage, frame_after, *end],
                                    False, override=three)
                assert inputs.count((500, 1200)) == 1 + len(end)
                assert names.count("BattleMaterialReplayHome") == 1
        inputs, names = run(entry, [opened, prepared, partial], False, override=execute)
        assert inputs == [card, (500, 1200)] and "CheckHomepage_Template" not in names
        inputs, _ = run("BattleSingle", [prepared], False)
        assert not inputs
        for bad in (normal, dual["Gym" if kind == "Workshop" else "Workshop"]):
            inputs, _ = run(entry, [opened, bad], False, override=execute)
            assert inputs == [card]
        for x, y, w, h in [(475, 1212, 23, 19), (499, 1212, 24, 19), (498, 1192, 24, 16)]:
            covered = prepared.copy()
            covered[y:y+h, x:x+w] = 0
            inputs, _ = run(entry, [opened, covered], False, override=execute)
            assert inputs == [card]
        for other in (frame("27-schedule"), read_frame(NAV / "13-battle.png")):
            inputs, _ = run(entry, [other], False)
            assert not inputs
        # 进入不同材料页、卡片缺失、锁定分类或加载停滞均不得点关卡。
        wrong = frame("24-gym" if kind == "Workshop" else "21-workshop")
        for bad in (wrong, closed):
            inputs, _ = run(entry, [menu, bad], False)
            assert inputs == ([target] if bad is wrong else [target, arrow])
        for y in (97, 190):
            incomplete = opened.copy()
            top = (267 if kind == "Workshop" else 179) + y
            incomplete[top:top+32, 413:610] = 0
            inputs, _ = run(entry, [menu, incomplete], False)
            assert inputs == [target]
        # 去色一颗星、遮住票数或体力值时，整张绿幕模板仍可能命中。
        # 同卡定位的小区域必须独立通过。
        for x, y, w, h in [(578, 96, 30, 32), (464, 190, 21, 27), (557, 190, 38, 27)]:
            changed = opened.copy()
            top = (267 if kind == "Workshop" else 179) + y
            part = changed[top:top+h, x:x+w]
            part[:] = part.mean(axis=2, keepdims=True) if y == 96 else 98
            inputs, names = run(entry, [menu, changed], False)
            assert inputs == [target] and level not in names

    # 展开其他分类会改变触点。复用同布局的健身准备页，仅验证预览路径。
    for category, previous, expanded, first_y, shifted_y, stage_y in (
        ("柔术道馆", "31-fight-list", "32-judo", 298, 458, 426),
        ("飞轮冲刺", "32-judo", "33-spin", 385, 545, 513),
        ("心肺训练", "33-spin", "34-cardio", 473, 633, 601),
        ("瑜伽教室", "34-cardio", "35-yoga", 561, 721, 689),
    ):
        option = option_case("健身分类", category)
        for source, y in (("28-gym", first_y), (previous, shifted_y)):
            frames = [read_frame(TRIAL / f"{name}.png") for name in (source, expanded)]
            inputs, names = run("BattleGymPreview", [*frames, dual["Gym"]], True, override=option)
            assert inputs == [(597, y), (413, stage_y)] and names[-1] == "BattleGymReady"

    refresh = EVIDENCE / "refresh-20261227"
    toy_closed, toy_open, toy_ready = (read_frame(refresh / f"{n}.png") for n in (
        "52-workshop-sunday", "53-toy-open", "54-toy-prepare"))
    toy = option_case("工坊分类", "玩具工坊")
    inputs, names = run("BattleWorkshopPreview", [toy_closed, toy_open, toy_ready], True, override=toy)
    assert inputs == [(595, 210), (413, 337)] and names[-1] == "BattleWorkshopReady"
    inputs, names = run("BattleWorkshopPreview", [frame("21-workshop"), home], True, override=toy)
    assert inputs == [(687, 1214)] and "BattleWorkshopToyLocked" in names
    assert "BattleWorkshopJellyExpand" not in names

    # 28 日果冻和四个健身分类实拍上锁。第一行展开后，后面各行整体下移约 160 像素。
    today = EVIDENCE / "routines-20261228"
    for kind, key, categories in (
        ("Workshop", "工坊分类", [("果冻工坊", "Jelly", 273, 279)]),
        ("Gym", "健身分类", [("柔术道馆", "Judo", 273, 279), ("飞轮冲刺", "Spin", 360, 367),
                           ("心肺训练", "Cardio", 448, 454), ("瑜伽教室", "Yoga", 536, 542)]),
    ):
        stem = "Battle" + kind
        closed = read_frame(today / f"48-{kind.lower()}-list.png")
        shifted = read_frame(today / f"49-{kind.lower()}-expanded.png")
        for category, name, iy, lock_y in categories:
            patch = option_case(key, category)
            for page in (closed, shifted):
                inputs, trace = run(stem+"Preview", [page, home], True, override=patch)
                assert inputs == [(687, 1214)] and stem+name+"Locked" in trace
                assert not any(n.endswith(("Expand", "Verify", "Start", "Confirm")) for n in trace)
            # 即使别的分类仍然有锁，也不能借用；看不清目标时不换到其它开放项。
            for x, y, w, h in ((99, iy, 50, 51), (241, lock_y, 29, 35)):
                occluded = closed.copy()
                occluded[y:y+h, x:x+w] = 0
                inputs, trace = run(stem+"Preview", [occluded], False, override=patch)
                assert not inputs and not any(n.endswith("Locked") for n in trace)
                assert "BattleMaterialUnavailable" not in trace
        # 指定项和自动选择均不得因为相邻行有锁而误报开放行已锁。
        active = "玩具工坊" if kind == "Workshop" else "搏击擂台"
        hidden_triangle = closed.copy()
        hidden_triangle[196:226, 581:615] = 0
        for patch in (option_case(key, active), option_case(key, "按开放情况选择")):
            inputs, trace = run(stem+"Preview", [hidden_triangle], False, override=patch)
            assert not inputs and not any(n.endswith("Locked") for n in trace)
            assert "BattleMaterialUnavailable" not in trace

    # 周一搏击开放。内存中保留搏击图标，只把同页锁定行的右侧标题和锁标移到第一行。
    all_locked = read_frame(today / "48-gym-list.png")
    all_locked[179:243, 155:629] = all_locked[267:331, 155:629].copy()
    inputs, trace = run("BattleGymPreview", [all_locked, home], True, override=option_case("健身分类", "搏击擂台"))
    assert inputs == [(687, 1214)] and "BattleGymFightLocked" in trace
    inputs, trace = run("BattleGymPreview", [all_locked, home], True)
    assert inputs == [(687, 1214)] and "BattleMaterialUnavailable" in trace

    # 极限山岳只确认第一张完整可见卡，未确认三星不能自动重打。
    def trial_frame(name):
        return read_frame(TRIAL / f"{name}.png")

    route = [trial_frame(x) for x in ("20-home", "21-go", "36-challenge", "37-trials", "38-trial-levels")]
    prepare, result, back = map(trial_frame, ("39-trial-prep", "41-trial", "42-trial-home"))
    navigation = [(365, 1067), (583, 794), (364, 948), (595, 208)]
    inputs, names = run("BattleTrial", [*route, back], True, override={"BattleTrialMountainSelect": {"next": ["BattleTrialCompleted"]}})
    assert inputs == [*navigation, (687, 1214)] and "BattleTrialCompleted" in names
    preview = {"BattleTrialMountainSelect": {"next": ["BattleTrialOpenTop"]}}
    end = trial_frame("71-trial-finish")
    inputs, names = run("BattleTrialResult", [end, back], True)
    assert inputs == [(687, 1214)] and "BattleTrialTopReached" in names
    inputs, _ = run("BattleSingle", [prepare, result, back], True)
    assert inputs == [(354, 1213), (687, 1214)]
    # 尽管显式允许两场，41 只有再战按钮，不得视为有下一关。
    settings = {"NextLevel_Auto_Battle_Only": {"max_hit": 1}}
    inputs, names = run("CheckIfAtBattleLevel_Auto_Battle_Only", [prepare, result, back], True, override=settings)
    assert inputs == [(354, 1213), (687, 1214)]
    assert "NoNextLevel_Auto_Battle_Only" in names
    for x, y, w, h in [(548, 211, 31, 32), (530, 306, 30, 25)]:
        incomplete = route[-1].copy()
        incomplete[y:y+h, x:x+w] = 0
        inputs, _ = run("BattleTrialMountainSelect", [incomplete], False, override=preview)
        assert not inputs
    masked = prepare.copy()
    masked[1201:1221, 405:430] = 0
    for invalid in (masked, normal, dual["Gym"], dual["Workshop"]):
        inputs, _ = run("BattleTrialReady", [invalid], False)
        assert not inputs

    # 林地只允许检查和预览。两个选项分别控制目标和模式，不能在区域切换后误开另一张卡。
    mountain = trial_region("极限山岳")
    forest = trial_region("古树林地")
    inspect = {"BattleTrialMountainSelect": {"next": ["BattleTrialCompleted"]}}
    inputs, names = run("BattleTrial", [*route, prepare], True, override={**mountain, **preview})
    assert inputs == [*navigation, (403, 268)] and names[-1] == "BattleTrialReady"
    go, menu, hub, leaf, team = (read_frame(DISPATCH / f"{name}.png") for name in (
        "13-battle", "14-challenge", "15-trial", "16-forest", "17-forest-ready",
    ))
    inputs, names = run("BattleTrial", [go, menu, hub, leaf, back], True, override={**forest, **inspect})
    assert inputs[-2:] == [(595, 471), (687, 1214)] and "BattleTrialCompleted" in names
    assert "BattleTrialMountain" not in names
    inputs, names = run("BattleTrial", [hub, leaf, team], True, override={**forest, **preview})
    assert inputs == [(595, 471), (403, 268)] and names[-1] == "BattleTrialForestPreview"
    assert "BattleTrialClimbStart" not in names and "BattleTrialReady" not in names
    for wrong, selection in ((leaf, mountain), (route[-1], forest)):
        inputs, _ = run("BattleTrial", [wrong], False, override={**selection, **preview})
        assert not inputs
    inputs, _ = run("BattleTrial", [leaf, prepare], False, override={**forest, **preview})
    assert inputs == [(403, 268)]  # 不能将错入的山岳准备页当作林地准备页。

    # 周日两行均开放，其他实拍里都锁定。核对列表身份、开放状态和五个槽，不能靠换队箭头。
    sunday, fire, fire_ready, water, water_ready = (
        read_frame(next(refresh.glob(f"{i}-*.png"))) for i in (44, 45, 46, 49, 50))
    for area, target, levels, full, other in (
        ("地热峡谷", (595, 296), fire, fire_ready, water),
        ("激流群岛", (595, 383), water, water_ready, fire),
    ):
        region = trial_region(area)
        inputs, names = run("BattleTrial", [sunday, levels, back], True, override={**region, **inspect})
        assert inputs == [target, (687, 1214)] and "BattleTrialCompleted" in names, (inputs, names)
        inputs, names = run("BattleTrial", [sunday, levels, full], True, override={**region, **preview})
        assert inputs == [target, (403, 268)] and names[-1] == "BattleTrialReady"
        inputs, _ = run("BattleTrial", [sunday, other], False, override={**region, **preview})
        assert inputs == [target]
        for closed_hub in (route[-2], hub):
            inputs, _ = run("BattleTrial", [closed_hub], False, override={**region, **preview})
            assert not inputs
        inputs, names = run("CheckHomepage_Template", [full, back], True)
        assert inputs == [(687, 1214)] and names[-1] == "AtHomepage_Template"
        for x in (179, 289, 400, 510, 621):
            blocked = full.copy()
            blocked[1109:1123, x:x+10] = 0
            inputs, _ = run("BattleTrialClimb", [blocked], False)
            assert not inputs
    inputs, _ = run("BattleSingle", [team], False)
    assert not inputs
    inputs, names = run("CheckHomepage_Template", [team, back], True)
    assert inputs == [(687, 1214)] and names[-1] == "AtHomepage_Template"
    locked = hub.copy()
    locked[442:506, 570:628] = hub[267:331, 570:628]  # 同一张图第二行的灰色锁定状态。
    inputs, _ = run("BattleTrial", [locked], False, override={**forest, **preview})
    assert not inputs
    for x, y, w, h in ((550, 211, 26, 29), (538, 308, 12, 21), (150, 230, 82, 80)):
        incomplete = leaf.copy()
        incomplete[y:y+h, x:x+w] = 0
        inputs, _ = run("BattleTrial", [hub, incomplete], False, override={**forest, **preview})
        assert inputs == [(595, 471)]
    leading_digit = leaf.copy()
    leading_digit[311:327, 523:525] = 240
    inputs, _ = run("BattleTrial", [hub, leading_digit], False, override={**forest, **preview})
    assert inputs == [(595, 471)]  # 即使保留末位 0，也需完整数值匹配。
    for x, y, w, h in ((380, 1201, 50, 20), (451, 1009, 149, 49), (91, 498, 35, 109)):
        incomplete = team.copy()
        incomplete[y:y+h, x:x+w] = 0
        inputs, _ = run("BattleTrialForestPreview", [incomplete], False)
        assert not inputs

    # 推关从选定的零体力准备页开始。93 → 94 的两帧来自同一场三星与实际「前往下关」。
    def challenge(name):
        return read_frame(EVIDENCE / "challenge-20261227" / f"{name}.png")

    trial, won, following = map(challenge, ("40-forest-93-ready", "41-forest-93-result", "42-after-93-preview"))
    below = {"BattleZeroStars": challenge("08-forest-zero"), "BattleTwoStars": challenge("33-forest-88-result")}
    climb = option_case("允许试炼空位", "Yes")
    for config in ({}, option_case("允许试炼空位", "No")):
        inputs, names = run("BattleTrialClimb", [trial], True, override=config)
        assert not inputs and names[-1] == "BattleTrialForestPreview"
    for stop, frame in below.items():
        inputs, names = run("BattleTrialClimb", [trial, frame], True, override=climb)
        assert inputs == [(354, 1213)] and names[-1] == stop
        inputs, names = run("BattleTrialClimb", [trial, won, following, frame], True, override=climb)
        assert len(inputs) == 3 and names[-1] == stop
        assert inputs[0] == inputs[2] == (354, 1213)
        assert 375 <= inputs[1][0] < 530 and 1187 <= inputs[1][1] < 1235
        assert names.count("BattleTrialClimbNext") == 1 and "BattleTrialAgain" not in names
    last_result = won.copy()
    last_result[1187:1235, 376:531] = 0
    inputs, names = run("BattleTrialClimb", [trial, won, following, last_result, back], True, override=climb)
    assert names.count("BattleTrialClimbStart") == names.count("BattleTrialStars") == 2
    assert len(inputs) == 4 and inputs[-1] == (687, 1214)
    inputs, names = run("BattleTrialClimb", [prepare, end, back], True, override=climb)
    assert inputs == [(354, 1213), (687, 1214)] and "BattleTrialAgain" not in names
    invalid_cost = following.copy()
    invalid_cost[1201:1221, 380:430] = 0
    expedition = read_frame(EVIDENCE / "explore-20261227/27-expedition-final-frames/009-ExpeditionReady.png")
    # 集结之塔同样是五人、三颗橙星和 0 体力，试炼与通用出击均须拒绝。
    tower = [read_frame(next(refresh.glob(f"{n}-*.png"))) for n in (72, 79, 84, 85, 86)]
    for seen in tower:
        inputs, names = run("CheckHomepage_Template", [seen, back], True)
        assert inputs == [(687, 1214)] and names[-1] == "AtHomepage_Template"
    for seen in tower[-2:]:
        inputs, _ = run("BattleSingle", [seen], False)
        assert not inputs
        changed = seen.copy()
        changed[128:164, :85] = fire_ready[128:164, :85]
        inputs, _ = run("BattleTrialClimb", [changed], False, override=climb)
        assert not inputs
    for invalid in (invalid_cost, normal, dual["Workshop"], dual["Gym"], expedition, *tower[-2:]):
        inputs, _ = run("BattleTrialClimb", [invalid], False, override=climb)
        assert not inputs
        inputs, names = run("BattleTrialClimb", [trial, won, invalid], False, override=climb)
        assert len(inputs) == 2 and names.count("BattleTrialClimbStart") == 1


if __name__ == "__main__":
    replay()

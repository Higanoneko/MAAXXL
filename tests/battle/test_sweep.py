"""速通的完整点击记录和安全反例。实拍只读，离线控制器不会发现或连接设备。"""

from __future__ import annotations

import json
import subprocess
import sys

import jsonc
import pytest

from tools.measure.sweep import BASE, EVIDENCE, GYM, IMAGES, MATERIAL, PIPELINE, ROOT, WORKSHOP, measure, read, verify_icons


NODES = json.loads(PIPELINE.read_text(encoding="utf-8"))
PI = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
TASKS = {item["entry"]: item for item in PI["task"]}


def case(key, name):
    return next(x["pipeline_override"] for x in PI["option"][key]["cases"] if x["name"] == name)


def image(n):
    return read(next(EVIDENCE.glob(f"{n:02d}-*.png")))


@pytest.mark.evidence
def test_sweep_panel_and_multirun_counterexamples():
    verify_icons()
    rows = {i: measure(image(i), NODES) for i in [5, 6, 7, 9, 10, 12, 103]}
    for positive in [5, 9, 12, 103]:
        assert rows[positive]["SweepMinus"] > .98
        assert rows[positive]["SweepTen"] > .98
        assert rows[positive]["SweepConfirmFill"] > 6000
    for negative in [6, 7]:
        assert rows[negative]["SweepMinus"] < .92
        assert rows[negative]["SweepTen"] < .95
    assert rows[10]["SweepFinishFill"] > 6000


def test_sweep_default_and_opt_in_fight():
    assert PI["option"]["日常通关方式"]["default_case"] == "速通"
    route = "EnergyEnough_Daily_Event_Battle"
    assert case("日常通关方式", "速通")[route]["next"] == ["[JumpBack]FarmFirst", "SweepOpen", "FarmCheckSweep"]
    assert case("日常通关方式", "逐场战斗")[route]["next"] == ["[JumpBack]FarmFirst", "StartBattle_Daily_Event_Battle"]
    raw = json.loads((BASE / "pipeline/daily/daily_event_battle.json").read_text(encoding="utf-8"))
    assert raw[route]["next"] == ["[JumpBack]FarmFirst", "SweepOpen", "FarmCheckSweep"]
    assert TASKS["SweepFarmSelected"]["option"] == ["日常通关方式", "刷取限制"]
    assert TASKS["CheckHomepage_Daily_Event_Battle"]["option"] == ["日常通关方式", "刷取限制"]
    for entry in ("CheckHomepage_Auto_Event_Story", "CheckHomepage_Auto_Main_Story", "BattleTrialClimb"):
        assert "日常通关方式" not in TASKS[entry].get("option", [])
    for key, node in NODES.items():
        if key in {"SweepInspect", "MaterialWorkshopInspect", "MaterialGymInspect"}:
            assert node["action"]["param"]["custom_action"] == "Flow.WaitStable"
            assert node["recognition"]["type"] == "And"
        elif "action" in node:
            assert node["action"] == {"type": "Click", "param": {"target_method": "Center"}}, key
            assert node["recognition"]["type"] == "And" and node.get("max_hit", 0) <= 3
            assert "on_error" not in node
    assert NODES["SweepInspect"]["next"] == ["GemDialog", "FarmNoPass", "BatchSelect", "SweepCancel"]


def test_ordinary_sweep_only_accepts_the_exact_two_deductions():
    from battle.material import verified_standard_cost

    assert verified_standard_cost(["10", "0", "1", "0"])
    assert verified_standard_cost(["11", "1", "6,474", "6,473"])
    assert verified_standard_cost(["120", "110", "1,000", "999"])
    for values in (["10", "0", "1"], ["11", "1", "0", "0"], ["20", "10", "3", "1"],
                   ["11", "0", "2", "1"], ["11", "11", "2", "1"], ["011", "1", "2", "1"],
                   ["11", "1", "6,474", "6,47"], ["10", "0", "1", "0", "1", "0"]):
        assert not verified_standard_cost(values)


def test_material_checks_exact_costs_and_class_specific_entry_tickets():
    from battle.material import remaining_matches, verified_cost

    assert remaining_matches(None, "2", 0)
    for initial in range(1, 4):
        for spent in range(4):
            for seen in ("0", "1", "2", "3", "4", "01", "?", ""):
                expected = initial - spent > 0 and seen == str(initial - spent)
                assert remaining_matches(initial, seen, spent) is expected
    assert not remaining_matches(None, "2", 1)

    rows = ["132", "112", "6,474", "6,473", "3", "2"]
    assert verified_cost(rows) and verified_cost(["20", "0", "1", "0", "1", "0"])
    assert not verified_cost([*rows[:4], "4", "3"])
    for i, text in enumerate(rows):
        for value in ("", "?", "-1", "0" + text, "1,23", "1.0", str(int(text.replace(",", "")) + 1)):
            assert not verified_cost([*rows[:i], value, *rows[i+1:]])
    assert not verified_cost(rows[:-1])


@pytest.mark.evidence
def test_live_material_tickets_match_only_their_own_class():
    for file, kind, other in ((WORKSHOP, "Workshop", "Gym"), (GYM, "Gym", "Workshop")):
        values = measure(read(file), NODES)
        for suffix in ("Icon", "IconAfter"):
            assert values["Material" + kind + suffix] > .99
            assert values["Material" + other + suffix] < .3


@pytest.mark.evidence
@pytest.mark.parametrize("group", ["material", "standard"])
def test_sweep_native_replay(group):
    # 分开执行三列与两列场景，避免一次进程积累整组截图及识别详情。
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", __name__, group],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=285,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def replay(group="all"):
    sys.path.insert(0, str(ROOT / "tools"))
    sys.path.insert(0, str(ROOT / "agent"))
    from tools.measure.startup import bind
    from probe_pipeline import DEFAULT_RESOURCE, load_bundle, read_frame, Tasker, LoggingLevelEnum

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    frames = {i: image(i) for i in (2, 4, 5, 6, 7, 9, 10, 11, 12, 35, 50, 55, 56, 103, 104)}
    nav = EVIDENCE.parent / "navigation-20261226"
    frames[70] = read_frame(nav / "11-prepare.png")
    frames[71] = read_frame(nav / "14-three-star.png")
    frames[72] = frames[71].copy()
    frames[72][904:944, 534:574] = 0
    frames[73] = read_frame(EVIDENCE.parent / "assistant-20261226/25-workshop-prepare.png")
    frames[74] = read_frame(EVIDENCE.parent / "assistant-20261226/30-gym-prepare.png")
    from custom import register_all
    resource = load_bundle(DEFAULT_RESOURCE)
    register_all(resource)
    from tests.native_agent import keep_sweep_timeouts, shorten_static_waits
    shorten_static_waits(resource)
    controller, tasker = bind(resource, [frames[4]])
    gates = [name for name in resource.node_list if name.startswith((
        "Sweep", "Batch", "Farm", "Material", "BattleGym", "BattleWorkshop", "BattleMaterial",
        "EnergyEnough_Daily_Event_Battle", "CheckHomepage_Template", "BattleDailyThreeStars",
        "CheckBattleFinish_Daily_Event_Battle"))]

    def run(seq, points, *, entry="SweepFarmSelected", limit=1, patch=None, success=True):
        controller.inputs.clear()
        controller.frame = frames[seq[0]]
        controller.frames = iter(frames[i] for i in seq[1:])
        overrides = {key: {"timeout": 1350, "rate_limit": 50, "post_wait_freezes": 0,
                           "pre_wait_freezes": 0} for key in gates}
        keep_sweep_timeouts(overrides)
        # 静态帧在按键后同步切换。两轮超时复核由双进程转场用例单独覆盖。
        overrides["FlowRetryFirst"] = {"enabled": False}
        from pi_input import input_patch
        budget = input_patch(PI["option"]["手填刷取场数"], {"runs": str(limit)}) if limit else {}
        for changes in (budget, patch or {}):
            for key, fields in changes.items():
                overrides.setdefault(key, {}).update(fields)
        result = tasker.post_task(entry, overrides).wait().get()
        names = [n.name for n in result.nodes]
        trace = (seq, names, controller.inputs)
        assert result.status.succeeded == success, trace
        assert len(controller.inputs) == len(points), trace
        for (act, x, y), (ex, ey) in zip(controller.inputs, points):
            assert act == "click" and abs(x - ex) <= 7 and abs(y - ey) <= 6, trace
        if success:
            assert names[-1] == "AtHomepage_Template", trace
        return names

    quick, accept, done, cancel, home = (267, 1211), (460, 799), (360, 979), (260, 799), (687, 1214)
    single = [quick, accept, done]
    from tools.measure.sweep import exhausted_panels
    if group != "standard":
        # 面板是两种素材的真图。领取层借用活动速通样本，只验证共用判据和单次上限。
        for slot, kind, switch, path, ready in (
            (90, "Workshop", "工坊出击", WORKSHOP, "23-workshop"),
            (91, "Gym", "健身出击", GYM, "26-gym"),
        ):
            frames[slot] = read(path)
            frames[slot+2] = read(MATERIAL / f"{ready}.png")
        for n, kind, switch in ((90, "Workshop", "工坊出击"), (91, "Gym", "健身出击")):
            prep = n + 2
            entry = "Battle" + kind + "Ready"
            patch = case("日常通关方式", "速通")
            names = run([prep, n, 10, prep, 2], [*single, home], entry=entry, patch=patch)
            assert names.count("Material" + kind + "Confirm") == names.count("MaterialSweepComplete") == 1
            assert "SweepRepeat" not in names
            wrong = 91 if n == 90 else 90
            run([prep, wrong, prep, 2], [quick, cancel, home], entry=entry, patch=patch)
            frames[94] = frames[n].copy()
            frames[94][586:621, 481:545] = frames[n][496:531, 481:545]
            run([prep, 94, prep, 2], [quick, cancel, home], entry=entry, patch=patch)
            run([prep, n, n], [quick, accept], entry=entry, patch=patch, success=False)

        # 内存拼接 3→2→1→0，每个窗口只提供一场。多场窗口另见 test_sweep_batch。
        # 余票来自界面，循环上限来自 PI。1/1 窗口不能再次点最大。
        frames[109] = frames[90].copy()
        frames[109][658:738, 140:608] = frames[103][658:738, 140:608]
        numbers = [read(next(EVIDENCE.glob(f"{i:02d}-*.png"))) for i in (87, 21, 82)]
        one_to_zero = read(next(EVIDENCE.glob("55-*.png")))
        for count, prep_id, panel_id in ((2, 110, 111), (1, 112, 113)):
            prep, panel = frames[92].copy(), frames[90].copy()
            for target in (prep, panel):
                x = 627 if count == 1 else 476
                target[87:121, 476:512] = numbers[count][87:121, x:x+36]
            before = (frames[90][586:621, 481:545] if count == 2
                      else one_to_zero[500:535, 385:449])
            y = 500 if count == 2 else 591
            panel[496:531, 481:545] = before
            panel[586:621, 481:545] = one_to_zero[y:y+35, 385:449]
            panel[658:738, 140:608] = frames[103][658:738, 140:608]
            frames[prep_id], frames[panel_id] = prep, panel
        frames[114] = read(next(EVIDENCE.glob("82-*.png")))
        richer = {**case("日常通关方式", "速通"), "FarmReserve": {"max_hit": 3}}
        for count in (1, 2, 3):
            seq = [92, 109, 10, 110, 111, 10, 112, 113, 10, 114][:3*count+1]
            patch = {**richer, "FarmReserve": {"max_hit": count}}
            names = run(seq + [2], single * count + [home], entry="BattleWorkshopReady", patch=patch)
            assert names.count("MaterialWorkshopConfirm") == names.count("MaterialSweepComplete") == count
            assert names.count("FarmReserve") == count
        for prep, wrong in ((92, 92), (110, 92)):
            # 上一场体力票数未减、甚至上升，不能再次打开速通。
            first_panel = 109 if prep == 92 else 111
            run([prep, first_panel, 10, wrong], single, entry="BattleWorkshopReady", patch=richer, success=False)
        run([92, 111, 92, 2], [quick, cancel, home], entry="BattleWorkshopReady", patch=richer)
        # 工坊、健身都要区别速通票与入场券，最后一张速通票用完后仍需重新读取入场券余额。
        start = (500, 1200)
        for prep, pane, kind in ((92, 90, "Workshop"), (93, 91, "Gym")):
            frames[120], frames[121] = exhausted_panels(frames[pane], material=True)
            entry = "Battle" + kind + "Ready"
            names = run([prep, 121, prep, 71, 2], [quick, cancel, start, home], entry=entry)
            assert "FarmMaterialNoPass" in names and "Material" + kind + "Confirm" not in names
            assert names.count("Battle" + kind + "Start") == names.count("FarmReserve") == 1
            # 已无速通票时，若关卡剩余挑战也变为红色，只能退出。健身用实拍，工坊只替换次数数字。
            empty = read(EVIDENCE.parent / "routines-20261228/61-gym-close-frames/002-BattleGymShortage.png")
            frames[124] = frames[prep].copy() if kind == "Workshop" else empty
            if kind == "Workshop":
                frames[124][1209:1234, 495:527] = empty[1209:1234, 495:527]
            names = run([prep, 121, 124, 2], [quick, cancel, home], entry=entry)
            assert "BattleMaterialStartNoAttempts" in names and "Battle"+kind+"Start" not in names
            frames[122] = frames[prep].copy()
            frames[122][87:121, 476:512] = frames[110][87:121, 476:512]
            names = run([prep, 120, 10, 122, 71, 2], [*single, start, home], entry=entry, limit=2)
            assert names.count("FarmMaterialLast") == names.count("Battle"+kind+"SweepOpen") == 1
            assert names.count("Battle"+kind+"Start") == 1 and names.count("FarmReserve") == 2
            names = run([prep, 120, 10, 122, 2], [*single, home], entry=entry, limit=1)
            assert names.count("FarmReserve") == 1 and "Battle"+kind+"Start" not in names
            frames[123] = frames[121].copy()
            frames[123][745:765, 410:430] = read(IMAGES / "daily/market_currency_diamond.png")
            names = run([prep, 123, prep, 2], [quick, (199, 799), home], entry=entry)
            assert "GemDialog" in names and "FarmMaterialNoPass" not in names
    if group == "material":
        return
    start = (483, 1211)
    frames[120], frames[121] = exhausted_panels(frames[9])
    names = run([4, 120, 10, 4, 71, 2], [*single, start, home], limit=2)
    assert "FarmLastPass" in names and names.count("FarmReserve") == 2
    names = run([4, 121, 4, 71, 2], [quick, cancel, start, home], limit=1)
    assert "FarmNoPass" in names and names.count("FarmReserve") == 1
    for count in (1, 2, 5, 10):
        names = run([4] + [103, 10, 11] * count + [2], single * count + [home], limit=count)
        assert names.count("FarmReserve") == count and names.count("SweepComplete") == count
        assert not any(n.startswith("StartBattle") for n in names)
    run([70, 12, 10, 70, 2], [*single, home])
    # 可用次数只有一次时滑块在最右端。实机仅识别后取消，提交动作只在内存中模拟。
    run([4, 103, 10, 11, 2], [*single, home])
    # 104 在取消后立即截取，面板仍在退场，不能把暗色准备页当作下一次可点击状态。
    run([104], [], success=False)
    run([4, 103, 10, 11, 5, 10, 11, 2], [*single, *single, home], limit=2,
        entry="EnergyEnough_Daily_Event_Battle")
    for wrong_count in (6, 7):
        frames[79] = frames[wrong_count].copy()
        frames[79][741:772, 410:510] = frames[9][741:772, 410:510]
        names = run([4, 79, 4, 2], [quick, cancel, home])
        assert "SweepConfirm" not in names
    for other in (35, 50, 55, 56):
        run([4, other], [quick], success=False)
    for other in (2, 73, 74):
        run([other], [], success=False)
    run([4, 9, 9], [quick, accept], success=False)
    run([4, 9, 10, 10], single + [done, done], success=False)
    run([4, 103, 10, 11, 12, 35], [*single, quick, accept], limit=2, success=False)
    for x, y, w, h in [(190, 1186, 32, 48), (313, 1186, 32, 48), (205, 1190, 125, 43)]:
        frames[80] = frames[4].copy()
        frames[80][y:y + h, x:x + w] = 0
        run([80], [], success=False)
    for x, y, w, h in [(386, 664, 46, 27), (237, 499, 107, 32), (422, 497, 117, 37),
                        (433, 742, 63, 30), (382, 775, 155, 45)]:
        frames[80] = frames[9].copy()
        frames[80][y:y + h, x:x + w] = 0
        run([4, 80, 4, 2], [quick, cancel, home])
    # 同一张旧图的上行替换扣减后金额，余额没减少时必须取消。
    for x in (220, 420):
        frames[80] = frames[9].copy()
        frames[80][584:626, x:x+125] = frames[9][493:535, x:x+125]
        names = run([4, 80, 4, 2], [quick, cancel, home])
        assert "SweepConfirm" not in names
    frames[80] = frames[9].copy()
    frames[80][745:765, 410:430] = read(IMAGES / "daily/market_currency_diamond.png")
    names = run([4, 80, 4, 2], [quick, (199, 799), home])
    assert "GemDialog" in names
    manual = case("日常通关方式", "逐场战斗")
    run([70, 71, 2], [(483, 1211), home], patch=manual)
    run([70, 72], [(483, 1211)], patch=manual, limit=2, success=False)


if __name__ == "__main__":
    replay(sys.argv[1] if len(sys.argv) == 2 else "all")

"""已通关主线复刷。设备证据、配置、计次、星数和拒绝路径。"""

import pytest
import json
import subprocess
import sys

import jsonc

from tools.measure.story_daily import EVIDENCE, ROOT, STORY, crop, observations, read, templates

BASE = ROOT / "assets/resource/base/pipeline/battle"
NODES = json.loads((BASE / "story_daily.json").read_text(encoding="utf-8"))
PI = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
TASKS = {task["entry"]: task for task in PI["task"]}


def selected(name, case):
    return next(c["pipeline_override"] for c in PI["option"][name]["cases"] if c["name"] == case)


def test_story_farming_is_independent_with_shared_budget():
    assert PI["option"]["刷取限制"]["default_case"] == "当前体力上限"
    assert PI["option"]["日常通关方式"]["default_case"] == "速通"
    task = TASKS["StoryFarm"]
    assert not task["default_check"] and {"主线难度", "日常通关方式", "刷取限制"} <= set(task["option"])
    assert all(item["name"] != task["name"] for group in PI["preset"] for item in group["task"])
    assert PI["option"]["主线难度"]["default_case"] == "普通"
    assert NODES["StoryFarm"]["next"] == ["[JumpBack]TaskStartHome", "StoryFarmNormal"]
    for mode, value in (("Normal", "普通"), ("Hard", "困难")):
        assert "StoryFarm" + mode not in TASKS
        guard = ["GemDialog"] if mode == "Hard" else []
        assert selected("主线难度", value)["StoryFarm"]["next"] == [*guard, "[JumpBack]TaskStartHome", "StoryFarm" + mode]
        p = "Story" + mode
        assert NODES[p + "Ready"]["next"][-1] == p+"Mode"
        for suffix, option in (("Start", "逐场战斗"), ("SweepOpen", "速通")):
            assert NODES[p + suffix].get("enabled", True)
            assert selected("日常通关方式", option)[p+"Mode"]["next"][0] == "[JumpBack]FarmFirst"
    assert NODES["StoryHardConfirm"]["enabled"] and NODES["StoryHardConfirm"]["max_hit"] == 3
    assert NODES["StoryHardInspect"]["next"] == ["GemDialog", "FarmMaterialNoPass",
                                                  "BatchSelect", "MaterialSweepCancel"]
    assert "StoryPotion" not in json.dumps(NODES)
    assert "BattleRefillStop" in NODES["StoryHardSweepOpen"]["next"]
    assert NODES["StoryFarmResult"]["next"] == [
        "BattleZeroStars", "BattleOneStar", "BattleTwoStars", "StoryFarmThreeStars"]


@pytest.mark.evidence
def test_templates_can_be_rebuilt_and_one_missing_star_is_rejected():
    templates()
    for source, mode in ((16, "normal"), (11, "hard")):
        original = read(source)
        top = observations(original, mode)[0]
        assert min(top["stars"]) >= 145
        x, y = top["xy"]
        for i in range(3):
            changed = original.copy()
            crop(changed, (x + 239 + 29*i, y + 5, 28, 31))[:] = 0
            assert observations(changed, mode)[0]["stars"][i] < 145


@pytest.mark.evidence
def test_story_native_replay():
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", __name__], cwd=ROOT,
        capture_output=True, encoding="utf-8", errors="replace", timeout=195,
    )
    assert not result.returncode, result.stdout + result.stderr


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from device import DEFAULT_RESOURCE, Tasker, load_bundle, register_agent_customs
    from tools.node_reports import battle_summary, sweep_summary
    from tools.measure.startup import LoginSlides, bind
    from probe_pipeline import read_frame

    def swipe(self, x1, y1, x2, y2, duration):
        self.inputs.append(["swipe", x1, y1, x2, y2])
        self.frame = next(self.frames, self.frame)
        return True

    LoginSlides.swipe = swipe
    Tasker.set_stdout_level(0)
    Tasker.set_log_dir(str(ROOT / "debug/story-replay"))
    resource = load_bundle(DEFAULT_RESOURCE)
    register_agent_customs(resource)
    home, normal, hard = read(0), read(17), read(12)
    from tests.native_agent import keep_sweep_timeouts, shorten_static_waits
    shorten_static_waits(resource)
    controller, tasker = bind(resource, [home])
    won = read("n14")
    receipt = read_frame(next((EVIDENCE / "daily-20261227").glob("10-*.png")))
    first = read_frame(next((STORY / "24-normal-preview-frames").glob("*-StoryNormalScroll.png")))
    zero = read_frame(EVIDENCE / "challenge-20261227/08-forest-zero.png")
    two = read_frame(EVIDENCE / "challenge-20261227/33-forest-88-result.png")
    one = two.copy()
    one[904:944, 492:574] = zero[904:944, 492:574]
    gates = set(NODES) | set(json.loads((BASE / "sweep.json").read_text(encoding="utf-8")))

    def run(entry, pictures, count=0, manual=False, success=True, difficulty="普通"):
        controller.inputs.clear()
        controller.frame = pictures[0]
        controller.frames = iter(pictures[1:])
        changes = {k: {"timeout": 1050, "rate_limit": 45, "post_wait_freezes": 0} for k in gates}
        keep_sweep_timeouts(changes)
        changes["FlowRetryFirst"] = {"enabled": False}
        # 仅在选关定位测试中截断出击。公开入口有效默认值仍为刷到体力不足。
        if count:
            from pi_input import input_patch
            changes.update(input_patch(PI["option"]["手填刷取场数"], {"runs": str(count)}))
        else:
            for mode in ("Normal", "Hard"):
                changes["Story"+mode+"Ready"]["next"] = []
        for options in (selected("主线难度", difficulty),
                        selected("日常通关方式", "逐场战斗" if manual else "速通")):
            for key, value in options.items():
                changes.setdefault(key, {}).update(value)
        task = tasker.post_task(entry, changes).wait().get()
        names = [n.name for n in task.nodes]
        detail = (entry, names, controller.inputs)
        assert task.status.succeeded == success, detail
        assert not any(n.startswith("StoryPotion") for n in names)
        return names, list(controller.inputs), battle_summary(entry, task.nodes), sweep_summary(task.nodes)

    # 主页、普通/困难切换、当前页直入以及普通章节首屏只有剧情。
    for mode, sequence in [
        ("Normal", [home, read(8), read(9), first, read(22), normal]),
        ("Normal", [home, read(8), read(10), read(9), read(16), normal]),
        ("Hard", [home, read(8), read(9), read(10), read(11), hard]),
        ("Hard", [home, read(8), read(10), read(11), hard]),
    ]:
        names, inputs, report, sweep = run("StoryFarm", sequence, difficulty="普通" if mode == "Normal" else "困难")
        assert names[0] == "StoryFarm" and names.index("TaskStartHome") < names.index("StoryFarm" + mode)
        assert names[-1] == "Story" + mode + "Ready" and not report["start_clicks"] and not sweep
        assert len(inputs) == len(sequence) - 1
    for count in (1, 2, 3):
        names, inputs, _, sweep = run("StoryNormalReady", [normal] + [read(18), receipt, normal] * count + [home], count)
        assert names[-1] == "AtHomepage_Template"
        assert sweep == {"confirm_clicks": count, "results": count, "batches": [1]*count,
                         "submitted_runs": count, "completed_runs": count}
        assert len(inputs) == 3*count + 1 and names.count("FarmReserve") == count
        names, inputs, report, _ = run("StoryNormalReady", [normal, won] * count + [home], count, True)
        assert len(inputs) == 2*count and names[-1] == "AtHomepage_Template"
        assert report["start_clicks"] == report["three_star_results"] == count
        assert names.count("StoryNormalReplay") == count - 1
    # 速通切换到逐场后，再战应当直接回到战斗，不能再次打开速通或重复占用场次。
    from tools.measure.sweep import exhausted_panels
    last, empty = exhausted_panels(read(18))
    for first, following, gate, spent in (
        (last, [receipt], "FarmLastPass", 1),
        (empty, [], "FarmNoPass", 0),
    ):
        seq = [normal, first, *following, normal, won, normal, won, home]
        names, clicks, report, _ = run("StoryNormalReady", seq, 2 + spent)
        assert names.count(gate) == names.count("StoryNormalSweepOpen") == 1
        assert names.count("StoryNormalStart") == 2 and report["three_star_results"] == 2
        assert names.count("FarmReserve") == 2 + spent and len(clicks) == len(seq) - 1
    for stars, result in enumerate((zero, one, two)):
        _, inputs, report, _ = run("StoryNormalReady", [normal, result], 3, True)
        assert len(inputs) == 1 and report["last_stars"] == stars
    for manual in (False, True):
        _, inputs, report, sweep = run("StoryHardReady", [hard, home], 3, manual)
        assert len(inputs) == 1 and not sweep and report["skip_reason"] == "insufficient_energy"
    for entry, wrong in (("StoryNormalReady", hard), ("StoryHardReady", normal)):
        assert not run(entry, [wrong], 3, success=False)[1]
    # 困难准备页和真实三列费用。只在内存里用公共结果帧推进，设备上没有确认消费。
    funded = read("57-hard-sweep-preview-frames/011-StoryHardReady")
    panel = read(57)
    names, inputs, _, sweep = run("StoryHardReady", [funded, panel, receipt, hard, home], 1)
    assert names[-1] == "AtHomepage_Template" and sweep == {"confirm_clicks": 1, "results": 1, "batches": [1],
                                                       "submitted_runs": 1, "completed_runs": 1}
    assert len(inputs) == 4 and names.count("StoryHardConfirm") == 1 and inputs[1][1:] == [460, 799]
    names, inputs, report, _ = run("StoryHardReady", [funded, won, home], 1, True)
    assert len(inputs) == 2 and report["start_clicks"] == report["three_star_results"] == 1
    last_hard, empty_hard = exhausted_panels(panel, material=True)
    names, clicks, report, _ = run("StoryHardReady", [funded, empty_hard, funded, won, home], 1)
    assert names.count("FarmMaterialNoPass") == names.count("StoryHardStart") == 1
    assert "StoryHardConfirm" not in names and report["start_clicks"] == 1
    names, _, _, _ = run("StoryHardReady", [funded, last_hard, receipt, hard, home], 2)
    assert names.count("FarmMaterialLast") == names.count("StoryHardConfirm") == 1
    assert "StoryHardStart" not in names and names.count("FarmReserve") == 1
    # 取消零券弹窗和消耗最后一张速通票后都必须重读挑战次数，不能因体力充足转逐场。
    no_attempts = read_frame(EVIDENCE / "routines-20261228/59-hard-red-frames/016-StoryHardShortage.png")
    for pane, results, gate in ((empty_hard, [], "FarmMaterialNoPass"),
                                (last_hard, [receipt], "FarmMaterialLast")):
        names, inputs, report, _ = run("StoryHardReady", [funded, pane, *results, no_attempts, home], 3)
        assert names.count(gate) == names.count("BattleMaterialStartNoAttempts") == 1
        assert report["skip_reason"] == "attempts_exhausted" and report["start_clicks"] == 0
        assert "StoryHardStart" not in names and len(inputs) == 3 + len(results)
    # 重返准备页仍是三次，或者手打后次数未减少，拒绝第二次提交。
    for manual, frames in ((False, [funded, panel, receipt, funded]), (True, [funded, won, funded])):
        names, inputs, _, _ = run("StoryHardReady", frames, 3, manual, success=False)
        assert len(inputs) == (2 if manual else 3)
        assert names.count("StoryHardStart" if manual else "StoryHardConfirm") == 1
    # 两种错误的票、遮挡费用、错误类型和虹石都要退出，不准自动改用逐场战斗。
    for wrong in (read_frame(EVIDENCE / "refresh-20261227/24-workshop-sweep.png"),
                  read_frame(EVIDENCE / "refresh-20261227/27-gym-sweep.png")):
        names, clicks, _, summary = run("StoryHardReady", [funded, wrong, funded, home], 1)
        assert "MaterialSweepCancel" in names and len(clicks) == 3 and not summary
    for x, y, w, h in ((444, 495, 36, 36), (444, 586, 36, 36), (230, 584, 51, 42), (508, 583, 37, 41)):
        obscured = panel.copy()
        obscured[y:y+h, x:x+w] = 0
        names, clicks, _, summary = run("StoryHardReady", [funded, obscured, funded, home], 1)
        assert "MaterialSweepCancel" in names and len(clicks) == 3 and not summary
    import cv2
    gem = panel.copy()
    gem[745:765, 410:430] = cv2.imread(str(ROOT / "assets/resource/base/image/daily/market_currency_diamond.png"))
    names, clicks, _, summary = run("StoryHardReady", [funded, gem, funded, home], 1)
    assert "GemDialog" in names and not summary and len(clicks) == 3
    failed = run("StoryNormalReady", [normal, read(18), read(18)], 3, success=False)
    assert len(failed[1]) == 2 and failed[3] == {"confirm_clicks": 1, "results": 0, "batches": [1],
                                                  "submitted_runs": 1, "completed_runs": 0}


if __name__ == "__main__":
    replay()

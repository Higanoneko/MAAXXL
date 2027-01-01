"""用真实 MaaFW 和内存截图回放。控制器只记录点击，不连接 ADB。"""

from __future__ import annotations

import pytest
import json
import subprocess
import sys

from tests import ROOT
from tools.pipeline_nodes import load_pipeline, read_json


P = ROOT / "assets/resource/base/pipeline"
EVIDENCE = ROOT / "DevDocs/evidence/navigation-20261226"
TRIAL = EVIDENCE.parent / "assistant-20261226"
CHALLENGE = EVIDENCE.parent / "challenge-20261227"
STOPS = {
    "BattleZeroStars": ("08-forest-zero", 0),
    "BattleTwoStars": ("33-forest-88-result", 2),
}
NODES = load_pipeline(P / "battle", P / "daily/daily_event_battle.json", ROOT / "tests/fixtures/battle/pipeline")
ROUTES = {
    "StartBattleCheckIfAtBattleLevel_Auto_Battle_Only": "NextLevel_Auto_Battle_Only",
    "StartBattle_Auto_Main_Story": "NextLevel_Auto_Main_Story",
    "StartBattle_Auto_Event_Story": "NextLevel_Auto_Event_Story",
    "StartBattle_Daily_Event_Battle": "Daily_Event_Battle_Repeat",
}


def result_after(start):
    return next(key for key in NODES[start]["next"] if key.startswith("CheckBattleFinish_"))


def test_progression_and_farming_have_separate_limits():
    interface = read_json(ROOT / "assets/interface.json")
    tasks = {item["entry"]: item for item in interface["task"]}
    for entry in ("CheckIfAtBattleLevel_Auto_Battle_Only", "CheckHomepage_Auto_Main_Story",
                  "CheckHomepage_Auto_Event_Story"):
        assert not tasks[entry]["default_check"]
        assert tasks[entry]["option"] == ["是否使用体力药剂推关"]
    for entry in ("SweepFarmSelected", "CheckHomepage_Daily_Event_Battle"):
        assert tasks[entry]["option"] == ["日常通关方式", "刷取限制"]
    assert interface["option"]["刷取限制"]["default_case"] == "当前体力上限"
    assert interface["option"]["手填刷取场数"]["pipeline_override"] == {"FarmReserve": {"max_hit": "{runs}"}}
    for name in [*ROUTES, *ROUTES.values()]:
        assert "max_hit" not in NODES[name]


def test_no_unconditional_or_inverse_battle_inputs():
    for name, node in NODES.items():
        if "action" in node:
            assert not node.get("inverse"), name
            if node["action"]["type"] == "Custom":
                assert node["action"]["param"]["custom_action"] in (
                    "Story.Route", "Expedition.Record", "Battle.SweepRoute", "Flow.WaitStable")
                if name != "StoryTargetMissing":
                    assert node["recognition"]["type"] in ("And", "Custom")
                continue
            assert node["recognition"]["type"] not in {"DirectHit", "ColorMatch"}, name
            if name.startswith("StoryTarget") and name.endswith(("Higher", "Lower")):
                assert node["action"]["type"] == "Swipe" and node["recognition"]["type"] == "Custom"
            elif name == "BatchSlide":
                assert node["recognition"]["param"]["all_of"] == ["BatchDialog", "BatchKnob"]
                assert node["action"]["type"] == "Swipe" and "BatchAdjust" in node["next"]
            elif name == "StoryNormalScroll":
                assert node["recognition"]["type"] == "And"
                assert node["recognition"]["param"]["all_of"] == ["StoryNormalList"]
                assert node["max_hit"] == 1 and node["next"] == ["StoryNormalAfterScroll"]
                assert node["action"] == {"type": "Swipe", "param": {
                    "begin": [369, 931, 1, 1], "end": [369, 545, 1, 1], "duration": 660}}
            else:
                assert node["action"]["type"] == ("Swipe" if name == "SwipeToFind" else "Click"), name
            assert node.get("next"), name
        assert name not in node.get("on_error", []), name
    for start, after in ROUTES.items():
        expected = "BattlePrepare" if after == "NextLevel_Auto_Battle_Only" else "BattleStandardPrepare"
        if start == "StartBattle_Auto_Main_Story":
            expected = "StoryNormalPrepared"
            assert NODES[expected]["recognition"]["param"]["all_of"] == [
                "BattleStandardPrepare", "BattleLevelArrow", "AdventureEventTen"
            ]
        if start == "StartBattle_Auto_Event_Story":
            expected = "AdventureEventReady"
            assert NODES[expected]["recognition"]["param"]["all_of"] == [
                "BattleStandardPrepare", "AdventureEventTen", "BattleEventHeader"
            ]
        assert NODES[start]["recognition"]["param"]["all_of"] == [expected]
        assert "on_error" not in NODES[start]
        result, *story = [k for k in NODES[start]["next"] if k not in ("BattleRefillStop", "GemDialog")]
        if start in {"StartBattle_Auto_Main_Story", "StartBattle_Auto_Event_Story",
                     "StartBattleCheckIfAtBattleLevel_Auto_Battle_Only"}:
            assert story == ["StoryBattleSkip", "StoryBattlePrompt"]
            assert NODES[start]["anchor"] == {"StoryBattleResult": result}
            assert NODES["StoryBattleSkip"]["next"] == ["[Anchor]StoryBattleResult", "StoryBattlePrompt"]
            assert NODES["StoryBattleSkipConfirm"]["next"] == ["[Anchor]StoryBattleResult", "StoryBattleSkip"]
            for guard, click in (("StoryMainPrompt", "SkipStoryConfirm"),
                                 ("StoryEventPrompt", "SkipEventStoryConfirm"),
                                 ("StoryBattlePrompt", "StoryBattleSkipConfirm")):
                assert NODES[guard]["recognition"]["param"]["all_of"] == ["StorySkipVerified", "StoryReadSummary"]
                assert NODES[guard]["next"] == [click]
                assert NODES[click]["recognition"]["param"]["all_of"] == ["StorySkipVerified"]
                assert [n for n, node in NODES.items() if click in node.get("next", [])] == [guard]
        else:
            assert not story
        assert NODES[result]["recognition"]["param"]["all_of"] == ["BattleResultPanel"]
        assert "on_error" not in NODES[result]
        *stops, victory = NODES[result]["next"]
        assert stops == ["BattleZeroStars", "BattleOneStar", "BattleTwoStars"]
        for stop in stops:
            assert not NODES[stop].get("next") and "action" not in NODES[stop]
        assert NODES[victory]["recognition"]["param"]["all_of"] == ["BattleThreeStars"]
        if after == "Daily_Event_Battle_Repeat":
            assert NODES[victory]["next"] == ["FarmReserve", "BattleDailyEnd"]
            assert NODES[victory]["anchor"]["FarmStep"] == "FarmSelectedAgain"
            assert NODES["FarmSelectedAgain"]["next"] == [after]
            assert NODES["FarmSelectedAgain"]["on_error"] == ["BattleDailyEnd"]
        else:
            assert NODES[victory]["next"] == [after]
        gate, = NODES[after]["recognition"]["param"]["all_of"]
        assert "BattleThreeStars" in NODES[gate]["recognition"]["param"]["all_of"]
        assert "max_hit" not in NODES[after]


@pytest.mark.evidence
def test_battle_replay_in_isolated_runtime():
    # MaaFW 的全局日志设置和设备回调放进子进程，避免干扰其他测试。
    result = subprocess.run(
        [sys.executable, "-m", __name__], cwd=ROOT,
        capture_output=True, encoding="utf-8", errors="replace", timeout=240,
    )
    assert result.returncode == 0, result.stderr + result.stdout


@pytest.mark.evidence
def test_battle_result_diagnosis():
    from tools.measure.battle import STAR_SLOTS, result_diagnosis

    samples = [EVIDENCE / f"{stem}.png" for stem in (
        "13-battle", "14-three-star", "27-event-result", "39-final-stars", "42-final-stars",
    )]
    samples.extend(TRIAL / f"{stem}.png" for stem in ("41-trial", "47-workshop-result", "49-gym-result"))
    samples += [CHALLENGE / f"{stem}.png" for stem in ("06-forest-status", "07-forest-failed", "08-forest-zero")]
    result = subprocess.run(
        [sys.executable, "-m", "tools.measure.battle", "--diagnose", *samples], cwd=ROOT,
        capture_output=True, encoding="utf-8", errors="replace", timeout=30, check=True,
    )
    battle, *victories, anim, defeat, final = map(json.loads, result.stdout.splitlines())
    assert anim["state"] == "not_result"
    for failure in (defeat, final):
        assert failure["state"] == "defeat"
        assert failure["confirmed_stars"] == failure["lit_slots_lower_bound"] == 0
        assert failure["hits"]["BattleZeroStars"] and not failure["hits"]["BattleThreeStars"]
    assert len(victories) == 7
    assert battle["state"] == "not_result"
    assert battle["confirmed_stars"] is None and battle["lit_slots_lower_bound"] is None
    for victory in victories:
        assert victory["state"] == "three_stars"
        assert victory["confirmed_stars"] == victory["lit_slots_lower_bound"] == 3
        assert not victory["hits"]["BattleZeroStars"]
        assert all(victory["hits"][k] for k in ("BattleResultPanel", "BattleResultStars", *STAR_SLOTS, "BattleThreeStars"))
        for values in victory["slot_measurements"].values():
            assert values["max_connected_pixels"] >= values["required_pixels"] == 220
        hits = {**victory["hits"], "BattleThreeStars": False}
        assert result_diagnosis({**hits, "BattleResultStars": False})["state"] == "unconfirmed_shape"
        assert result_diagnosis({**hits, STAR_SLOTS[1]: False})["state"] == "nonconsecutive_slots"
        for index in (2, 1, 0):
            hits[STAR_SLOTS[index]] = False
            report = result_diagnosis(hits)
            assert report["state"] == ("no_lit_slot", "left_lit", "left_middle_lit")[index]
            assert report["confirmed_stars"] is None
            assert report["lit_slots_lower_bound"] == (index or None)
        hits["BattleResultPanel"] = False
        hits[STAR_SLOTS[0]] = True
        assert result_diagnosis(hits)["lit_slots_lower_bound"] is None


@pytest.mark.evidence
def test_simulated_dim_slot_measurements(tmp_path):
    from PIL import Image

    # 只用模拟遮挡验证观测与停止条件，不将其作为实际成绩样本。
    source = EVIDENCE / "14-three-star.png"
    with Image.open(source) as original:
        frame = original.convert("RGB")
    frame.paste((0, 0, 0), (534, 904, 574, 944))
    frame.paste((255, 128, 40), (547, 914, 557, 924))
    masked = tmp_path / "partial.png"
    frame.save(masked)
    result = subprocess.run(
        [sys.executable, "-m", "tools.measure.battle", "--diagnose", masked], cwd=ROOT,
        capture_output=True, encoding="utf-8", errors="replace", timeout=30, check=True,
    )
    report = json.loads(result.stdout)
    assert report["state"] == "left_middle_lit"
    assert report["confirmed_stars"] is None
    assert report["slot_measurements"]["BattleStarRight"] == {"max_connected_pixels": 100, "required_pixels": 220}


@pytest.mark.evidence
def test_real_stop_diagnosis():
    evidence = [CHALLENGE / f"{stem}.png" for stem, _ in STOPS.values()]
    result = subprocess.run(
        [sys.executable, "-m", "tools.measure.battle", "--diagnose", *evidence], cwd=ROOT,
        capture_output=True, encoding="utf-8", errors="replace", timeout=30, check=True,
    )
    rows = list(map(json.loads, result.stdout.splitlines()))
    for (name, (_, stars)), row in zip(STOPS.items(), rows, strict=True):
        assert row["confirmed_stars"] == row["lit_slots_lower_bound"] == stars
        assert row["hits"][name] and not row["hits"]["BattleThreeStars"]
        assert sum(row["hits"][stop] for stop in STOPS) == 1


@pytest.mark.evidence
def test_new_marker_search_excludes_below_threshold_results():
    from tools.measure.battle import scan_new_markers

    samples = [
        EVIDENCE / "09-levels.png", EVIDENCE / "24-event-levels.png",
        TRIAL / "24-workshop-list.png", TRIAL / "29-fight.png", TRIAL / "38-trial-levels.png",
    ]
    for row in scan_new_markers(samples):
        assert row["checked"] == 1 and not row["candidates"]
        assert row["best_rejected"]["score"] < row["threshold"]
        assert row["best_rejected"]["image"] == row["path"]


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from probe_pipeline import (
        DEFAULT_RESOURCE, LoggingLevelEnum, OfflineController, Tasker, load_bundle, read_frame,
    )

    class Replay(OfflineController):
        def get_features(self):
            return 0  # 使用 click 回调，不把点击拆成 touch_down / touch_up。

        def click(self, x, y):
            self.clicks.append((x, y))
            self.frame = next(self.frames, self.frame)
            return True

        def swipe(self, x1, y1, x2, y2, duration):
            self.clicks.append((x1, y1, x2, y2, duration))
            self.frame = next(self.frames, self.frame)
            return True

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    from tests.native_agent import add_battle_replays, shorten_static_waits
    add_battle_replays(resource)
    shorten_static_waits(resource, register=True)
    controller = Replay()
    ready = read_frame(EVIDENCE / "11-prepare.png")
    won = read_frame(EVIDENCE / "14-three-star.png")
    event_ready = read_frame(EVIDENCE / "26-event-prepare.png")
    event_won = read_frame(EVIDENCE / "27-event-result.png")
    home = read_frame(EVIDENCE / "15-post-battle-home.png")
    controller.frame = ready
    tasker = Tasker()
    assert controller.post_connection().wait().succeeded and tasker.bind(resource, controller)

    # 只缩短战斗节点的轮询。保留生产分支、公共导航和 JumpBack。
    override = {name: {"timeout": 60, "rate_limit": 10} for name in NODES}
    interface = read_json(ROOT / "assets/interface.json")
    manual = next(c for c in interface["option"]["日常通关方式"]["cases"] if c["name"] == "逐场战斗")
    for name, fields in manual["pipeline_override"].items():
        override[name].update(fields)

    def run(entry, first, frames, expected, click_count, *, allow_two=False):
        controller.frame = first
        controller.frames = iter(frames)
        controller.clicks = []
        options = override.copy()
        if entry == "StartBattle_Daily_Event_Battle":
            # 从中间的出击节点开始，本次首场已经预留。
            options["FarmReserve"] = {**options["FarmReserve"], "max_hit": int(allow_two)}
        job = tasker.post_task(entry, options).wait()
        names = [node.name for node in job.get().nodes]
        assert job.succeeded == expected, (entry, controller.clicks, names)
        assert len(controller.clicks) == click_count, (entry, controller.clicks, names)
        if expected:
            assert names[-1] == "AtHomepage_Template", names
            assert names.count("NavGoHome") == 1, names
            if entry in ROUTES:
                result = result_after(entry)
                victory = NODES[result]["next"][-1]
                finish = NODES[victory].get("on_error", ["BattleDailyEnd"])[0]
                assert names.count(finish) == 1, names
            x, y = controller.clicks[-1]
            assert 640 <= x < 720 and 1174 <= y < 1250
        else:
            assert "CheckHomepage_Template" not in names, names
        if click_count:
            x, y = controller.clicks[0]
            assert 378 <= x < 533 and 1187 <= y < 1235  # 出击，避开速通
        if click_count >= 3:
            x, y = controller.clicks[1]
            left = 190 if entry == "StartBattle_Daily_Event_Battle" else 375
            assert left <= x < left + 155 and 1187 <= y < 1235
            assert controller.clicks[2] == controller.clicks[0]

    zero = read_frame(CHALLENGE / "08-forest-zero.png")
    score_frames = {k: read_frame(CHALLENGE / f"{source}.png") for k, (source, _) in STOPS.items()}
    # 只验证分量组合。整屏一星场景尚无实拍，不用合成图裁模板。
    one = score_frames["BattleTwoStars"].copy()
    one[904:944, 492:574] = zero[904:944, 492:574]
    score_frames["BattleOneStar"] = one
    for stop, frame in score_frames.items():
        for entry in ("BattleInspectResult", "BattleSingleResult", "BattleTrialResult",
                      *(result_after(start) for start in ROUTES)):
            controller.frame, controller.frames, controller.clicks = frame, iter([]), []
            result = tasker.post_task(entry, override).wait().get()
            assert result.status.succeeded and result.nodes[-1].name == stop, entry
            assert not controller.clicks
        for y, x, w, h in ((904, 450, 40, 40), (904, 492, 40, 40), (904, 534, 40, 40), (880, 0, 720, 12)):
            partial = frame.copy()
            partial[y:y+h, x:x+w] = 0
            run("BattleInspectResult", partial, [], False, 0)
    # 伙伴强化和下一关位置相同。即使霎时露出橙星，灰色横线也要拦住。
    conflict = zero.copy()
    conflict[901:945, 444:580] = won[901:945, 444:580]
    run("BattleInspectResult", conflict, [], False, 0)
    conflict[901:945, 444:580] = one[901:945, 444:580]
    run("BattleInspectResult", conflict, [], False, 0)
    run("BattleSingle", ready, [won, home], True, 2)
    run("BattleSingle", event_ready, [event_won, home], True, 2)
    for source in (ready, event_ready, read_frame(EVIDENCE / "41-selected-stage.png")):
        covered_cost = source.copy()
        covered_cost[1200:1223, 497:525] = 0
        run("BattleSingle", covered_cost, [], False, 0)
    for wrong_page in ["01-start", "03-free-panel", "10-levels-scroll", "14-three-star", "17-tasks-ready"]:
        run("BattleSingle", read_frame(EVIDENCE / f"{wrong_page}.png"), [], False, 0)
    for entry in ROUTES:
        first, end = (event_ready, event_won) if "Event" in entry else (ready, won)
        last = end.copy()
        last[1187:1235, 190:530] = 0
        run(entry, first, [last, home], True, 2)
        second = read_frame(EVIDENCE / ("39-final-stars.png" if "Event" in entry else "42-final-stars.png"))
        if entry != "StartBattle_Daily_Event_Battle":
            second[1187:1235, 376:531] = 0
        run(entry, first, [end, first, second, home], True, 4, allow_two=True)
        partial_second = second.copy()
        partial_second[904:944, 534:574] = 0
        run(entry, first, [end, first, partial_second], False, 3, allow_two=True)
        for filled in range(3):
            # 用同形状灰星模拟未点亮的星槽，不用假图推导生产参数。
            partial = end.copy()
            stars = partial[904:944, 450 + 42 * filled : 574]
            stars[:] = stars.mean(axis=2, keepdims=True)
            run(entry, first, [partial], False, 1, allow_two=True)
        missing = end.copy()
        missing[1187:1235, 190:530] = 0
        run(entry, first, [missing, home], True, 2, allow_two=True)
    run("BattleSingle", ready, [read_frame(EVIDENCE / "12-battle.png")], False, 1)
    run("BattleSingle", ready, [read_frame(EVIDENCE / "13-battle.png")], False, 1)
    covered = won.copy()
    covered[897:950, 584:637] = 0
    run("BattleSingle", ready, [covered], False, 1)

    # 不覆盖场次，连续推进，直到下一关按钮消失或结算异常。
    entry = "CheckIfAtBattleLevel_Auto_Battle_Only"
    action = "StartBattleCheckIfAtBattleLevel_Auto_Battle_Only"
    continuation = ROUTES[action]
    for limit in (5, 10):
        options = override
        for lose_at in (None, limit // 2 + 1):
            observed = lose_at or limit
            last = won.copy()
            last[1187:1235, 376:531] = 0
            if lose_at:
                last[904:944, 534:574] = 0
            controller.frame = ready
            controller.frames = iter([won, ready] * (observed - 1) + [last, home])
            controller.clicks = []
            outcome = tasker.post_task(entry, options).wait()
            names = [node.name for node in outcome.get().nodes]
            assert outcome.succeeded == (lose_at is None), (limit, lose_at, names)
            assert names.count(action) == observed and names.count(continuation) == observed - 1
            assert controller.clicks[:2 * observed - 1:2] == [(483, 1211)] * observed
            if lose_at:
                assert len(controller.clicks) == 2 * observed - 1
                assert "CheckHomepage_Template" not in names
            else:
                assert controller.clicks[-1] == (687, 1214)
                assert names[-1] == "AtHomepage_Template"

    # 仅从主页出发的三个入口可恢复已知页面。低星和战斗中均不得继续。
    missing_star = won.copy()
    missing_star[904:944, 534:574] = 0
    for suffix in ("Auto_Main_Story", "Auto_Event_Story", "Daily_Event_Battle"):
        entry = f"CheckHomepage_{suffix}"
        options = {**override, f"MainPage_{suffix}": {"next": []}}
        for frame, success in ((read_frame(EVIDENCE / "02-market.png"), True),
                               (read_frame(EVIDENCE / "13-battle.png"), False),
                               (missing_star, False)):
            controller.frame = frame
            controller.frames = iter([home])
            controller.clicks = []
            job = tasker.post_task(entry, options).wait()
            names = [node.name for node in job.get().nodes]
            assert job.succeeded == success, names
            if success:
                assert names[-2:] == ["AtHomepage_Template", f"MainPage_{suffix}"], names
                assert len(controller.clicks) == 1 and controller.clicks[0][0] < 87
            else:
                assert not controller.clicks, names

    # 选择普通难度，进入已完成的第 11 章。没有 NEW 时只收尾，不点任意已通关卡。
    controller.frame = read_frame(EVIDENCE / "06-battle-mode.png")
    controller.frames = iter(read_frame(EVIDENCE / f"{name}.png") for name in [
        "07-chapter", "08-chapter-normal", "09-levels", "15-post-battle-home",
    ])
    controller.clicks = []
    assert tasker.post_task("IntoStory", override).wait().succeeded, controller.clicks
    assert controller.clicks[:-1] == [(270, 514), (309, 1211), (377, 640)]
    assert 640 <= controller.clicks[-1][0] < 720

    # 只允许对包含挑战骷髅的活动列表做一次已采集的滑动，且不能误点书本或挑战。
    controller.frame = read_frame(EVIDENCE / "21-go.png")
    from tools.measure.event_list import LAST_STAGE
    controller.frames = iter(read_frame(path) for path in [
        EVIDENCE / "22-event.png", EVIDENCE / "23-event-stage.png", EVIDENCE / "24-event-levels.png",
        LAST_STAGE, EVIDENCE / "26-event-prepare.png", EVIDENCE / "27-event-result.png",
        EVIDENCE / "15-post-battle-home.png",
    ])
    controller.clicks = []
    # 此处仅留有一场完整实拍，显式限制为一场。
    override["FarmReserve"]["max_hit"] = 1
    outcome = tasker.post_task("IntoEventMainPage_Daily", override).wait()
    assert outcome.succeeded, controller.clicks
    assert controller.clicks[:2] == [(210, 895), (383, 308)]
    x, y = controller.clicks[2]
    assert 530 <= x <= 550 and 827 <= y <= 841, controller.clicks
    assert controller.clicks[3:-1] == [(486, 403, 486, 723, 900), (427, 529), (483, 1211)]
    assert 640 <= controller.clicks[-1][0] < 720


if __name__ == "__main__":
    replay()

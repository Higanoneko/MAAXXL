"""首通推关。实拍帧用 MaaFW 和静态控制器回放，遮挡和跨关拼接只作边界测试。"""

from __future__ import annotations

import subprocess
import sys

import pytest

from tests import ROOT
from tools.pipeline_nodes import load_pipeline, read_json


EVIDENCE = ROOT / "DevDocs/evidence"
SCENES = EVIDENCE / "progression-20261231"
BASE = ROOT / "assets/resource/base/pipeline/battle"
PI = read_json(ROOT / "assets/interface.json")
NODES = load_pipeline(BASE)
CONTINUE = "CheckIfAtBattleLevel_Auto_Battle_Only"
LAUNCH = "StartBattleCheckIfAtBattleLevel_Auto_Battle_Only"
TRIAL = "BattleTrialClimb"


def option(name, case):
    return next(item["pipeline_override"] for item in PI["option"][name]["cases"] if item["name"] == case)


def test_progression_guards():
    """无私有原图的 CI 也检查入口、四区对应关系及提交边界。"""
    from utils.transition import RECLICKS, RETRIES, Transition, recovery_patch, safe_click

    assert NODES["StorySkipReady"]["recognition"]["param"]["all_of"] == ["StorySkipMenu", "StorySkipLatin"]
    assert not safe_click("StoryRewardClose", NODES["StoryRewardClose"])
    for skip in ("SkipStory", "SkipEventStory", "StoryBattleSkip"):
        assert safe_click(skip, NODES[skip])
        assert NODES[skip]["recognition"]["param"]["all_of"] == ["StorySkipReady"]
        assert NODES[skip]["pre_wait_freezes"]["target"] == NODES["StorySkipMenu"]["recognition"]["param"]["roi"]
        assert not safe_click(skip + "Confirm", NODES[skip + "Confirm"])
        successors = NODES[skip]["next"]
        for index, retry in enumerate(RETRIES):
            transition = Transition(skip, tuple(successors), skip)
            patch = recovery_patch(transition, index, NODES.get)
            click = RECLICKS[index]
            assert patch[retry]["next"] == [*successors, click]
            assert patch[click]["next"] == successors
            assert patch[click]["recognition"]["param"]["all_of"] == [skip]
            assert patch[click]["pre_wait_freezes"] == NODES[skip]["pre_wait_freezes"]
    for area, key in (("极限山岳", "Mountain"), ("地热峡谷", "Fire"), ("激流群岛", "Water"), ("古树林地", "Forest")):
        chosen = option("试炼区域", area)
        assert chosen["TrialClimbPick"]["recognition"]["param"]["all_of"] == [
            f"BattleTrial{key}Open", "NavHome", "NavBack"
        ]
        assert chosen["TrialClimbSelected"]["recognition"]["param"]["all_of"] == [
            f"TrialFloor{key}", "TrialClimbList"
        ]
    assert NODES["BattleTrialClimbStart"]["recognition"] == NODES["BattleTrialClimbReady"]["recognition"]
    assert NODES["BattleTrialClimbStart"]["next"] == ["BattleTrialResult"]
    assert NODES["BattleTrialClimbNext"]["recognition"]["param"]["all_of"] == ["BattleNextReady", "BattleRepeatReady"]
    assert NODES[CONTINUE]["anchor"] == {
        "BattleOnlySkip": "", "BattleOnlyPrompt": "",
        "StoryPotionResumeMain": "BattleOnlyMainReady", "StoryPotionResumeEvent": "BattleOnlyEventReady",
    }
    for mode, skip in (("Main", "SkipStory"), ("Event", "SkipEventStory")):
        anchor = {"BattleOnlySkip": skip, "BattleOnlyPrompt": f"Story{mode}Prompt"}
        assert NODES[f"BattleOnly{mode}Ready"]["anchor"] == anchor
        assert NODES[f"BattleOnly{mode}Ready"]["next"] == [LAUNCH]
        assert "[JumpBack]StoryRewardClose" in NODES[skip + "Confirm"]["next"]
    assert NODES["StoryRewardClose"]["next"] == ["StoryRewardGone"]
    assert NODES["StoryRewardGone"]["inverse"] and "action" not in NODES["StoryRewardGone"]
    assert "max_hit" not in NODES["StoryRewardClose"]


@pytest.mark.evidence
@pytest.mark.parametrize("server", [False, True], ids=["native", "agent"])
def test_first_clear_replay(server):
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", __name__, *(["--server"] if server else [])],
        cwd=ROOT, capture_output=True, timeout=210, encoding="utf8", errors="replace",
    )
    assert result.returncode == 0, (result.stdout + result.stderr)[-2400:]


def replay(server):
    sys.path.insert(0, str(ROOT / "tools"))
    from tests.native_agent import registered
    from tools.measure.startup import DEFAULT_RESOURCE, LoggingLevelEnum, Tasker, load_bundle

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    with registered(resource, server, "Story.Route"):
        exercise(resource)


def exercise(resource):
    """源码及 ZIP 验收共用。资源和 Custom 绑定由调用方提供。"""
    from probe_pipeline import read_frame
    from tests.native_agent import shorten_static_waits
    from tools.measure.startup import bind

    shorten_static_waits(resource)
    ctrl, tasker = bind(resource, [read_frame(SCENES / "29-home.png")])
    defaults = {key: {"timeout": 180, "rate_limit": 10, "pre_wait_freezes": 0, "post_wait_freezes": 0}
                for key in NODES}
    defaults["FlowRetryFirst"] = {"enabled": False}

    def run(entry, frames, *, overrides=None, success=True, stop=False, recover=False):
        ctrl.inputs.clear()
        ctrl.frame, *rest = frames
        ctrl.frames = iter(rest)
        spec = {name: fields.copy() for name, fields in defaults.items()}
        if recover:
            # 保留两轮真实的 Flow.Recover 及动态复按节点，只缩短静态帧的等待。
            for key in ("FlowRetryFirst", "FlowRetrySecond"):
                spec[key] = {"timeout": 400, "rate_limit": 40}
        for key, value in (overrides or {}).items():
            spec[key].update(value)
        if stop:
            spec[entry]["next"] = []
        job = tasker.post_task(entry, spec).wait()
        path = [node.name for node in job.get().nodes]
        clicks = [tuple(event[1:]) for event in ctrl.inputs]
        assert job.succeeded == success, (entry, path, clicks)
        assert not list(ctrl.frames), (entry, path, clicks)
        return path, clicks

    def reject(entry, *frames):
        for frame in frames:
            _, clicks = run(entry, [frame], stop=True, success=False)
            assert not clicks, (entry, clicks)

    stories(run, reject, read_frame)
    trials(run, reject, read_frame)
    missed_story_clicks(run, read_frame)


def sequence(read, folder, *numbers):
    return [read(next((SCENES / (folder + "-frames")).glob(f"{n:03}-*.png"))) for n in numbers]


def masked(image, x, y, w, h):
    result = image.copy()
    result[y:y+h, x:x+w] = 0
    return result


def stories(run, reject, read):
    low = read(EVIDENCE / "challenge-20261227/33-forest-88-result.png")
    main = sequence(read, "21-main-story", 6, 7, 9, 11, 12, 14, 15, 18, 20)
    card, dialogue, prompt, reward, next_card, ready = main[3:]
    path, clicks = run("CheckHomepage_Auto_Main_Story", [*main, low])
    assert clicks[3:] == [(318, 961), (53, 94), (460, 791), (360, 1216), (390, 737), (483, 1211)]
    assert path[-1] == "BattleTwoStars" and path.count("StoryRewardGone") == 1
    first_page = read(SCENES / "12-first.png")
    _, clicks = run("ClickLatestAvailableLevel", [first_page], stop=True)
    assert clicks == [(390, 716)]  # 同屏下方 12-1 是已读的 CLEAR 书本。
    reject("ClickLatestAvailableLevel", masked(first_page, 214, 638, 86, 24), masked(card, 488, 921, 8, 64),
           masked(next_card, 560, 697, 8, 64))
    hard = read(EVIDENCE / "story-daily-20261227/11-hard-stages.png")
    hard[884:906, 222:290] = first_page[639:661, 222:290]  # 人为放上普通关 NEW，仍须排除困难列表。
    reject("ClickLatestAvailableLevel", hard)
    reject("StartBattle_Auto_Main_Story", masked(ready, 497, 1200, 28, 23), read(SCENES / "22-event-return.png"),
           read(EVIDENCE / "story-daily-20261227/12-hard-prepare.png"))

    opening = sequence(read, "14-event-opening", 7, 8, 9, 10, 12, 13, 15)
    event_reward = read(SCENES / "14-event-opening.png")
    fight = read(SCENES / "15-event-list.png")
    first, won, second = sequence(read, "16-event", 14, 17, 19)
    path, clicks = run("CheckHomepage_Auto_Event_Story", [*opening, event_reward, fight, first, won, second, low])
    assert clicks[4:9] == [(187, 285), (53, 94), (460, 791), (360, 1216), (426, 444)], clicks
    assert path.count("StartBattle_Auto_Event_Story") == 2 and path[-1] == "BattleTwoStars"
    assert path.count("BattleEventOpenStory") == path.count("StoryRewardGone") == 1
    reject("BattleEventOpenStory", fight, masked(opening[4], 146, 240, 83, 91), masked(opening[4], 344, 441, 32, 21))
    reject("BattleEventOpenFight", opening[4], masked(fight, 146, 398, 83, 93), masked(fight, 483, 480, 96, 26),
           masked(fight, 490, 385, 89, 32), read(EVIDENCE / "navigation-20261226/24-event-levels.png"))
    reject("StoryRewardClose", ready, fight, dialogue, prompt)

    # 出击后插入剧情时只能等本场结算。三星点过下一关后才允许再选主线或活动卡。
    path, clicks = run(CONTINUE, [ready, dialogue, prompt, low])
    assert path[-2:] == ["CheckBattleFinish_Auto_Battle_Only", "BattleTwoStars"] and len(clicks) == 3
    path, clicks = run(CONTINUE, [ready, dialogue, prompt, ready], success=False)
    assert path.count(LAUNCH) == 1 and len(clicks) == 3
    before_story = sequence(read, "20-main-before-story", 24, 28)
    event = sequence(read, "26-event-transition", 34, 37, 38, 40, 41, 44, 46)
    for mode, frames in (("Main", [*before_story, dialogue, prompt, reward, next_card, ready]), ("Event", event)):
        path, clicks = run(CONTINUE, [*frames, low])
        assert path.count(LAUNCH) == path.count("BattleOnlyThreeStars") == path.count("StoryRewardGone") == 1
        assert path.count(f"StartBattle_Auto_{mode}_Story") == 1 and path[-1] == "BattleTwoStars"
        assert len(clicks) == 7 and clicks[4] == (360, 1216)
    path, clicks = run("SkipStory", [dialogue, prompt, reward], success=False)
    assert clicks.count((360, 1216)) == 1 and "StoryRewardGone" not in path


def missed_story_clicks(run, read):
    """#8 点下关进入剧情，首次 SKIP 控制器报告成功但画面未变。"""
    from tools.measure.progression import main_story_skip_frame

    stuck = read(main_story_skip_frame())
    low = read(EVIDENCE / "challenge-20261227/33-forest-88-result.png")
    main = sequence(read, "21-main-story", 14, 15, 18, 20)
    event = sequence(read, "26-event-transition", 38, 40, 41, 44, 46)
    launch = "StartBattle_Auto_{}_Story"
    retries = ["FlowReenterFirst", "FlowReenterSecond"]
    for mode, dialogue, after, before, lost in (
        ("Main", stuck, main, sequence(read, "20-main-before-story", 24, 28), 1),
        ("Event", event[0], event[1:], sequence(read, "26-event-transition", 34, 37), 2),
    ):
        name = launch.format(mode)
        for start in (name, CONTINUE):
            path, clicks = run(start, [*before, *([dialogue] * (lost + 1)), *after, low], recover=True)
            assert [n for n in path if n in retries] == retries[:lost], path
            assert clicks[2:3+lost] == [(53, 94)] * (lost + 1), clicks
            assert clicks.count((460, 791)) == clicks.count((360, 1216)) == 1
            assert path.count(name) + path.count(LAUNCH) == 2 and path[-1] == "BattleTwoStars"

        # 战中剧情复按后仍只能回到本场结算，未满三星不能再次出击。
        path, clicks = run(name, [before[0], dialogue, dialogue, after[0], low], recover=True)
        assert path[-2:] == [f"CheckBattleFinish_Auto_{mode}_Story", "BattleTwoStars"]
        assert clicks == [(483, 1211), (53, 94), (53, 94), (460, 791)]
        skip = "SkipStory" if mode == "Main" else "SkipEventStory"
        # 同一任务战中剧情和三星后的新剧情各漏点一次，第二次恢复不能沿用第一场的结算锚点。
        path, clicks = run(name, [before[0], dialogue, dialogue, after[0], before[1],
                                  dialogue, dialogue, *after, low], recover=True)
        assert [n for n in path if n in retries] == [retries[0], retries[0]]
        assert path.count("StoryBattleSkipConfirm") == path.count(skip + "Confirm") == 1
        assert path.count(name) == 2 and path.count("StoryRewardGone") == 1 and path[-1] == "BattleTwoStars"
        assert clicks.count((53, 94)) == 4 and clicks.count((460, 791)) == 2
        # 确认框一直不消失，不能把背后的 SKIP 当作可复按控件，也不能再确认。
        path, clicks = run(skip, [dialogue, after[0]], recover=True, success=False)
        assert clicks == [(53, 94), (460, 791)] and not set(path).intersection(retries)

    for skip in ("SkipStory", "SkipEventStory", "StoryBattleSkip"):
        path, clicks = run(skip, [stuck], recover=True, success=False)
        assert clicks == [(53, 94)] * 3 and path[-1] == "FlowTransitionFailed"
        path, clicks = run(skip, [stuck, masked(stuck, 625, 47, 91, 89)], recover=True, success=False)
        assert clicks == [(53, 94)] and not set(path).intersection(retries)


def trials(run, reject, read):
    from tools.measure.progression import star_samples

    low = read(EVIDENCE / "challenge-20261227/33-forest-88-result.png")
    frames = sequence(read, "18-trial-auto", 2, 3, 5, 7, 10, 12, 15, 17)
    hub, levels, ready, result, following = frames[3:]
    path, clicks = run(TRIAL, [*frames, low], overrides=option("试炼区域", "极限山岳"))
    assert clicks[3:6] == [(595, 208), (403, 932), (354, 1213)], clicks
    assert path.count("BattleTrialClimbStart") == 2 and path[-1] == "BattleTwoStars"
    assert not any("Tower" in name for name in path)
    path, clicks = run(TRIAL, [hub], overrides=option("试炼区域", "地热峡谷"))
    assert path[-1] == "TrialClimbUnavailable" and not clicks
    forest = sequence(read, "25-trial-forest", 3, 6, 7)
    path, clicks = run(TRIAL, forest, overrides=option("试炼区域", "古树林地"))
    assert path[-1] == "BattleTrialForestPreview" and clicks == [(595, 471), (403, 932)]
    path, clicks = run(TRIAL, [forest[-1], low], overrides=option("允许试炼空位", "Yes"))
    assert path[-1] == "BattleTwoStars" and clicks == [(354, 1213)]

    refresh = EVIDENCE / "refresh-20261227"
    for area, n, y in (("地热峡谷", 45, 296), ("激流群岛", 49, 383)):
        opened, complete, prepared = [read(next(refresh.glob(f"{number}-*.png"))) for number in (44, n, n+1)]
        path, clicks = run(TRIAL, [opened, complete], overrides=option("试炼区域", area))
        assert path[-1] == "TrialClimbNoTarget" and clicks == [(595, y)]
        # 当日峡谷、群岛未开放。在历史已通关图上只替换第一层星槽，单测两区同卡定位。
        first_clear = complete.copy()
        first_clear[211:243, 490:579] = levels[875:907, 490:579]
        path, clicks = run(TRIAL, [opened, first_clear, prepared, low], overrides=option("试炼区域", area))
        assert path[-1] == "BattleTwoStars" and clicks == [(595, y), (403, 268), (354, 1213)]
        path, clicks = run(CONTINUE, [prepared, result, following, low])
        assert path.count(LAUNCH) == 2 and path[-1] == "BattleTwoStars" and len(clicks) == 3
        _, clicks = run(TRIAL, [opened, levels], overrides=option("试炼区域", area), success=False)
        assert clicks == [(595, y)]

    for stars, sample in star_samples():
        changed = levels.copy()
        changed[875:907, 490:579] = sample[:, :, ::-1]
        path, clicks = run(TRIAL, [changed] if stars else [changed, ready, low])
        if stars:
            assert path[-1] == "TrialClimbNoTarget" and not clicks, (stars, path)
        else:
            assert clicks == [(403, 932), (354, 1213)]
    extra_digit = levels.copy()
    extra_digit[975:991, 523:525] = 240  # 保留末位 0，前面多出数字。
    reject("TrialClimbOpen", extra_digit, masked(levels, 481, 965, 99, 35), masked(levels, 145, 889, 93, 88),
           read(SCENES / "00-tower.png"), read(SCENES / "15-event-list.png"))
    for entry in ("BattleTrialClimbStart", LAUNCH):
        reject(entry, forest[-1], masked(ready, 380, 1201, 50, 20), read(next(refresh.glob("85-*.png"))))
    # 同一 Task 中其他关卡不能继承主线/活动的剧情授权。
    prep, victory = sequence(read, "13-main", 14, 17)
    dialogue, = sequence(read, "21-main-story", 12)
    path, clicks = run(CONTINUE, [prep, victory, ready, result, dialogue], success=False)
    assert len(clicks) == 4 and "SkipStory" not in path and "SkipEventStory" not in path


if __name__ == "__main__":
    replay("--server" in sys.argv)

"""独立加载真实 Bundle，回放任务入口、允许点击的状态和每次动作之后的确认。"""

import pytest
import json
import subprocess
import sys
from pathlib import Path
from tests import ROOT


NODES = json.loads(
    (ROOT / "assets/resource/base/pipeline/rewards/quests.json").read_text(encoding="utf-8")
)
ENTRIES = ["QuestDaily", "QuestWeekly", "QuestMilestones", "QuestEvent"]


def test_one_claim_and_at_most_one_click_per_glowing_slot():
    for entry in (*ENTRIES, "QuestEventSecond"):
        claim = NODES[entry + "Claim"]
        assert claim["recognition"]["param"]["all_of"] == [entry + "Inspect", "QuestClaimReady"]
        assert claim["next"] == ["QuestCloseReward"]
        assert claim["anchor"] == {"QuestAfterClaim": entry + "Done"}
        assert NODES["QuestCloseReward"]["next"] == ["[Anchor]QuestAfterClaim"]
        assert NODES[entry + "Done"]["recognition"]["param"]["all_of"] == [
            entry + "Inspect", "QuestClaimEmpty",
        ]
    from tests.native_agent import inputs_after_waits
    inputs = inputs_after_waits(NODES, [e + "Inspect" for e in (*ENTRIES, "QuestEventSecond")])
    for name, node in inputs.items():
        limit = {"QuestWeeklyChestClose": 5, "QuestDailyChestClose": 5, "QuestCloseReward": 5}.get(name, 1)
        assert node["action"]["type"] == "Click" and node["max_hit"] == limit, name
        assert node["recognition"]["type"] == "And" and not node.get("inverse"), name
    for period, step in (("QuestDaily", 20), ("QuestWeekly", 200)):
        for i, x in enumerate((235, 319, 402, 485, 569), 1):
            name = f"{period}Chest{step*i}"
            node = NODES[name]
            assert node["action"]["param"] == {"target_method": "Center", "target": [x, 330]}
            assert node["recognition"]["param"]["all_of"][:3] == [
                period + "Pending", f"QuestChest{i}Icon", f"QuestChest{i}Glow",
            ]
            assert node["next"] == [name + "Reward"]
            assert NODES[name + "Reward"]["recognition"]["param"]["all_of"] == ["RewardPopupVisible_Template"]


@pytest.mark.evidence
def test_quest_replay():
    result = subprocess.run(
        [sys.executable, "-m", __name__], cwd=ROOT, capture_output=True,
        encoding="utf-8", errors="replace", timeout=150,
    )
    assert result.returncode == 0, result.stderr + result.stdout


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from tools.measure.quests import CLAIMS, DISCOVERY, chest_centers, verify_icons
    from tests.native_agent import bind_static_inspections
    from probe_pipeline import DEFAULT_RESOURCE, load_bundle, probe, read_frame

    verify_icons()
    glowing = {"79-weekly-active", "80-weekly-glow", "81-glow-1", "81-glow-2", "81-glow-3"}
    locked = {"04-weekly", "57-weekly-inspect", "75-weekly-progress"}
    gray_week = glowing | locked | {"83-weekly-done"}
    expected = {
        "QuestClaimReady": {"03-daily", "10-tasks", "15-guild-quests", "17-activity-quests", "77-weekly-reached"},
        "QuestClaimEmpty": {
            "05-milestones", "12-daily-after", "17-guild-claimed", "45-event-after", *gray_week,
        },
        "QuestDailyClaim": {"03-daily", "10-tasks"},
        "QuestWeeklyClaim": {"77-weekly-reached"},
        "QuestMilestonesClaim": set(),
        "QuestEventClaim": {"17-activity-quests"},
        "QuestDailyDone": {"12-daily-after"},
        "QuestWeeklyDone": gray_week,
        "QuestWeeklyChest1000": glowing,
        "QuestWeeklyFinalClaimed": {"83-weekly-done"},
        "QuestWeeklyFinalLocked": locked,
        "QuestMilestonesDone": {"05-milestones"},
        "QuestEventDone": {"45-event-after"},
    }
    actual = {key: set() for key in expected}
    cases = [
        *sorted(DISCOVERY.rglob("*.png")),
        *(CLAIMS / f"{stem}.png" for stem in (
            "10-tasks", "11-daily-claim", "12-daily-after",
            "15-guild-quests", "16-guild-reward", "17-guild-claimed", "39-trial-prep",
            "44-event-reward", "45-event-after", "46-event-home",
            "56-daily", "57-weekly-inspect", "58-weekly", "59-milestones",
            "75-weekly-progress", "76-trial-20", "77-weekly-reached", "78-weekly-reward",
            *sorted(glowing), "82-weekly-chest", "83-weekly-done",
        )),
    ]
    for row in probe(list(expected), cases):
        if row["hit"]:
            actual[row["node"]].add(Path(row["image"]).stem)
    assert actual == expected, actual

    def frame(stem, folder=DISCOVERY):
        return read_frame(folder / f"{stem}.png")

    home = frame("01-home")
    controller, tasker = bind_static_inspections(load_bundle(DEFAULT_RESOURCE), [home], NODES)
    waits = {
        key: {"timeout": 440, "rate_limit": 30}
        for key in [*NODES, "CheckHomepage_Template"]
    }

    def run(entry, frames, points, success=True):
        controller.frame = frames[0]
        controller.frames = iter(frames[1:])
        controller.inputs.clear()
        # 从旧证据的中间页开始时仅回放子流程，完整主页用例另跑前置检查。
        options = dict(waits)
        if frames[0] is not home:
            options["TaskStartHome"] = {"enabled": False}
        detail = tasker.post_task(entry, options).wait().get()
        names = [node.name for node in detail.nodes]
        inputs = controller.inputs
        assert detail.status.succeeded == success, (entry, names, inputs)
        assert len(inputs) == len(points), (entry, names, inputs)
        for action, (x, y) in zip(inputs, points):
            assert action[0] == "click" and abs(action[1] - x) <= 6 and abs(action[2] - y) <= 4, action
        if success:
            assert names[-1] == "AtHomepage_Template", names
        return names

    daily, weekly, milestones, event = ENTRIES
    ready = frame("10-tasks", CLAIMS)
    popup = frame("11-daily-claim", CLAIMS)
    empty = frame("12-daily-after", CLAIMS)
    week, milestone = frame("04-weekly"), frame("05-milestones")
    open_list, claim, close, back = (659, 378), (359, 1212), (362, 901), (32, 1212)
    result = run(daily, [home, ready, popup, empty, home], [open_list, claim, close, back])
    assert "QuestDailyFinalClaimed" in result, result
    run(daily, [empty, home], [back])
    run(daily, [ready, empty], [claim], False)  # 点击后只有灰态，没有奖励弹窗
    run(daily, [week, empty, home], [(120, 1132), back])
    # 先点进任务，再切换指定页签。即使初始日常有黄按钮，运行周常也不领取日常。
    result = run(weekly, [home, ready, week, home], [open_list, (360, 1132), back])
    assert "QuestWeeklyFinalLocked" in result, result
    result = run(weekly, [frame("57-weekly-inspect", CLAIMS), frame("58-weekly", CLAIMS)], [back])
    assert "QuestWeeklyFinalLocked" in result, result
    run(milestones, [home, ready, milestone, home], [open_list, (600, 1132), back])
    unknown = empty.copy()
    unknown[214:267, 286:433] = 0
    assert "QuestActivityUnverified" in run(daily, [unknown, home], [back])
    # 初始闪回主页、切换后页签没变、按钮保持点亮或跳到别的灰页，均不能连点。
    run(daily, [home], [open_list], False)
    run(weekly, [ready], [(360, 1132)], False)
    run(daily, [ready], [claim], False)
    run(daily, [ready, popup, week], [claim, close], False)
    run(daily, [ready, popup, popup], [claim, close], False)
    run(daily, [frame("02-daily")], [], False)
    for original in (ready, empty):
        for x in (270, 400):
            hidden = original.copy()
            hidden[1178:1245, x:x + 50] = 0
            run(daily, [hidden], [], False)
    # 里程碑只采到灰态，用真实黄按钮验证分流。
    simulated = milestone.copy()
    simulated[1178:1245, 270:450] = ready[1178:1245, 270:450]
    run(milestones, [simulated, popup, milestone, home], [claim, close, back])

    earned, reward, active, chest, collected = [
        frame(name, CLAIMS) for name in ("77-weekly-reached", "78-weekly-reward",
                                         "79-weekly-active", "82-weekly-chest", "83-weekly-done")
    ]
    assert chest_centers(empty) == chest_centers(collected) == [235, 318.5, 401.5, 485, 568.5]
    refresh = CLAIMS.parent / "refresh-20261227"
    for folder, threshold, x, final in (
        ("02-morning-frames/10-QuestDaily", 60, 402, "QuestDailyFinalLocked"),
        ("22-quest-after-work-frames", 100, 569, "QuestDailyFinalClaimed"),
    ):
        slides = [read_frame(next((refresh / folder).glob(f"{i:03}-*.png"))) for i in (2, 5, 6, 8, 10, 12, 17)]
        path = run(daily, slides, [open_list, claim, close, (x, 330), close, back])
        assert f"QuestDailyChest{threshold}Confirmed" in path and final in path
        assert path.count("QuestDailyChestClose") == 1
    last = (569, 330)
    final_home = frame("84-weekly-back", CLAIMS)
    result = run(weekly, [earned, reward, active, chest, collected, final_home], [claim, close, last, close, back])
    assert result.count("QuestCloseReward") == result.count("QuestWeeklyChestClose") == 1, result
    assert "QuestWeeklyChest1000Confirmed" in result and "QuestWeeklyFinalClaimed" in result, result
    run(weekly, [collected, home], [back])
    # 红标单独出现、弹层卡住、再次回到亮箱及勾选缺失都不能继续。
    no_glow = active.copy()
    no_glow[305:350, 536:602] = collected[305:350, 536:602]
    run(weekly, [no_glow], [], False)
    already_checked = active.copy()
    already_checked[213:266, 331:389] = collected[213:266, 331:389]
    run(weekly, [already_checked], [], False)
    daily_checked = empty.copy()
    daily_checked[305:350, 536:602] = active[305:350, 536:602]
    daily_checked[1102:1127, 211:237] = active[1102:1127, 451:477]
    run(daily, [daily_checked], [], False)
    run(weekly, [active], [last], False)
    run(weekly, [active, chest], [last, close], False)
    run(weekly, [active, chest, active], [last, close], False)
    no_tick = collected.copy()
    no_tick[213:266, 331:389] = active[213:266, 331:389]
    run(weekly, [active, chest, no_tick], [last, close], False)
    for x, y, w, h in ((451, 1102, 26, 25), (270, 1178, 50, 67), (554, 317, 30, 27)):
        missing = active.copy()
        missing[y:y+h, x:x+w] = 0
        run(weekly, [missing], [], False)

    # 只模拟前四档和日常的可领状态。把 79 的光效和角标放到实测同位，不改生产阈值。
    centers = (235, 319, 402, 485, 569)
    for entry, done, notice_x in ((weekly, collected, 451), (daily, empty, 211)):
        slides, targets = [], []
        for count in range(5, 0, -1):
            current = done.copy()
            current[1102:1127, notice_x:notice_x+26] = active[1102:1127, 451:477]
            if count == 5:
                current[212:268, 285:434] = active[212:268, 285:434]  # 模拟末档尚未勾选
            for center in centers[:count]:
                current[305:350, center-33:center+33] = active[305:350, 536:602]
            slides += [current, chest]
            targets += [(centers[count-1], 330), close]
        result = run(entry, slides + [done, home], targets + [back])
        assert result.count(entry + "ChestClose") == 5, result

    event_list, current, event_ready = (
        frame("15-activity-list"), frame("16-activity"), frame("17-activity-quests")
    )
    event_popup = frame("44-event-reward", CLAIMS)
    event_gray = frame("45-event-after", CLAIMS)
    event_home = frame("46-event-home", CLAIMS)
    chain = [home, frame("14-go"), event_list, current, event_ready, event_popup, event_gray, event_home]
    # 来自 16-activity.png 的任务文字中心。当前活动背景上的插画不参与点击。
    tasks_text = (397, 923)
    result = run(event, chain, [(365, 1072), (210, 895), (383, 308), tasks_text, claim, close, (687, 1214)])
    assert result.count("QuestEventClaim") == result.count("QuestCloseReward") == 1, result
    run(event, [event_gray, event_home], [(687, 1214)])
    run(event, [event_ready, event_popup, empty], [claim, close], False)
    run(event, [event_ready], [claim], False)
    run(event, [event_list, current, event_ready], [(383, 308), tasks_text, claim], False)
    samples = CLAIMS.parent / "wishes-20270101"
    first, second = frame("31-first", samples), frame("32-second", samples)
    both = event_ready.copy()
    both[1100:1160, 360:] = first[1100:1160, 360:]
    second_empty = second.copy()
    second_empty[1178:1245, 270:450] = first[1178:1245, 270:450]
    right, left, leave = (540, 1132), (180, 1132), (687, 1214)
    for start, before in (([first], []), ([both, event_popup, first], [claim, close]),
                          ([second, first], [left])):
        result = run(event, [*start, second, event_popup, second_empty, home],
                     [*before, right, claim, close, leave])
        assert result.count("QuestEventSecondClaim") == 1
    run(event, [first, second_empty, home], [right, leave])
    run(event, [first], [right], False)
    run(event, [first, second], [right, claim], False)
    run(event, [first, second, event_popup, first], [right, claim, close], False)
    # 未命中活动上期高亮时不能点任务，遮住文字后不能按旧图标点击。
    other_period = event_ready.copy()
    other_period[1108:1156, :360] = 0
    run(event, [current, other_period], [tasks_text], False)
    no_ticket = current.copy()
    no_ticket[830:945, 344:494] = 0
    run(event, [event_list, no_ticket], [(383, 308)], False)


if __name__ == "__main__":
    replay()

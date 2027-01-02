"""公会单次进出、个人卡边界、两次独立捐赠和任务领奖。"""

import pytest
import json
import subprocess
import sys
from pathlib import Path
from tests import ROOT


NODES = json.loads((ROOT / "assets/resource/base/pipeline/rewards/guild.json").read_text(encoding="utf-8"))


def test_guild_input_boundaries():
    from tests.native_agent import inputs_after_waits
    actions = inputs_after_waits(NODES, ("GuildSignLoaded", "GuildLobbyLoaded", "GuildQuestsTargetLoaded", "GuildInspect"))
    assert set(actions) == {"GuildOpenLobby", "GuildSignConfirm", "GuildOpenQuests", "GuildClaim"}
    for name, node in actions.items():
        assert node["max_hit"] == 1 and node["recognition"]["type"] == "And", name
        assert node["action"] == {"type": "Click", "param": {"target_method": "Center"}}
        assert not node.get("inverse") and "on_error" not in node
    for name in ("GuildLobbyReady", "GuildQuestsReady", "GuildWishPage"):
        assert not {"action", "next", "on_error"} & NODES[name].keys()
    assert NODES["GuildClaim"]["next"] == ["QuestCloseReward"]
    assert NODES["GuildClaim"]["anchor"] == {"QuestAfterClaim": "GuildClaimDone"}
    assert NODES["GuildClaimDone"]["next"] == ["CheckHomepage_Template"]
    assert NODES["GuildOpenLobby"]["next"] == ["GuildSignLoaded", "GuildLobbyLoaded"]
    assert NODES["GuildSignLoaded"]["next"] == ["GuildSignConfirm"]
    assert NODES["GuildSignConfirm"]["next"] == ["GuildLobbyLoaded"]
    assert NODES["GuildLobbyLoaded"]["next"] == ["GuildSignLoaded", "GuildOpenWish"]
    assert NODES["GuildQuestsTargetLoaded"]["next"] == ["GuildOpenQuests"]
    directory = ROOT / "assets/resource/base/pipeline/rewards"
    routine, donation = [json.loads((directory / name).read_text(encoding="utf8"))
                         for name in ("guild_routine.json", "guild_donation.json")]
    inputs_after_waits(routine, ("GuildPoolCardLoaded", "GuildDoorLoaded", "GuildEscapePageLoaded"))
    for entry, gate, choices in (
        ("GuildOpenWish", "GuildPoolCardLoaded", ["GuildOpenPool", "GuildPoolFull"]),
        ("GuildLeaveWish", "GuildDoorLoaded", ["GuildOpenEscape", "GuildEscapeRunning"]),
        ("GuildOpenEscape", "GuildEscapePageLoaded", ["GuildOpenContribution", "GuildEscapeFull"]),
    ):
        assert routine[entry]["next"] == [gate] and routine[gate]["next"] == choices
    assert routine["GuildOpenPool"]["recognition"]["param"]["all_of"] == ["GuildPoolCard", "GuildPoolButton"]
    assert routine["GuildWishReceive"]["recognition"]["param"]["all_of"] == [
        "GuildOwnCard", "GuildOwnGold", "GuildWishComplete"]
    assert routine["GuildWishNew"]["next"] == ["GuildLeaveWish"] and "action" not in routine["GuildWishNew"]
    assert routine["GuildEscapeRunning"]["next"] == ["GuildOpenQuests"]
    assert routine["GuildLeaveEscape"]["next"] == ["GuildQuestsTargetLoaded"]
    for prefix, budget in (("GuildPool", 4), ("GuildEscape", 3)):
        assert donation[prefix + "Add"]["max_hit"] == budget
        assert donation[prefix + "Review"]["on_error"] == [prefix + "Cancel"]
        submit = donation[prefix + "Submit"]
        assert submit["next"] == ["QuestCloseReward"] and submit["max_hit"] == 1
        assert submit["anchor"] == {"QuestAfterClaim": prefix + "Receipt"}
        assert submit["recognition"]["param"]["all_of"] == [
            prefix + "Panel", "GuildPanelConfirm", prefix + "Ready"]
        assert "on_error" not in submit


@pytest.mark.evidence
def test_guild_replay():
    run_offline("routine")


@pytest.mark.evidence
def test_guild_slow_loading():
    run_offline("slow")


def run_offline(scenario):
    result = subprocess.run(
        [sys.executable, "-m", __name__, scenario], cwd=ROOT,
        capture_output=True, encoding="utf-8", errors="replace", timeout=145,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def replay_slow_loading():
    """真实等待参数，只切换已采集的画面。截断点击后的流程，不向设备发送输入。"""
    from time import monotonic

    sys.path.insert(0, str(ROOT / "tools"))
    from tools.device import WaitEvents, register_agent_customs
    from tools.measure.guild import CLAIMS, ROUTINE, SIGN_IN
    from tools.measure.startup import bind
    from probe_pipeline import DEFAULT_RESOURCE, load_bundle, read_frame

    resource = load_bundle(DEFAULT_RESOURCE)
    register_agent_customs(resource)
    lobby, active, empty = (read_frame(CLAIMS / f"{stem}.png") for stem in (
        "14-guild", "15-guild-quests", "17-guild-claimed"))
    controller, tasker = bind(resource, [lobby])
    waits = WaitEvents()

    def shot(number):
        return read_frame(next(ROUTINE.glob(f"{number:02}-*.png")))

    def run(entry, before, after, expected, clicks, delay=0.6):
        controller.inputs.clear()
        waits.waits.clear()
        started = None

        def capture():
            nonlocal started
            if started is None:
                started = monotonic()
            elapsed = monotonic() - started
            changing = int(elapsed / delay) % 2 if expected is None else elapsed >= delay
            return after if changing else before

        controller.screencap = capture
        patch = {name: {"next": []} for name in (
            "GuildSignConfirm", "GuildOpenWish", "GuildOpenPool", "GuildPoolFull", "GuildOpenEscape",
            "GuildEscapeRunning", "GuildOpenContribution", "GuildEscapeFull", "GuildOpenQuests",
            "GuildClaimDone", "GuildClaim",
        )}
        job = tasker.post_task(entry, patch).wait()
        names = [node.name for node in job.get().nodes if node.name]
        report = (entry, names, controller.inputs, waits.waits)
        print(report, flush=True)
        # Flow.WaitStable 对一直变化的画面会再次采样。两轮失败都不得提交领奖。
        checks = [row for row in waits.waits if row["node"] == entry]
        assert len(checks) == (2 if expected is None else 1), report
        assert all(not row["ok"] for row in checks[:-1]), report
        wait = checks[-1]
        assert wait["ok"] == job.succeeded == (expected is not None), report
        assert len(controller.inputs) == clicks, report
        if expected is not None:
            assert names[-1] == expected, report
            # 计时必须因画面变化而重置，不能等旧页面到点后直接点新页面。
            extra = 0 if before is after else delay * 1000 - 300
            assert wait["elapsed_ms"] >= wait["time_ms"] + extra, report

    with waits.monitor(tasker):
        run("GuildLobbyLoaded", shot(3), read_frame(SIGN_IN), "GuildSignConfirm", 1)
        run("GuildPoolCardLoaded", shot(27), shot(4), "GuildOpenPool", 1, delay=1.7)
        run("GuildPoolCardLoaded", shot(4), shot(27), "GuildPoolFull", 0)
        run("GuildDoorLoaded", shot(16), lobby, "GuildEscapeRunning", 0)
        run("GuildDoorLoaded", lobby, shot(16), "GuildOpenEscape", 1)
        run("GuildEscapePageLoaded", shot(23), shot(17), "GuildOpenContribution", 1, delay=1.7)
        run("GuildEscapePageLoaded", shot(17), shot(23), "GuildEscapeFull", 0)
        returned = shot(24)
        run("GuildQuestsTargetLoaded", returned, returned, "GuildOpenQuests", 1)
        run("GuildInspect", empty, active, "GuildClaim", 1, delay=1.7)
        run("GuildInspect", active, empty, None, 0)


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from tools.measure.guild import CLAIMS, DISCOVERY, REFRESH, SIGN_IN, SIGN_THREE, samples, verify_icons
    from tools.measure.startup import bind
    from tools.measure.guild import ROUTINE, simulated_wish
    from tools.device import register_agent_customs
    from probe_pipeline import DEFAULT_RESOURCE, load_bundle, probe, read_frame

    verify_icons()
    expected = {
        "GuildLobbyReady": {"14-guild", "18-guild-back", "11-guild-signed"},
        "GuildSignConfirm": {SIGN_IN.stem, SIGN_THREE.stem},
        "NavGuildSignClose": {SIGN_IN.stem, SIGN_THREE.stem},
        "GuildQuestsReady": {"15-guild-quests", "17-guild-claimed"},
        "GuildWishPage": {"19-guild-wish"},
        "GuildClaim": {"15-guild-quests"},
        "GuildClaimDone": {"17-guild-claimed"},
    }
    hits = {name: set() for name in expected}
    for row in probe(list(expected), samples() + [SIGN_IN, SIGN_THREE, REFRESH / "11-guild-signed.png"]):
        if row["hit"]:
            hits[row["node"]].add(Path(row["image"]).stem)
    assert hits == expected, hits

    def frame(stem):
        return read_frame(CLAIMS / f"{stem}.png")

    home = frame("13-home")
    lobby = frame("14-guild")
    pending = frame("15-guild-quests")
    popup = frame("16-guild-reward")
    claimed = frame("17-guild-claimed")
    after = frame("18-guild-back")
    wish = frame("19-guild-wish")
    resource = load_bundle(DEFAULT_RESOURCE)
    register_agent_customs(resource)
    from tests.native_agent import shorten_static_waits
    shorten_static_waits(resource)
    controller, tasker = bind(resource, [home])
    waits = {
        name: {"timeout": 480, "rate_limit": 40}
        for name in [*NODES, "QuestCloseReward", "CheckHomepage_Template"]
    }

    def shot(i):
        return read_frame(next(ROUTINE.glob(f"{i:02}-*.png")))

    def run(frames, points, *, success=True, entry="GuildDailyRewards", patch=None):
        controller.frame = frames[0]
        controller.frames = iter(frames[1:])
        controller.inputs.clear()
        # 从旧证据的中间页开始时仅回放子流程，完整主页用例另跑前置检查。
        options = dict(waits)
        # 错页和静止画面只测本次识别，不为每个反例再跑全局两轮恢复。
        if not success:
            options = {name: {**params, "on_error": []} for name, params in options.items()}
            options[entry] = {**options.get(entry, {}), "on_error": [], "timeout": 540}
        if frames[0] is not home:
            options["TaskStartHome"] = {"enabled": False}
        for key, values in (patch or {}).items():
            options[key] = {**options.get(key, {}), **values}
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

    flag, target, claim = (114, 1078), (518, 299), (359, 1211)
    close, back, house = (362, 901), (33, 1212), (687, 1214)
    star, door, pool, contribute = (229, 271), (330, 263), (555, 412), (360, 1061)
    blue, pink, gold, submit = (533, 636), (533, 719), (533, 802), (459, 895)
    names = run([home, lobby, wish, lobby, pending, popup, claimed, home],
                [flag, star, back, target, claim, close, house])
    assert "GuildEscapeRunning" in names and "GuildOpenEscape" not in names
    assert names.count("GuildClaim") == 1 and "GuildClaimDone" in names
    signed = read_frame(SIGN_IN)
    daily = REFRESH / "12-guild-claim-frames"
    slides = [read_frame(next(daily.glob(f"{index:03}-*.png"))) for index in (2, 3, 5, 6, 7, 10)]
    confirm = (359, 822)
    names = run([slides[0], signed, slides[1], wish, lobby, *slides[2:]],
                [flag, confirm, star, back, target, claim, close, house])
    assert names.count("GuildSignConfirm") == names.count("GuildClaim") == 1
    short = read_frame(SIGN_THREE)
    names = run([home, short, slides[1], wish, lobby, *slides[2:]],
                [flag, confirm, star, back, target, claim, close, house])
    assert names.count("GuildSignConfirm") == 1 and "NavGuildSignClose" not in names
    for receipt in (signed, short):
        names = run([receipt, lobby, home], [confirm, back], entry="CheckHomepage_Template")
        assert names.count("NavGuildSignClose") == 1 and "GuildOpenQuests" not in names
    missing_coin = short.copy()
    missing_coin[647:703, 234:288] = 0
    run([missing_coin], [], entry="CheckHomepage_Template", success=False)
    run([signed], [confirm], success=False)
    for x, y, w, h in ((453, 245, 124, 103), (145, 501, 51, 57), (175, 637, 74, 76), (274, 788, 47, 68)):
        damaged = signed.copy()
        damaged[y:y + h, x:x + w] = 0
        run([damaged], [], success=False)
    run([after, wish, lobby, claimed, home], [star, back, target, house])
    run([claimed, home], [house])
    # 公共导航不检查业务状态，只点已知页面的返回图标。
    run([wish, home], [house], entry="CheckHomepage_Template")
    run([lobby, home], [back], entry="CheckHomepage_Template")
    # 领取未响应、弹层未关闭、被其他任务的灰态替换都不能继续点击。
    run([pending], [claim], success=False)
    # 98 的 15 人档先变灰，再出现奖励弹窗。两帧之间没有任何用户输入。
    folder = REFRESH / "98-afternoon-extended-frames/06-GuildDailyRewards"
    eligible, transient, received, gray = [
        read_frame(next(folder.glob(f"{i:03}-*.png"))) for i in (5, 6, 8, 9)
    ]
    normal_capture = controller.screencap
    sampled = []

    def delayed_receipt():
        current = normal_capture()
        if current is transient:
            sampled.append("gray")
            controller.frame = next(controller.frames)
        return current

    controller.screencap = delayed_receipt
    try:
        names = run([eligible, transient, received, gray, home], [claim, close, house])
        assert sampled == ["gray"] and names.count("GuildClaim") == 1
        assert names.index("GuildClaim") < names.index("QuestCloseReward") < names.index("GuildClaimDone")
        assert "RewardPopupClose_Template" not in names
    finally:
        controller.screencap = normal_capture
    run([pending, claimed], [claim], success=False)
    run([pending, popup, popup], [claim, close], success=False)
    run([pending, popup, frame("12-daily-after")], [claim, close], success=False)
    run([home, read_frame(DISCOVERY / "09-mail.png")], [flag], success=False)
    for area in (slice(270, 320), slice(400, 450)):
        damaged = pending.copy()
        damaged[1178:1245, area] = 0
        run([damaged], [], success=False)
    # 即使在许愿池的同一位置放入真实亮按钮，也不能被识别为公会任务。
    spoof = wish.copy()
    spoof[1178:1245, 270:450] = pending[1178:1245, 270:450]
    run([lobby, spoof], [target], success=False, entry="GuildOpenQuests")

    # 两个捐赠面板均用操作时的原始帧，按钮变化和奖励回执都不可省略。
    path = [home, *(shot(i) for i in (3, 4, 5, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24)),
            pending, popup, claimed, home]
    clicks = [flag, star, pool, gold, blue, pink, gold, submit, close, back, door, contribute,
              gold, blue, pink, submit, close, back, target, claim, close, house]
    names = run(path, clicks)
    assert names.count("QuestCloseReward") == 3 and names.count("GuildOpenLobby") == 1
    assert names.count("GuildPoolSubmit") == names.count("GuildEscapeSubmit") == 1
    assert "GuildWishWaiting" in names and "GuildWishReceive" not in names

    # 两处都达上限，其他会员的捐赠按钮依然亮着。必须跳过所有捐赠和领取。
    cleared = [home, *(shot(i) for i in (3, 27, 16, 23, 24, 25)), home]
    names = run(cleared, [flag, star, back, door, back, target, house])
    assert {"GuildPoolFull", "GuildEscapeFull", "GuildWishWaiting"} <= set(names)
    assert "GuildWishReceive" not in names and "QuestCloseReward" not in names
    run([shot(23), home], [house], entry="CheckHomepage_Template")

    # 本人卡实拍仍为 12/20。用真实字形合成两种分支，只验证状态机和点击边界。
    complete = simulated_wish(blank=False)
    blank = simulated_wish(blank=True)
    receive = (159, 628)
    tail = [shot(16), shot(23), shot(24), shot(25), home]
    leave = [back, door, back, target, house]
    names = run([complete, popup, blank, *tail], [receive, close, *leave], entry="GuildWishInspect")
    assert names.count("GuildWishReceive") == 1 and names.count("GuildWishNew") == 1
    names = run([blank, *tail], leave, entry="GuildWishInspect")
    assert "GuildWishNew" in names and "GuildWishReceive" not in names
    partial = complete.copy()
    partial[611:643, 264:339] = shot(15)[611:643, 264:339]
    names = run([partial, *tail], leave, entry="GuildWishInspect",
                patch={"GuildWishInspect": {"timeout": 700}})
    assert "GuildWishUnclear" in names and "GuildWishReceive" not in names

    # 弹窗是帮助示意图，不能按示意图中的按钮。
    for i in (28, 29, 30, 31):
        run([shot(i)], [], entry="GuildDailyRewards", success=False,
            patch={"GuildDailyRewards": {"next": ["GuildOpenPool"], "timeout": 240}})
    # 点加号丢失或变成另一种分配时，既不追加也不提交。超时只允许点取消。
    for wrong in (5, 7, 12):
        names = run([shot(5), shot(wrong), shot(27), shot(16), shot(23), shot(24), shot(25), home],
                    [gold, (203, 893), back, door, back, target, house], entry="GuildPoolReview",
                    patch={"GuildPoolReview": {"timeout": 1550}})
        assert "GuildPoolCancel" in names and "GuildPoolSubmit" not in names
    # 提交后没看到奖励层，不能重按。原有可领行也不能代替本次捐赠的回执。
    run([shot(i) for i in (5, 10, 11, 12, 13, 15)], [gold, blue, pink, gold, submit],
        entry="GuildPoolReview", success=False, patch={"GuildPoolSubmit": {"timeout": 640}})


if __name__ == "__main__":
    if sys.argv[1:] == ["slow"]:
        replay_slow_loading()
    else:
        replay()

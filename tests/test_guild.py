"""只允许点公会入口、靶心与一键领取。通过公共节点关奖励、回主页。"""

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NODES = json.loads((ROOT / "assets/resource/base/pipeline/rewards/guild.json").read_text(encoding="utf-8"))


def test_guild_input_boundaries():
    actions = {name: node for name, node in NODES.items() if "action" in node}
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
    assert not any("Wish" in target for node in NODES.values() for target in node.get("next", []))


def test_guild_replay():
    result = subprocess.run(
        [sys.executable, "-m", "tests.test_guild"], cwd=ROOT,
        capture_output=True, encoding="utf-8", errors="replace", timeout=75,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from tools.measure.guild import CLAIMS, DISCOVERY, REFRESH, SIGN_IN, SIGN_THREE, samples, verify_icons
    from tools.measure.startup import bind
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
    controller, tasker = bind(load_bundle(DEFAULT_RESOURCE), [home])
    waits = {
        name: {"timeout": 480, "rate_limit": 40}
        for name in [*NODES, "QuestCloseReward", "CheckHomepage_Template"]
    }

    def run(frames, points, *, success=True, entry="GuildDailyRewards"):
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

    flag, target, claim = (114, 1078), (518, 299), (359, 1211)
    close, back, house = (362, 901), (33, 1212), (687, 1214)
    names = run([home, lobby, pending, popup, claimed, home], [flag, target, claim, close, house])
    assert names.count("GuildClaim") == 1 and "GuildClaimDone" in names
    signed = read_frame(SIGN_IN)
    daily = REFRESH / "12-guild-claim-frames"
    slides = [read_frame(next(daily.glob(f"{index:03}-*.png"))) for index in (2, 3, 5, 6, 7, 10)]
    confirm = (359, 822)
    names = run([slides[0], signed, *slides[1:]], [flag, confirm, target, claim, close, house])
    assert names.count("GuildSignConfirm") == names.count("GuildClaim") == 1
    short = read_frame(SIGN_THREE)
    names = run([home, short, *slides[1:]], [flag, confirm, target, claim, close, house])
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
    run([after, claimed, home], [target, house])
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
    run([lobby, spoof], [target], success=False)


if __name__ == "__main__":
    replay()

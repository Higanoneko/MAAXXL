"""用真实 Pipeline 和内存控制器核对领取范围、付费反例与输入次数。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
NODES = {
    name: node
    for file in ("checkmail", "energy_sausage", "free_gacha")
    for name, node in json.loads(
        (ROOT / f"assets/resource/base/pipeline/rewards/{file}.json").read_text(encoding="utf-8")
    ).items()
    if not name.startswith("$")
}


def test_no_delete_paid_or_unguarded_click():
    actions = {key: node for key, node in NODES.items() if "action" in node}
    assert set(actions) == {
        "CheckMail", "ExpandMenu_Mail", "GetMailReward", "IntoSausageEnergy", "ClickGetEnergy",
        "SausageRewardClose",
        "RollSausageEnergy", "SausageResultReturn", "IntoGacha", "ClickFreeGacha", "GachaReveal", "CloseGachaResult",
    }
    for name, node in actions.items():
        assert node["recognition"]["type"] == "And" and not node.get("inverse"), name
        target = {"target_method": "Center"}
        if name == "SausageRewardClose":
            target["target"] = [360, 1216]
        assert node["action"] == {"type": "Click", "param": target}, name
        if name in {"ClickGetEnergy", "RollSausageEnergy", "SausageRewardClose", "SausageResultReturn"}:
            assert "max_hit" not in node and node["next"], name
        else:
            assert node["max_hit"] == 1 and node["next"], name
    assert not NODES["ClickGetEnergy"]["enabled"]
    assert NODES["RollSausageEnergy"]["enabled"]
    assert not any("delete" in name.lower() for name in NODES)
    assert "GachaFreeText" in NODES["ClickFreeGacha"]["recognition"]["param"]["all_of"]


def test_replay_in_isolated_maafw():
    result = subprocess.run(
        [sys.executable, "-m", "tests.test_daily_rewards"], cwd=ROOT, capture_output=True,
        encoding="utf-8", errors="replace", timeout=100,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    sys.path.insert(0, str(ROOT / "agent"))
    from tools.measure.daily_rewards import (
        FRAMES, FREE, ICONS, LIVE, NAV, REFRESH, RESULT, read, samples, verify_icons,
    )
    from tools.measure.startup import bind
    from probe_pipeline import DEFAULT_RESOURCE, load_bundle, probe, read_frame

    verify_icons()
    # probe 执行的是识别，不理会节点开关。掷骰和固定按钮在同一页，实际只允许一个动作。
    expected = {
        "MailNothingToClaim": {"10-mail-ready"},
        "GetMailReward": set(),
        "ClickGetEnergy": {"07-energy", "03-energy"},
        "RollSausageEnergy": {"07-energy", "03-energy"},
        "SausageResultReady": {"06-dice-closed", "07-dice-wait"},
        "SausageClosed": {"08-dice-back"},
        "GachaTicketOnly": {"12-summon"},
        "ClickFreeGacha": {Path(FREE).name},
        "GachaReveal": {"03-gacha-live", "04-gacha-hold"},
        "CloseGachaResult": {Path(RESULT).name, "07-gacha-end", "08-gacha-hold"},
    }
    actual = {key: set() for key in expected}
    for row in probe(list(expected), samples() + sorted(REFRESH.glob("0[3-8]-gacha-*.png"))):
        if row["hit"]:
            actual[row["node"]].add(Path(row["image"]).stem)
    assert actual == expected, actual

    def frame(name):
        return read_frame(FRAMES / f"{name}.png")

    home = frame("01-home")
    controller, tasker = bind(load_bundle(DEFAULT_RESOURCE), [home])

    def run(entry, slides, clicks, *, success=True, fixed=False, from_page=False):
        controller.frame = slides[0]
        controller.frames = iter(slides[1:])
        controller.inputs.clear()
        # 只缩短等待，保留所有生产判据、候选顺序及 JumpBack。
        overrides = {
            name: {"timeout": 500, "rate_limit": 40}
            for name in [*NODES, "CheckHomepage_Template"] if name not in NODES or "next" in NODES[name]
        }
        if slides[0] is not home and not from_page:
            overrides["TaskStartHome"] = {"enabled": False}  # 独立的帧片段只测业务分支。
        if fixed:
            overrides["ClickGetEnergy"]["enabled"] = True
            overrides["RollSausageEnergy"]["enabled"] = False
        detail = tasker.post_task(entry, overrides).wait().get()
        nodes = [node.name for node in detail.nodes]
        inputs = controller.inputs
        assert detail.status.succeeded == success, (entry, nodes, inputs)
        assert len(inputs) == len(clicks), (entry, nodes, inputs)
        for event, (x, y) in zip(inputs, clicks):
            assert event[0] == "click" and abs(event[1] - x) <= 6 and abs(event[2] - y) <= 4, event
        if success:
            assert nodes[-1] == "AtHomepage_Template", nodes
        return nodes

    mail_entry = "CheckHomepage_Mail"
    gray = frame("10-mail-ready")
    back = (33, 1212)
    run(mail_entry, [home, gray, home], [(41, 292), back])
    names = run(mail_entry, [gray, home, gray, home], [back, (41, 292), back], from_page=True)
    assert names.index("TaskStartHome") < names.index("NavReturn") < names.index("CheckMail")
    collapsed = read_frame(NAV / "19-collapsed.png")
    run(mail_entry, [collapsed, home, gray, home], [(20, 618), (41, 292), back])
    run(mail_entry, [frame("09-mail")], [], success=False)
    # 真实邮箱只有灰态。把项目里黄按钮原样放入同一格，验证点右侧、只点一次、领奖后确认灰态。
    active = gray.copy()
    active[1186:1236, 374:531] = read(ICONS / "get_all_reward.png")
    run(mail_entry, [active, read_frame(NAV / "reward-market.png"), gray, home],
        [(452, 1211), (360, 1216), back])
    run(mail_entry, [active], [(452, 1211)], success=False)
    active[1108:1158, :358] = 0
    run(mail_entry, [active], [], success=False)

    energy_entry = "CheckHomepage_Energy"
    energy = frame("07-energy")
    live = {p.stem: read_frame(p) for p in LIVE.glob("0[2-9]-*.png")}
    spent = live["08-dice-back"]
    run(energy_entry, [live["02-now"], live["03-energy"], live["05-dice-result"],
                       live["06-dice-closed"], spent, live["09-energy-home"]],
        [(570, 377), (479, 1133), (360, 1216), back, back])
    run(energy_entry, [spent, home], [back])
    for name in ("09-energy-home", "43-resume", "53-energy"):
        skipped = run(energy_entry, [read_frame(LIVE / f"{name}.png")], [])
        assert skipped == [
            "CheckHomepage_Energy", "SausageWaitEntrance", "SausageEntryUnavailable",
            "AtHomepage_Template",
        ]
    obscured = live["09-energy-home"].copy()
    obscured[339:416, 624:702] = 0
    run(energy_entry, [obscured], [], success=False)
    run(energy_entry, [energy, spent, home], [(241, 1133), back], fixed=True)
    run(energy_entry, [energy, live["04-dice"]], [(479, 1133)], success=False)
    run(energy_entry, [energy], [(479, 1133)], success=False)
    missing = energy.copy()
    missing[1075:1109, 209:281] = 0
    run(energy_entry, [missing], [], success=False)

    # 28 日早上第一份 +45 后时段已划线，但柜台仍开。第二份 +75 后才关闭。
    today = REFRESH.parent / "routines-20261228"
    first = today / "35-real-extended-frames"
    more = today / "36-real-resume-frames/03-CheckHomepage_Energy"

    def capture(folder, index):
        return read_frame(next(folder.glob(f"{index:03}-*.png")))

    regular = [capture(first / "03-CheckHomepage_Energy", i) for i in (15, 16, 17)]
    bonus = [read_frame(first / "03-CheckHomepage_Energy.png"), *(capture(more, i) for i in (16, 17, 18))]
    # 不读时段牌、次数和 BONUS。每次见到收据或结果后，允许按原方式再领。
    for fixed, pos, button, other in (
        (False, (479, 1133), "RollSausageEnergy", "ClickGetEnergy"),
        (True, (241, 1133), "ClickGetEnergy", "RollSausageEnergy"),
    ):
        once = [pos, (360, 1216), back]
        for times in (1, 2, 4):
            slides = [*regular * (times - 1), *bonus, home]
            names = run(energy_entry, slides, [*once * times, back], fixed=fixed)
            assert names.count(button) == names.count("SausageRewardClose") == times
            assert names.count("SausageResultReturn") == times and other not in names
        # 遮住整张时段牌，测试收据关闭后直接返回柜台，以及仅出现掷骰结果层。
        no_sign = regular[0].copy()
        no_sign[799:935, 96:244] = 0
        names = run(energy_entry, [no_sign, regular[1], no_sign, bonus[2], bonus[3], home],
                    [pos, (360, 1216), pos, back, back], fixed=fixed)
        assert names.count(button) == 2 and names.count("SausageRewardClose") == 1
        assert names.count("SausageResultReturn") == 1 and other not in names
        # 卡在原页、收据未关、第二份收据未出现或控件缺失，都不得再按。
        run(energy_entry, [regular[0], regular[0]], [pos], fixed=fixed, success=False)
        run(energy_entry, [regular[0], *regular[1:2] * 2], once[:2], fixed=fixed, success=False)
        run(energy_entry, [*regular, bonus[0]], [*once, pos], fixed=fixed, success=False)
        run(energy_entry, [*regular, missing], once, fixed=fixed, success=False)

    gacha = "CheckHomepage_Gacha"
    paid, free, result = frame("12-summon"), frame(FREE), frame(RESULT)
    for _ in range(2):
        skipped = run(gacha, [home, paid, home], [(603, 1192), back])
        assert "GachaTicketOnly" in skipped and "ClickFreeGacha" not in skipped
        assert "GachaDrawConfirmed" not in skipped and not any(k.startswith("Once") for k in skipped)
    nodes = run(gacha, [frame("summon-archive/current-raw"), free, result, paid, home],
                [(603, 1192), (305, 922), (359, 1211), back])
    assert nodes.count("ClickFreeGacha") == 1
    assert "GachaDrawConfirmed" in nodes and "GachaTicketOnly" not in nodes
    morning = REFRESH / "02-morning-frames"
    fresh_free = read_frame(morning / "04-CheckHomepage_Gacha/004-ClickFreeGacha.png")
    new_result = read_frame(REFRESH / "07-gacha-end.png")
    current = read_frame(REFRESH / "09-gacha-after.png")
    held = read_frame(REFRESH / "03-gacha-live.png")
    reveal = (359, 1057)
    close = (359, 1211)
    nodes = run(gacha, [fresh_free, held, new_result, current, home], [(305, 922), reveal, close, back])
    assert nodes.count("ClickFreeGacha") == nodes.count("GachaReveal") == nodes.count("CloseGachaResult") == 1
    run(gacha, [held, new_result, current, home], [reveal, close, back])
    run(gacha, [new_result, current, home], [close, back])
    run(gacha, [held], [reveal], success=False)
    run(gacha, [new_result, fresh_free], [close], success=False)
    for x, y, w, h in ((51, 353, 124, 138), (252, 83, 207, 169), (232, 1011, 254, 92)):
        damaged = held.copy()
        damaged[y:y + h, x:x + w] = 0
        run(gacha, [damaged], [], success=False)
    energy_frames = morning / "03-CheckHomepage_Energy"
    run(energy_entry, [read_frame(next(energy_frames.glob(f"{i:03}-*.png"))) for i in [2, 4, 5, 6, 7, 10]],
        [(570, 377), (479, 1133), (360, 1216), back, back])
    run(gacha, [free], [(305, 922)], success=False)
    run(gacha, [free, result, free], [(305, 922), (359, 1211)], success=False)
    hidden = result.copy()
    hidden[1115:1146, 517:595] = 0
    run(gacha, [free, hidden], [(305, 922)], success=False)
    other_pool = free.copy()
    other_pool[1028:1130, 292:421] = 0
    run(gacha, [other_pool], [], success=False)
    unknown_price = free.copy()
    unknown_price[905:941, 279:333] = 0
    unknown = run(gacha, [unknown_price], [], success=False)
    assert "GachaTicketOnly" not in unknown
    covered = paid.copy()
    covered[903:945, 247:337] = 0
    unclear = run(gacha, [covered], [], success=False)
    assert "GachaTicketOnly" not in unclear


if __name__ == "__main__":
    replay()

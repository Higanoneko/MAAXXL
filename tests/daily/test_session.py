"""培欲。用原生 MaaFramework 回放 9:16 实拍和显式构造的费用反例，不连接设备。"""

import pytest
import json
from pathlib import Path
import subprocess
import sys

import cv2
import jsonc

from tests import ROOT
from tools.measure.session import EVIDENCE, IMAGES, PIPELINE, measure, read, verify_icons


NODES = json.loads(PIPELINE.read_text(encoding="utf-8"))
PLAN = json.loads(PIPELINE.with_name("session_plan.json").read_text(encoding="utf-8"))
PI = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
OPTIONS = PI["option"]


def frame(number):
    return read(next(EVIDENCE.glob(f"{number:02d}-*.png")))


def choose(option, name):
    return next(c["pipeline_override"] for c in OPTIONS[option]["cases"] if c["name"] == name)


@pytest.mark.evidence
def test_measured_session_evidence():
    verify_icons()
    for n in (0, 1, 15, 20, 37, 39, 41, 66, 98):
        settled = measure(frame(n), NODES)
        assert settled["SessionSecondFilm"] >= .97
        assert settled["SessionSecondMargin"] == 2300
    sliding = measure(frame(97), NODES)
    limit = NODES["SessionSecondFilm"]["recognition"]["param"]["threshold"]
    assert sliding["SessionSecondFilm"] < limit < .98 and not sliding["SessionSecondMargin"]
    assert sliding["SessionFirstFill"] >= 4600 > sliding["SessionSecondFill"]
    samples = {n: measure(frame(n), NODES) for n in (21, 22, 23, 26, 31, 35, 36, 38, 40)}
    for number in (23, 26, 31):
        row = samples[number]
        assert row["SessionSelected"] > 2000 and row["SessionMiddleArrow"] > .99
        assert row["SessionConfirmFill"] > 6000
    assert samples[22]["SessionConfirmFill"] == 0
    assert samples[21]["SessionWhiteCost"] > .99
    for number in (36, 38):
        assert samples[number]["SessionWhiteCost"] < .8
        assert samples[number]["SessionRedCost"] > .99
    for number in (35, 40):
        assert min(samples[number][f"Session{side}Stripe"] for side in ("Upper", "Lower")) > 3000


def test_daily_and_xp_are_separate():
    tasks = {t["entry"]: t for t in PI["task"]}
    for name in ("SessionDaily", "SessionXP"):
        task = tasks[name]
        texts = json.loads((ROOT / "assets/i18n/zh_cn.json").read_text(encoding="utf-8"))
        desc = texts[task["description"].removeprefix("$")]
        assert not task["default_check"] and "虹石" in desc and "XP 卡机会" in desc
        for option in task["option"]:
            patch = choose(option, OPTIONS[option]["default_case"])
            for key, fields in patch.items():
                assert all((NODES | PLAN)[key][k] == v for k, v in fields.items()), (key, fields)
    assert NODES["SessionDailyPlay"]["max_hit"] == 1
    assert OPTIONS["XP卡局数"]["default_case"] == "直到满卡"
    assert "XP卡房间" not in OPTIONS
    assert NODES["SessionXP"]["next"] == ["SessionExchangeGem", "SessionXPDecide", "SessionResumeXP"]
    assert [c["name"] for c in OPTIONS["培欲处理"]["cases"]] == [
        "自动选舱抽一次", "第一间抽一次", "第二间抽一次", "第三间抽一次", "只领取"]
    for room, name in enumerate(("自动选舱抽一次", "第一间抽一次", "第二间抽一次", "第三间抽一次")):
        assert choose("培欲处理", name)["SessionPlanBegin"] == {"enabled": True, "attach": {"room": room}}
    assert not NODES["SessionXPLimit"]["enabled"]
    for cap in (1, 3, 5, 10):
        assert choose("XP卡局数", f"{cap} 局") == {
            "SessionXPAttempt": {"max_hit": cap}, "SessionXPLimit": {"enabled": True}}
    for node in ("SessionXPAttempt", "SessionXPPlay", "SessionXPVoucher", "SessionXPGotOne",
                 "SessionXPExchange", "SessionCloseGame", "SessionRound1", "SessionRound2", "SessionRound3"):
        assert "max_hit" not in NODES[node]
    assert "SessionRemaining" in NODES["SessionXPPlay"]["recognition"]["param"]["all_of"]
    assert "SessionFull" not in NODES["SessionXPPlay"]["recognition"]["param"]["all_of"]
    resumed = NODES["SessionAfterVoucher"]
    assert resumed["next"] == ["[Anchor]SessionVoucherGem", "[Anchor]SessionVoucherPlay"]
    assert resumed["on_error"] == []
    for session in ("Daily", "XP"):
        settled = NODES[f"Session{session}GotOne"]
        assert settled["next"] == ["SessionAfterVoucher"] and not settled.get("post_wait_freezes")
        assert settled["anchor"] == {"SessionVoucherGem": f"Session{session}Gem",
                                     "SessionVoucherPlay": f"Session{session}Play"}
        assert resumed["action"] == NODES[f"Session{session}Decide"]["action"]
        nxt = NODES["SessionXPAttempt" if session == "XP" else "SessionDailyDecide"]["next"]
        for guard in ("Gem", "Empty"):
            assert nxt.index(f"Session{session}{guard}") < nxt.index(f"Session{session}Play")
        assert nxt.index(f"Session{session}Gem") < nxt.index(f"Session{session}Exchange")
        play = NODES[f"Session{session}Play"]["recognition"]["param"]
        assert play["all_of"][play["box_index"]] == "SessionCanSpend"
    for i in (1, 2, 3):
        node = NODES[f"SessionRound{i}"]
        assert node["recognition"]["param"]["all_of"] == ["SessionMiddleReady", f"SessionNumber{i}"]
        assert f"SessionRound{i}" not in node["next"]
        assert node["timeout"] >= 45000
    texts = json.loads((ROOT / "assets/i18n/zh_cn.json").read_text(encoding="utf8"))
    key = NODES["SessionXP"]["focus"]["Node.Action.Starting"]["content"]
    assert "虹石" in texts[key.removeprefix("$")]
    assert [p["name"] for p in PI["preset"] for t in p["task"] if t["name"] == "自动抽取XP卡"] == ["特殊功能"]


@pytest.mark.evidence
def test_session_replay():
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", __name__],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=200,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from tests.native_agent import bind_static_inspections
    from probe_pipeline import DEFAULT_RESOURCE, load_bundle, probe

    # 测试独立节点时不执行 enabled，第二间未选中时也应可辨认。
    anchors = {
        "Open": {2, 3, 14, 42}, "ListReady": {0, 1, 15, 20, 37, 39, 41},
        "RoomReady": {21, 36, 38}, "CanSpend": {21}, "Empty": {36, 38}, "Full": {38},
        "Remaining": {21, 36}, "Round1": {23}, "Round2": {26}, "Round3": {31},
        "CloseGame": {35}, "Claim": {20, 37, 39}, "ClaimResult": {40}, "Done": {0, 1, 15, 41},
    }
    images = [next(EVIDENCE.glob(f"{n:02d}-*.png")) for n in range(43)]
    hits = {"Session" + key: set() for key in anchors}
    for row in probe(list(hits), images):
        if row["hit"]:
            hits[row["node"]].add(int(Path(row["image"]).name[:2]))
    assert hits == {"Session" + key: val for key, val in anchors.items()}, hits
    frames = {i: frame(i) for i in (2, 16, 20, 21, 22, 23, 26, 27, 31, 35, 36, 38, 39, 40, 41, 42,
                                   50, 52, 53, 55, 56, 67, 69, 70, 71, 72, 73, 74, 75, 97, 98)}
    controller, tasker = bind_static_inspections(load_bundle(DEFAULT_RESOURCE), [frames[42]], NODES)
    waits = {key: {"timeout": 1150, "rate_limit": 50} for key in [*NODES, *PLAN, "CheckHomepage_Template"]}

    def run(seq, points, *, entry="SessionDailyDecide", patch=None, success=True):
        controller.inputs.clear()
        controller.frame = frames[seq[0]]
        controller.frames = iter(frames[i] for i in seq[1:])
        override = {key: {**v, **(patch or {}).get(key, {})} for key, v in waits.items()}
        if entry == "SessionDailyDecide":
            # 只测进舱后的逻辑。完整的日常入口、先收结算和选舱由 replay_rooms 回放。
            override[entry]["anchor"] = PLAN["SessionPlanBegin"]["anchor"]
        result = tasker.post_task(entry, override).wait().get()
        names = [n.name for n in result.nodes]
        trace = (seq, names, controller.inputs)
        assert result.status.succeeded == success, trace
        assert len(controller.inputs) == len(points), trace
        for (act, x, y), (ex, ey) in zip(controller.inputs, points):
            assert act == "click" and abs(x - ex) < 7 and abs(y - ey) < 6, trace
        if entry == "SessionXP":
            assert not set(names).intersection({"SessionOpen", "SessionPlanList", "SessionLeave",
                                                "NavGoHome", "NavReturn", "CheckHomepage_Template"})
            if success:
                assert names[-1] in {"SessionXPComplete", "SessionXPEmpty", "SessionXPLimit",
                                     "SessionXPGem", "SessionXPStay"}, trace
        elif success:
            assert names[-1] == "AtHomepage_Template", trace
        return names

    portal, back = (122, 1192), (33, 1213)
    use, ok, close, claim = (360, 1211), (360, 909), (360, 910), (452, 1211)
    game = [23, 26, 31, 35]
    clicks = [ok, ok, ok, close]
    only = choose("培欲处理", "只领取")
    xp = "SessionXP"
    existing = choose("XP卡用券兑换", "No")
    # 主页、舱室列表及滑入动画都不是开局凭据，不能自动找舱。
    for wrong in (42, 41, 97, 98):
        run([wrong], [], entry=xp, success=False)
    for next_room in (36, 21):
        trace = run([21, *game, next_room, 39, 40, 41, 42], [use, *clicks, back, claim, close, back])
        assert trace.count("SessionDailyPlay") == 1
    run([38, 39, 40, 41, 42], [back, claim, close, back])
    run([2, 20, 40, 41, 42], [portal, claim, close, back], entry="SessionDaily", patch=only)
    run([42, 41, 42], [portal, back], entry="SessionDaily", patch=only)
    run([16], [], success=False)
    run([21, 22], [use], success=False)
    run([21, 23, 23], [use, ok], success=False)
    run([21, 23, 26, 27], [use, ok, ok], success=False)
    for index in range(4):
        run([*game[index:], 36], clicks[index:], entry=xp, patch=existing)
    run([38], [], entry=xp)
    run([36], [], entry=xp, patch=existing)
    trace = run([21, *game, 21, *game, 36], [use, *clicks, use, *clicks], entry=xp, patch=existing)
    assert trace.count("SessionXPPlay") == trace.count("SessionCloseGame") == 2
    add, buy, cancel, fast = (697, 104), (460, 769), (260, 769), (460, 787)
    trace = run([38, 50, 52, 53, 55, 56, 38, 39, 40, 41, 42],
                [add, buy, cancel, use, fast, close, back, claim, close, back],
                patch=choose("日常用券兑换", "Yes"))
    assert "SessionAccelerate" in trace and not any(n.startswith("SessionRound") for n in trace)
    assert trace.count("SessionDailyVoucher") == trace.count("SessionAfterVoucher") == 1
    assert trace.index("SessionDailyGotOne") < trace.index("SessionAfterVoucher") < trace.index("SessionDailyPlay")
    replenish = [50, 52, 21, *game]
    purchase = [add, buy, cancel, use, *clicks]
    trace = run([36, *replenish, 36, *replenish, 38], [*purchase, *purchase], entry=xp)
    assert trace.count("SessionXPVoucher") == trace.count("SessionAfterVoucher") == trace.count("SessionXPPlay") == 2
    assert trace.count("SessionXPAttempt") == 2
    run([36, 50, 50], [add, buy], entry=xp, success=False)
    trace = run([36, 50, 52, 36], [add, buy, cancel], entry=xp, success=False)
    assert trace.count("SessionXPVoucher") == 1 and "SessionXPPlay" not in trace
    # 67 与 75 是第一间同样三张金边卡。只有 75 的按钮显示加速培欲。
    trace = run([75], [], entry=xp)
    assert "SessionXPComplete" in trace and "SessionXPExchange" not in trace
    for pending in (67, 69):
        trace = run([pending], [], entry=xp, patch=existing)
        assert "SessionXPEmpty" in trace and "SessionXPComplete" not in trace
    unlock = [71, 72, 73, 74, 75]
    unlock_inputs = [(362, 211), (360, 747), (260, 731), (360, 722)]
    for offset in range(4):
        run(unlock[offset:], unlock_inputs[offset:], entry=xp)
    for suffix in (unlock, [75]):
        trace = run([21, *game[:3], *suffix], [use, *clicks[:3], *(unlock_inputs if suffix == unlock else [])], entry=xp)
        assert "SessionDirectUnlock" in trace and "SessionXPComplete" in trace
        assert "SessionXPExchange" not in trace and "SessionCloseGame" not in trace
    run([21, *game[:3], 21], [use, *clicks[:3]], entry=xp, success=False)
    run([21, *game[:3], 75, 41, 42], [use, *clicks[:3], back, back])
    trace = run([21, *game, 36], [use, *clicks], entry=xp, patch=choose("XP卡局数", "1 局"))
    assert "SessionXPLimit" in trace and "SessionXPComplete" not in trace
    assert "SessionXPExchange" not in trace
    # 以下拼接仅用于输入保护与分支验证，绝不作为实机证据。
    almost = frames[105] = frames[67].copy()
    almost[85:120, 606:685] = frames[21][85:120, 606:685]
    almost[1197:1225, 390:443] = frames[21][1197:1225, 390:443]
    trace = run([67, 50, 52, 105, *game, *unlock], [*purchase, *unlock_inputs], entry=xp)
    assert trace.count("SessionXPPlay") == trace.count("SessionXPComplete") == 1
    full = frames[100] = frames[38].copy()
    full[85:120, 606:685] = frames[21][85:120, 606:685]
    full[1197:1225, 390:443] = frames[21][1197:1225, 390:443]
    trace = run([100], [], entry=xp)
    assert "SessionXPComplete" in trace
    run([100, 35, 38, 41, 42], [use, close, back, back])
    # 虹石既测试替换原费用，也测试费用区同时出现两种币。虹石否决优先。
    gem = read(IMAGES / "daily/market_currency_diamond.png")
    for left in (393, 356):
        conflict = frames[101] = frames[21].copy()
        conflict[1200:1220, left:left + 20] = gem
        trace = run([101], [], entry=xp)
        assert "SessionXPGem" in trace
        trace = run([101, 41, 42], [back, back])
        assert "SessionDailyGem" in trace
    for x, y in [(443, 716), (187, 500), (233, 674)]:
        risk = frames[104] = frames[50].copy()
        risk[y:y+20, x:x+20] = gem
        trace = run([36, 104, 36], [add, (199, 769)], entry=xp)
        assert "GemDialogCancel" in trace and "SessionXPVoucher" not in trace
    # 顶栏余额不代表框内费用。遮掉紫券账户后仍需走未知报价的取消，绝不当成紫券。
    risk = frames[104] = frames[50].copy()
    risk[90:110, 560:580] = gem
    trace = run([36, 104, 36], [add, cancel], entry=xp)
    assert "SessionExchangeUnknown" in trace and "SessionExchangeGem" not in trace
    for x, y in [(447, 715), (336, 674), (189, 504), (190, 590), (315, 504), (521, 500)]:
        risk = frames[104] = frames[50].copy()
        risk[y:y+22, x:x+30] = 0
        trace = run([36, 104, 36], [add, cancel], entry=xp)
        assert "SessionExchangeUnknown" in trace
    for y1, y2, x1, x2 in [(87, 117, 617, 672), (1199, 1223, 392, 415), (1199, 1223, 417, 436),
                            (1194, 1228, 285, 382)]:
        damaged = frames[102] = frames[21].copy()
        damaged[y1:y2, x1:x2] = 0
        # 主按钮、费用或余额被遮挡，不得把未知页静默当作已完成。
        for entry in (xp, "SessionDailyDecide"):
            run([102], [], entry=entry, success=False)
    for y1, y2, x1, x2 in [(700, 731, 340, 385), (537, 705, 295, 425), (880, 940, 280, 440)]:
        wrong = frames[103] = frames[23].copy()
        wrong[y1:y2, x1:x2] = 0
        run([103], [], entry=xp, success=False)
    # 同一份 720 基线的 1080×1920 等比还原，Maa 在输入时会换算回设备像素。
    for i in (42, 41):
        frames[i + 200] = cv2.resize(frames[i], (1080, 1920))
    # 重新绑定一个原生控制器，避免沿用上一组的截图缩放比例。
    controller, tasker = bind_static_inspections(load_bundle(DEFAULT_RESOURCE), [frames[242]], NODES)
    run([242, 241, 242], [(183, 1788), (49, 1820)], entry="SessionDaily", patch=only)


if __name__ == "__main__":
    replay()

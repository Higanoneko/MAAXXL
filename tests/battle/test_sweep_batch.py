"""批量速通的计费、剩余名额、奖金动画和红色费用分流。"""
from __future__ import annotations

from dataclasses import replace
import json
import subprocess
import sys

import pytest
from tests import ROOT

sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "agent")]

from battle.sweep import MATERIAL, Panel, energy_roi, number_roi, parse_panel, select_batch, slider_x
from battle.material import verified_cost, verified_standard_cost


def test_batch_cannot_spend_past_any_limit():
    for count in range(1, 100):
        before = 10 * count + 9
        standard = [str(before), "9", "1,001", str(1001 - count)]
        assert verified_standard_cost(standard, count)
        assert not verified_standard_cost(standard, count + 1)
        p = parse_panel("SweepInspect", f"{count}/{count}", str(10 * count), standard)
        assert p and p.available == count
        for limit, reserved in ((1, 1), (2, 1), (5, 4), (12, 2), (2**32 - 1, 1)):
            plan = select_batch(p, limit, reserved, 0)
            assert plan.target == min(count, limit - reserved + 1)
            assert plan.next_limit - reserved == limit - reserved + 1 - plan.target
            assert 1 <= plan.target <= p.available
        assert select_batch(p, 1, 2, 1) is None
        assert select_batch(p, 10, 0, 0) is None
        assert not parse_panel("SweepInspect", f"{count}/{count}", str(before), standard)
        assert not parse_panel("SweepInspect", f"{count+1}/{count}", str(count * 10), standard)
    for origin in MATERIAL:
        for count in (1, 2, 3):
            values = ["120", str(120 - 20*count), "1,002", str(1002-count), "3", str(3-count)]
            assert verified_cost(values, count)
            p = parse_panel(origin, f"{count}/3", str(20*count), values)
            assert p and p.available == 3
            for spent in range(3):
                plan = select_batch(p, 999, 1, spent)
                assert plan.target == 3 - spent
            assert select_batch(p, 999, 1, 3) is None
            for index in range(len(values)):
                for wrong in ("", "-1", "0-1", "3.0", "1,0", "二", "0" + values[index],
                              str(int(values[index].replace(",", ""))+1)):
                    assert not parse_panel(origin, f"{count}/3", str(20*count),
                                           values[:index]+[wrong]+values[index+1:])
    for n in (0, -1, True, 3.5, 4, "1", None):
        assert not verified_cost(["80", "0", "4", "0", "4", "0"], n)
    for ratio in ("1", "0/3", "1/0", "1/03", "1/2/3", "a/3", "2/1", "1/3 ", "1/4"):
        assert parse_panel("StoryHardInspect", ratio, "20", ["20", "0", "2", "1", "1", "0"]) is None


def test_slider_round_trip_and_adjustment_limit():
    panel = Panel("EventFarmInspect", 1, 12, (124, 6551), (114, 6550))
    plan = select_batch(panel, 6, 1, 0)
    assert plan.route == "BatchSlide" and plan.next_limit == 1
    assert select_batch(panel, 35, 1, 0).route == "BatchMax"
    assert select_batch(panel, 1, 1, 0).route == "BatchReady"
    midway = replace(panel, count=5, after=(74, 6546))
    good = replace(panel, count=6, after=(64, 6545))
    assert plan.recheck(midway).recheck(good).ready
    assert plan.recheck(midway).recheck(midway) is None
    assert plan.recheck(good).recheck(good) is None
    for p in (replace(good, origin="SweepInspect"), replace(good, maximum=13),
              replace(good, before=(125, 6551))):
        assert plan.recheck(p) is None
    assert [slider_x(n, 12) for n in (1, 2, 6, 11, 12)] == [227, 251, 347, 467, 491]
    assert [slider_x(n, 3) for n in (1, 2, 3)] == [227, 359, 491]
    assert slider_x(1, 1) == 491
    for n, cap in [(0, 1), (4, 3), (1, 0)]:
        with pytest.raises(ValueError):
            slider_x(n, cap)


def test_digit_box_tracks_the_right_group_after_the_title_moves():
    import numpy as np
    im = np.zeros((1280, 720, 3), dtype=np.uint8)
    area = (248, 662, 307, 31)
    assert number_roi(im, area) is None
    assert number_roi(im[100:], area) is None
    for x in (350, 388, 423, 465):
        im.fill(0)
        im[670:688, x-55:x-20] = 250
        im[670:688, x:x+23] = 250
        im[670:688, x+26:x+38] = 250
        im[690:700, 514:552] = 250
        assert number_roi(im, area) == [x-6, 662, 50, 31]


def test_single_energy_window_never_discards_leading_digits():
    import numpy as np
    frame = np.zeros((1280, 720, 3), dtype=np.uint8)
    area = (220, 493, 125, 42)
    assert energy_roi(frame, area, width=38) is None
    frame[502:520, 318:340] = 255
    assert energy_roi(frame, area, width=44) == [301, 493, 44, 42]
    assert energy_roi(frame, area, width=38) == [307, 493, 38, 42]
    frame[502:520, 305:311] = 255
    assert energy_roi(frame, area, width=38) is None
    assert energy_roi(frame, area, width=44) is None


def test_single_energy_rechecks_only_missing_digits(monkeypatch):
    from custom.reco import material
    names = ["SweepEnergyBalance", "SweepEnergyAfter", "SweepTicketBalance", "SweepTicketAfter"]

    def read(values, single=True):
        answers = iter(values)
        monkeypatch.setattr(material, "node_text", lambda *a, **kw: next(answers))
        return material.read_balances(None, None, names, single=single)

    expected = ["15", "5", "6,630", "6,629"]
    assert read(expected) == expected
    assert read(["", "15", "15", "", "5", "5", *expected[2:]]) == expected
    assert read(["", "15", "16"]) == []
    assert read(["", "15", ""]) is None
    assert read([""], single=False) is None
    assert not parse_panel("EventFarmInspect", "1/1", "10", read(["16", *expected[1:]]))


def test_batch_actions_require_a_verified_dialog_and_do_not_submit():
    base = ROOT / "assets/resource/base/pipeline/battle"
    nodes = json.loads((base / "sweep_batch.json").read_text(encoding="utf8"))
    for key, symbol in (("BatchMax", "BatchMaxIcon"), ("BatchSlide", "BatchKnob")):
        node = nodes[key]
        assert node["recognition"]["param"] == {"all_of": ["BatchDialog", symbol], "box_index": 1}
        assert node["next"] == ["GemDialog", "BatchAdjust", "SweepCancel", "MaterialSweepCancel"]
    for key in ("BatchSelect", "BatchAdjust"):
        assert nodes[key]["attach"] == {"guard": "GemDialog", "routes": ["BatchReady", "BatchMax", "BatchSlide"]}
        assert nodes[key]["next"] == ["GemDialog", "BatchReady", "BatchMax", "BatchSlide"]
        assert nodes[key]["on_error"] == []
    for name in ("sweep", "event_farm"):
        section = json.loads((base / f"{name}.json").read_text(encoding="utf8"))
        for key, node in section.items():
            if key.endswith("CompleteAgain"):
                assert node["max_hit"] == 2 and node["recognition"]["param"]["all_of"] == ["SweepResult"]
                assert not any(k.endswith("Confirm") for k in node["next"])


@pytest.mark.parametrize("position,unit", [("Row", "BattleMaterial"), ("Start", "BattleMaterialStart")])
def test_red_attempts_and_red_energy_have_separate_terminal_paths(position, unit):
    base = ROOT / "assets/resource/base/pipeline/battle"
    nodes = {name: node for f in ("shortage", "farm_count", "sweep", "challenge", "story_daily")
             for name, node in json.loads((base / f"{f}.json").read_text(encoding="utf8")).items()}
    outcomes = {
        "BothLow": ("OneRed", "TwentyRed", "BothLow"),
        "NoAttempts": ("OneRed", "Twenty", "NoAttempts"),
        "NoEnergy": ("One", "TwentyRed", "NoEnergy"),
    }
    targets = []
    for ending, (attempt, energy, message) in outcomes.items():
        key = "BattleMaterial" + position + ending
        targets.append(key)
        node = nodes[key]
        assert node["recognition"]["type"] == "And"
        assert {unit + attempt, unit + energy} <= set(node["recognition"]["param"]["all_of"])
        assert node["next"] == ["WorkshopReturn", "CheckHomepage_Template"] and "action" not in node
        assert node["focus"]["Node.Action.Starting"]["content"] == "$focus.Battle" + message
    if position == "Row":
        assert nodes["BattleMaterialLow"]["next"] == targets
        return

    shortages = ["BattleWorkshopShortage", "BattleGymShortage", "StoryHardShortage"]
    for shortage in shortages:
        assert nodes[shortage]["next"] == targets
        assert "BattleMaterialStartRed" in nodes[shortage]["recognition"]["param"]["all_of"]
    for transition in ("FarmMaterialNoPass", "FarmDeclinePass", "FarmSweepUnavailable",
                       "MaterialSweepComplete", "MaterialSweepCompleteAgain"):
        candidates = nodes[transition]["next"]
        first_resume = next(i for i, n in enumerate(candidates) if n.startswith("[Anchor]"))
        assert all(candidates.index(s) < first_resume for s in shortages)
    for prefix in ("StoryHard", "BattleWorkshop", "BattleGym"):
        prepared = nodes[prefix + "Prepared"]["recognition"]["param"]["all_of"]
        assert {unit + "One", unit + "Twenty"} <= set(prepared)
        start = nodes[prefix + "Start"]["recognition"]["param"]["all_of"]
        assert prefix + "Prepared" in start
        assert "BattleMaterialBudget" in start + prepared


@pytest.mark.evidence
def test_native_batch_selection_and_exit():
    test = subprocess.run([sys.executable, "-X", "utf8", "-m", __name__], cwd=ROOT,
                          capture_output=True, encoding="utf8", errors="replace", timeout=300)
    assert test.returncode == 0, test.stdout[-3000:] + test.stderr[-2000:]

def replay():
    from device import DEFAULT_RESOURCE, load_bundle, register_agent_customs
    from tools.node_reports import battle_summary, sweep_summary
    from tools.measure.startup import LoginSlides
    from tools.measure.sweep import IMAGES, exhausted_panels
    from tools.measure.sweep_batch import R, D, S, read
    from probe_pipeline import Tasker, LoggingLevelEnum

    class Slides(LoginSlides):
        def swipe(self, x1, y1, x2, y2, duration):
            self.inputs.append(["swipe", x1, y1, x2, y2, duration])
            self.frame = next(self.frames, self.frame)
            return True

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    register_agent_customs(resource)
    from tests.native_agent import keep_sweep_timeouts, shorten_static_waits
    shorten_static_waits(resource)
    tasker = Tasker()
    ev = read(R / "56-event-cancel.png")
    ep = read(R / "56-event-preview.png")
    e2 = read(R / "56-event-slider2.png")
    e6 = read(R / "56-event-slider6.png")
    em = read(R / "56-event-max.png")
    result = read(R / "60-gym-batch.png")
    result_early = read(R / "60-gym-batch-frames/027-MaterialSweepComplete.png")
    home = read(R / "61-gym-close.png")
    low = read(D / "90-event-low.png")
    gym = read(R / "57-gym-cancel.png")
    gp = read(R / "57-gym-preview.png")
    g2 = read(R / "57-gym-slider2.png")
    gm = read(R / "57-gym-max.png")
    none = read(R / "61-gym-close-frames/002-BattleGymShortage.png")
    hard0 = read(R / "59-hard-red-frames/016-StoryHardShortage.png")
    stars = read(D.parent / "navigation-20261226/27-event-result.png")
    ctrl = Slides([ev])
    ctrl.set_screenshot_target_short_side(720)
    assert ctrl.post_connection().wait().succeeded and tasker.bind(resource, ctrl)
    fast, top, yes, close, leave, cancel = (267, 1211), (583, 709), (460, 799), (360, 979), (687, 1214), (260, 799)
    start = (483, 1211)
    def slide(x, origin=227):
        return ("swipe", origin, 709, x, 709, 420)

    def run(pictures, actions, *, entry="EventFarmMode", limit=None, count=0, fail=False, reason=None):
        ctrl.frame, ctrl.frames = pictures[0], iter(pictures[1:])
        ctrl.inputs.clear()
        changes = {key: {"timeout": 2100, "rate_limit": 50, "pre_wait_freezes": 0, "post_wait_freezes": 0}
                   for key in resource.node_list if key.startswith(
                       ("Batch", "Sweep", "Farm", "Material", "EventFarm", "BattleGym", "StoryHard", "BattleWorkshop"))}
        keep_sweep_timeouts(changes)
        changes["FlowRetryFirst"] = {"enabled": False}
        if limit is not None:
            changes["FarmReserve"]["max_hit"] = limit
        task = tasker.post_task(entry, changes).wait().get()
        names = [n.name for n in task.nodes]
        trace = (entry, names, ctrl.inputs, actions)
        assert task.status.succeeded != fail, trace
        if not fail:
            assert names[-1] == "AtHomepage_Template", trace
        assert len(ctrl.inputs) == len(actions), trace
        for actual, expected in zip(ctrl.inputs, actions):
            if len(expected) > 2:
                assert tuple(actual) == expected, trace
            else:
                assert actual[0] == "click" and max(abs(a-b) for a, b in zip(actual[1:], expected)) <= 7, trace
        assert not any("Potion" in n or "RefillAccept" in n for n in names)
        summary = sweep_summary(task.nodes)
        if count:
            assert summary and summary["batches"] == [count] and summary["confirm_clicks"] == 1, trace
            assert summary["completed_runs"] == (0 if fail else count), trace
        else:
            assert not summary, trace
        if reason:
            report = battle_summary("BattleGymPreview" if entry == "BattleGymReady" else entry, task.nodes)
            assert report["skip_reason"] == reason and not report["start_clicks"], (report, trace)
        return names

    # 同一计价面板的真实 1→12、1→6、12→2。满格不重复点击，手填上限不能超出。
    run([ev, ep, em, result, low, home], [fast, top, yes, close, leave], count=12)
    run([ev, em, result, low, home], [fast, yes, close, leave], count=12, limit=20)
    run([ev, ep, e6, result, ev, home], [fast, slide(347), yes, close, leave], count=6, limit=6)
    run([ev, em, e2, result, ev, home], [fast, slide(251, 491), yes, close, leave], count=2, limit=2)
    # 输入没送达或落错档，只重调滑块。第二次仍不符即取消，不确认、不改逐场。
    run([ev, ep, e2, e6, result, ev, home], [fast, slide(347), slide(347, 251), yes, close, leave], count=6, limit=6)
    run([ev, ep, ep, ep, ev, home], [fast, top, top, cancel, leave])
    run([ev, ep, e2, e2, ev, home], [fast, slide(347), slide(347, 251), cancel, leave], limit=6)
    run([ev, ep, em, em], [fast, top, yes], count=12, fail=True)
    # 手动篡改任何一个判据都不能产生一次确认。
    for x, y, w, h in [(242, 580, 102, 46), (426, 742, 75, 29), (378, 663, 74, 28),
                       (472, 691, 36, 36), (420, 585, 125, 42), (385, 775, 151, 45)]:
        wrong = em.copy()
        wrong[y:y+h, x:x+w] = 0
        run([ev, ep, wrong, ev, home], [fast, top, cancel, leave])
    gem = em.copy()
    gem[745:765, 410:430] = read(IMAGES / "daily/market_currency_diamond.png")
    assert "GemDialog" in run([ev, ep, gem, ev, home], [fast, top, (199, 799), leave])

    # 结算动画仍在播放时首击只跳过动画。第二击只能点结算完成，不能回到此前的确认。
    names = run([gym, gp, gm, result_early, result, none, home],
                [fast, top, yes, close, close, leave], entry="BattleGymReady", count=3,
                reason="attempts_exhausted")
    assert names.count("MaterialSweepCompleteAgain") == 1
    run([gym, gp, g2, result, gym, home], [fast, slide(359), yes, close, leave],
        entry="BattleGymReady", limit=2, count=2)
    # 预览页变动，批次前值不再一致。一律取消，不能按另一批的价格结算。
    changed = read(R / "60-gym-batch-frames/026-MaterialGymConfirm.png")
    run([gym, gp, changed, gym, home], [fast, top, cancel, leave], entry="BattleGymReady")
    run([hard0, home], [leave], entry="StoryHardReady", reason="attempts_exhausted")
    low_hard = read(S / "12-hard-prepare.png")
    run([low_hard, home], [leave], entry="StoryHardReady", reason="insufficient_energy")
    both = hard0.copy()
    both[1186:1212, 471:530] = low_hard[1186:1212, 471:530]
    run([both, home], [leave], entry="StoryHardReady", reason="insufficient_energy_and_attempts")
    # 批次把票用光后有余力，仍仅打手填名额剩下的一场。这里的两张券取自实拍数字的内存组合。
    last, _ = exhausted_panels(ep)
    def two_tickets(panel):
        copy = panel.copy()
        copy[493:535, 420:545] = last[493:535, 420:545]
        copy[493:535, 493:545] = gp[583:625, 493:545]
        copy[584:626, 420:545] = last[493:535, 420:545] if panel is ep else last[584:626, 420:545]
        return copy
    a, b = two_tickets(ep), two_tickets(e2)
    names = run([ev, a, b, result, ev, stars, home], [fast, slide(251), yes, close, start, leave],
                count=2, limit=3)
    assert names.count("EventFarmLastPass") == names.count("EventFarmFight") == 1
    run([ev, a, b, result, ev, home], [fast, slide(251), yes, close, leave], count=2, limit=2)

    # 仅在完整的速通控件持续缺失时回退。单角被遮住的反例由 test_sweep 覆盖。
    unavailable = ev.copy()
    unavailable[1184:1240, 174:359] = 0
    names = run([unavailable, stars, home], [start, leave], limit=1)
    assert "FarmSweepUnavailable" in names
    blank = gym.copy()
    blank[1184:1240, 174:359] = 0
    names = run([blank, stars, home], [(500, 1200), leave], entry="BattleGymReady", limit=1)
    assert "FarmSweepUnavailable" in names


if __name__ == "__main__":
    replay()

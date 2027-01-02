"""活动复刷：同一任务跨速通和逐场战斗，共用一次续场判断。"""

import pytest
import json
import subprocess
import sys

import jsonc
from tests import ROOT

BASE = ROOT / "assets/resource/base"
PI = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf8"))
NODES = json.loads((BASE / "pipeline/battle/event_farm.json").read_text(encoding="utf8"))
LIMIT = "刷取限制"


def case(key, name):
    return next(c.get("pipeline_override", {}) for c in PI["option"][key]["cases"] if c["name"] == name)


def test_all_farming_paths_use_one_shared_count():
    from tools.pi_input import input_patch
    import pytest

    assert PI["option"][LIMIT]["default_case"] == "当前体力上限"
    assert not case(LIMIT, "当前体力上限") and "max_hit" not in NODES["EventFarmContinue"]
    assert NODES["EventFarmContinue"]["next"][0] == "FarmReserve"
    for key in ("手填刷取场数", "手填素材场数"):
        option = PI["option"][key]
        for limit in ((1, 3, 7, 17, 126) if key == "手填刷取场数" else (1, 2, 3)):
            assert input_patch(option, {"runs": str(limit)}) == {"FarmReserve": {"max_hit": limit}}
        for bad in ("", "00", "0", "9.1", "7e1", "-1", "abc", " 2", "2147483648", True, 3):
            with pytest.raises(ValueError):
                input_patch(option, {"runs": bad})
    with pytest.raises(ValueError):
        input_patch(PI["option"]["手填素材场数"], {"runs": "4"})
    assert {t["entry"] for t in PI["task"] if LIMIT in t.get("option", [])} == {
        "SweepFarmSelected", "StoryFarm", "CheckHomepage_Daily_Event_Battle"}
    for name in ("EventFarmFight", "EventFarmSweepOpen", "EventFarmConfirm", "EventFarmComplete"):
        assert "max_hit" not in NODES[name]
    assert NODES["EventFarmLastPass"]["anchor"] == {"EventFarmResume": "EventFarmFight"}
    assert NODES["EventFarmInspect"]["next"][0] == "GemDialog"
    assert case("日常通关方式", "逐场战斗")["EventFarmMode"] == {"next": ["[JumpBack]FarmFirst", "EventFarmFight"]}


@pytest.mark.evidence
def test_native_event_farming():
    result = subprocess.run([sys.executable, "-m", __name__], cwd=ROOT,
                            capture_output=True, encoding="utf8", errors="replace", timeout=245)
    assert not result.returncode, result.stdout + result.stderr


def replay():
    sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "agent")]
    from custom import register_all
    from tools.measure.startup import bind
    from probe_pipeline import DEFAULT_RESOURCE, LoggingLevelEnum, Tasker, load_bundle, read_frame

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    register_all(resource)
    source = ROOT / "DevDocs/evidence"
    daily = source / "daily-20261227"
    ready, panel, done, home, low = [read_frame(next(daily.glob(f"{i:02d}-*.png")))
                                          for i in (4, 9, 10, 2, 90)]
    stars = read_frame(source / "navigation-20261226/27-event-result.png")
    from tests.native_agent import keep_sweep_timeouts, shorten_static_waits
    shorten_static_waits(resource)
    controller, tasker = bind(resource, [ready])

    def run(frames, actions, *, manual=False, limit=None, success=True, entry="EventFarmMode", finish="AtHomepage_Template"):
        controller.frame, controller.frames = frames[0], iter(frames[1:])
        controller.inputs.clear()
        overrides = {key: {"timeout": 1600, "rate_limit": 60, "post_wait_freezes": 0,
                           "pre_wait_freezes": 0} for key in resource.node_list
                     if key.startswith(("EventFarm", "Batch", "Sweep", "Farm", "CheckHomepage_Template"))}
        keep_sweep_timeouts(overrides)
        overrides["FlowRetryFirst"] = {"enabled": False}
        for k, patch in case("日常通关方式", "逐场战斗" if manual else "速通").items():
            overrides.setdefault(k, {}).update(patch)
        if limit is not None:
            from pi_input import input_patch
            overrides.update(input_patch(PI["option"]["手填刷取场数"], {"runs": str(limit)}))
        result = tasker.post_task(entry, overrides).wait().get()
        names = [n.name for n in result.nodes]
        trace = (names, controller.inputs)
        assert result.status.succeeded == success, trace
        assert len(controller.inputs) == len(actions), trace
        for (kind, x, y), (cx, cy) in zip(controller.inputs, actions):
            assert kind == "click" and abs(cx-x) <= 7 and abs(cy-y) <= 7, trace
        if success:
            assert names[-1] == finish, trace
        return names

    fast, confirm, close, cancel = (267, 1211), (460, 799), (360, 979), (260, 799)
    start, repeat, leave = (483, 1211), (267, 1211), (687, 1214)
    one = [fast, confirm, close]
    # 多次重新核对的旧边界用每批仅能选一场的真实 1/1 面板。另测单批八场。
    singleton = read_frame(next(daily.glob("103-*.png")))
    maximum = read_frame(daily / "07-event-max.png")
    from tools.measure.sweep_batch import single_low_confidence
    from maa.context import ContextEventSink
    from maa.event_sink import NotificationType

    weak = single_low_confidence()
    names = run([ready, weak, done, ready, home], one+[leave], limit=1)
    assert names.count("EventFarmConfirm") == names.count("FarmReserve") == 1
    assert not {"BatchSlide", "BatchMax", "EventFarmFight", "SweepCancel"}.intersection(names)

    # NextList.Starting 已经截图。选量、确认前各遮住两帧，第三帧才给出完整面板。
    unread = singleton.copy()
    unread[493:535, 220:345] = 0

    class PanelFrames(ContextEventSink):
        def __init__(self):
            self.rounds = []
            self.review = unread
            self.settled = singleton

        def on_node_next_list(self, context, noti_type, detail):
            if noti_type != NotificationType.Starting:
                return
            if detail.name == "BatchReady":
                controller.frame = self.review
            if detail.name in ("EventFarmInspect", "EventFarmReview"):
                self.rounds.append((detail.name, detail.round))
                if detail.round == 2:
                    controller.frame = self.settled

    gaps = PanelFrames()
    sink_id = tasker.add_context_sink(gaps)
    names = run([ready, unread, done, ready, home], one+[leave], limit=1)
    assert names.count("EventFarmConfirm") == names.count("FarmReserve") == 1
    assert gaps.rounds == [(node, i) for node in ("EventFarmInspect", "EventFarmReview") for i in (1, 2, 3)]
    # 核价时切到另一个费用同样合理的 1/1 窗口，必须立即取消。
    gaps.rounds.clear()
    gaps.review = weak
    names = run([ready, singleton, ready, home], [fast, cancel, leave], limit=1)
    assert "SweepCancel" in names and gaps.rounds == [("EventFarmInspect", 1), ("EventFarmReview", 1)]
    gaps.rounds.clear()
    gaps.settled = unread
    assert "SweepCancel" in run([ready, unread, ready, home], [fast, cancel, leave], limit=1)
    assert gaps.rounds == [("EventFarmInspect", i) for i in (1, 2, 3)]
    tasker.remove_context_sink(sink_id)
    run([ready, panel, maximum, done, low, home], [fast, (583, 709), confirm, close, leave])
    run([ready, singleton, done, ready, singleton, done, ready, home], one*2+[leave], limit=2)
    run([ready, stars, ready, stars, low, home], [start, repeat]*2+[leave], manual=True)
    run([ready, stars, home], [start, leave], manual=True, limit=1)
    run([ready, stars]*11+[low, home], [start, repeat]*11+[leave], manual=True)
    run([ready, singleton, done]*11+[low, home], one*11+[leave])
    # 票有数千张。用同一确认框上的数字 1 和 0 合成最后一张票，不伪造费用核对结果。
    from tools.measure.sweep import exhausted_panels
    last, empty = exhausted_panels(panel)
    names = run([ready, last, done, ready, stars, home], one+[start, leave], limit=2)
    assert "EventFarmLastPass" in names and names.count("FarmReserve") == 2
    run([ready, last, done, ready, home], one+[leave], limit=1)
    run([ready, last, done, ready, stars, ready, stars, low, home], one+[start, repeat]*2+[leave])
    run([ready, empty, ready, stars, home], [fast, cancel, start, leave], limit=1)
    gem = empty.copy()
    import cv2
    gem[745:765, 410:430] = cv2.imread(str(BASE / "image/daily/market_currency_diamond.png"))
    assert "GemDialog" in run([ready, gem, ready, home], [fast, (199, 799), leave])
    for bad in (read_frame(daily / "06-event-two.png"), read_frame(daily / "07-event-max.png")):
        bad[741:772, 410:510] = panel[741:772, 410:510]  # 多场却显示一场总价
        assert "SweepCancel" in run([ready, bad, ready, home], [fast, cancel, leave])
    missing = ready.copy()
    missing[1192:1233, 459:546] = 0
    run([missing], [], manual=True, success=False)
    run([ready, panel, panel], [fast, confirm], limit=1, success=False)
    for name in ("08-forest-zero", "33-forest-88-result"):
        result = read_frame(source / f"challenge-20261227/{name}.png")
        run([ready, result], [start], manual=True,
            finish="BattleZeroStars" if "zero" in name else "BattleTwoStars")


if __name__ == "__main__":
    replay()

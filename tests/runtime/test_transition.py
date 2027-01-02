"""原生回放校验重试路径。模拟画面只在记录到点击时变化，无设备连接。"""

import subprocess
import sys
from types import SimpleNamespace

import pytest
from tests import ROOT

if __name__ == "__main__":
    sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "tools")]

from utils.transition import FAILURE, INTERNAL, RECLICKS, RETRIES, locate, recovery_patch, safe_click


def history(*names):
    return [SimpleNamespace(name=key, completed=bool(key)) for key in names]


def clickable(**overrides):
    return {"recognition": {"type": "And"}, "action": {"type": "Click",
            "param": {"target_method": "Center"}}, **overrides}


def test_nested_jumpback_keeps_effective_candidates_and_order():
    data = {
        "Entry": {"next": ["Deny", "[JumpBack]Outer", "OK"]},
        "Outer": {"next": [{"jump_back": True, "name": "SessionOpen"},
                          {"anchor": True, "name": "Configured"}, "Finish"]},
        "SessionOpen": clickable(),
    }
    # 返回的是最内层调用者，保留原来的 PI 覆盖、跳回及锚点。
    transition = locate("Entry", history("Entry", "Outer", "SessionOpen", "", *RETRIES), data.get)
    assert transition.source == "Outer"
    assert transition.candidates == ("[JumpBack]SessionOpen", "[Anchor]Configured", "Finish")
    assert transition.reenter == "SessionOpen"
    data["Finish"] = {}
    transition = locate("Entry", history("Entry", "Outer", "SessionOpen", "Finish"), data.get)
    assert transition.source == "Entry" and transition.reenter is None
    assert transition.candidates == ("Deny", "[JumpBack]Outer", "OK")


def test_missing_or_failed_business_action_never_becomes_a_successor():
    data = {"Entry": {"action": {"type": "Custom"}, "next": ["Commit"]}}
    failed = history("Entry")
    failed[0].completed = False
    with pytest.raises(ValueError):
        locate("Entry", failed, data.get)
    with pytest.raises(ValueError):
        locate("Entry", history("Entry"), lambda _: {})
    with pytest.raises(ValueError):
        locate("Entry", history("Entry"), lambda _: {"next": [RETRIES[0]]})
    assert locate("Entry", history(""), data.get).candidates == ("Entry",)


def test_dynamic_click_copies_and_resets_anchor_and_waits():
    wait = {"time": 240, "target": [0, 1175, 720, 80], "timeout": 2000}
    anchors = {"SessionGameReturn": "SessionLeave"}
    data = {"SessionDailyFirst": clickable(anchor=anchors, post_wait_freezes=wait,
                                             next=["SessionDailyDecide"], timeout=15000),
            "SessionRound3": clickable(next=["SessionCloseGame"], timeout=55000)}
    for index, name in enumerate(data):
        trans = locate(name, history(name), data.get)
        patch = recovery_patch(trans, index, data.get)
        assert patch[RETRIES[index]]["next"] == data[name]["next"] + [RECLICKS[index]]
        node = patch[RECLICKS[index]]
        assert node["recognition"]["param"]["all_of"] == [name]
        assert node["anchor"] == (anchors if not index else {})
        assert node["post_wait_freezes"] == (wait if not index else 0)
        assert node["timeout"] == (4500 if not index else 55000)
        data[name]["enabled"] = False
        with pytest.raises(ValueError):
            recovery_patch(trans, index, data.get)


@pytest.mark.parametrize("name", [
    "SessionXPVoucher", "SessionDailyVoucher", "SessionXPPlay", "SessionDailyPlay", "SessionAccelerate",
    "SessionClaim", "SweepConfirm", "BattleWorkshopStart", "BattleGymStart", "DailyMarketBuyClick", "EventMarketPay",
    "MaterialWorkshopConfirm", "MaterialGymConfirm", "StoryHardConfirm", "StoryHardStart", "StoryNormalStart",
    "TowerClimbStart", "TowerAdvance",
    "SkipStoryConfirm", "SkipEventStoryConfirm", "StoryBattleSkipConfirm",
    "NextLevel_Auto_Main_Story", "NextLevel_Auto_Event_Story", "NextLevel_Auto_Battle_Only",
    "StartBattle_Auto_Event_Story", "StartBattleCheckIfAtBattleLevel_Auto_Battle_Only",
    "DailyMarketBuyFreeClick", "WorkMarketBuyClick", "WorkDispatch", "WorkAutoClaim", "StartBattle_Auto_Main_Story",
    "WorkAutoMatch", "WorkAutoConfirm", "DispatchSubmit", "ClickFreeGacha", "GachaReveal", "GuildSignConfirm",
    "NavGuildSignClose", "RollSausageEnergy", "ClickGetEnergy", "SausageRewardClose", "SausageResultReturn",
])
def test_never_retry_submissions_even_if_click_matches(name):
    assert not safe_click(name, clickable())


def test_cannot_turn_redirected_click_into_reentry():
    for fields in ({"enabled": False}, {"inverse": True}, {"repeat": 2}, {"recognition": {"type": "DirectHit"}}):
        assert not safe_click("SessionRound1", clickable(**fields))
    for param in ({"target": [1, 2]}, {"target_offset": [1, 0, 0, 0]}, {"target_method": "Random"}):
        node = clickable()
        node["action"]["param"].update(param)
        assert not safe_click("SessionRound1", node)
    assert not safe_click("DispatchOpenRow", clickable())
    assert not safe_click("DispatchOpenRow", clickable(recognition={"type": "Custom", "param": {
        "custom_recognition": "Other"}}))


def test_slow_polls_keep_time_for_three_frames_without_repeating_a_submission():
    data = {"DispatchSubmit": clickable(next=["DispatchScan"]),
            "WorkAutoOpen": clickable(next=["WorkAutoInspect"])}
    for key in data:
        transition = locate(key, history(key), data.get)
        for ms, expected in ((180, 4500), (2600, 7800), (9000, 15000)):
            patch = recovery_patch(transition, 0, data.get, poll_ms=ms)
            assert patch[RETRIES[0]]["timeout"] == expected
            if key == "DispatchSubmit":
                assert patch[RETRIES[0]]["next"] == ["DispatchScan"] and RECLICKS[0] not in patch
            else:
                assert patch[RECLICKS[0]]["timeout"] == expected


@pytest.mark.evidence
@pytest.mark.parametrize("binding", ["local", "server"])
def test_native_transition_replay(binding):
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", __name__, binding],
                            cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=200)
    assert result.returncode == 0, result.stdout[-3500:] + result.stderr[-1500:]


def replay(resource, controller, tasker):
    from tools.measure.startup import FIRST_DAY
    from tools.measure.work_visit import basic_quota_frames
    from tools.replay.reports import work_visits
    from probe_pipeline import read_frame

    base = ROOT / "DevDocs/evidence/daily-20261227"
    frames = {n: read_frame(next(base.glob(f"{n:02d}-*.png"))) for n in
              (4, 9, 16, 20, 21, 22, 23, 26, 31, 35, 36, 41, 42, 50, 55, 75)}
    work = base.parent / "assistant-20261226"
    for num, suffix in ((85, "preview"), (86, "entry"), (89, "claim"), (90, "after")):
        frames[num] = read_frame(work / f"{num}-work-{suffix}.png")
    frames[85] = frames[85].copy()
    frames[85][68:104, 118:263] = 0
    frames[96] = read_frame(base.parent / "ci-pipelines-20261227/07b-empty-2.png")
    frames[100] = read_frame(base.parent / "navigation-20261226/14-three-star.png").copy()
    frames[100][904:944, 534:574] = 0
    # 半数模式先核实本轮权益。用 8 号未开通月卡的实拍补齐旧打工录屏缺少的前段。
    prefix = basic_quota_frames()
    frames.update({path: read_frame(path) for path in prefix})
    frames.update({key: read_frame(path) for key, path in FIRST_DAY.items()})
    signed = base.parent / "routines-20261228/26-login-retry-frames"
    frames.update({path.stem: read_frame(path) for path in signed.glob("*.png")})
    short = {key: {"timeout": 480, "rate_limit": 50, "post_wait_freezes": 0}
             for key in resource.node_list if key.startswith(("Flow", "DailyLogin", "Session", "CheckHomepage_Template",
                                                             "WorkAuto", "QuestCloseReward", "BattleSingle",
                                                             "Sweep", "EnergyEnough_"))}

    def run(seq, clicks, *, entry="SessionDaily", success=True, disabled=()):
        if entry == "WorkAuto":
            seq = prefix + seq
            clicks += len(prefix)
        controller.frame = frames[seq[0]]
        controller.inputs.clear()
        controller.frames = iter(frames[n] for n in seq[1:])
        overrides = {k: dict(v) for k, v in short.items()}
        # 只领模式验证从主页进入的可复按动作。进行中的三轮出牌通过当前舱入口继续。
        if entry == "SweepFarmSelected":
            overrides["FarmReserve"] = {"max_hit": 1}  # 单次确认后始终停留原面板
        overrides["SessionXPExchange"]["enabled"] = 50 in seq
        for name in (*disabled, "SessionPlanBegin"):
            overrides[name]["enabled"] = False
        result = tasker.post_task(entry, overrides).wait().get()
        names = [n.name for n in result.nodes]
        trace = (seq, names, controller.inputs)
        assert result.status.succeeded == success, trace
        assert len(controller.inputs) == clicks, trace
        if entry == "WorkAuto":
            assert [n for n in names if n.startswith("WorkQuota")] == [
                "WorkQuotaStart", "WorkQuotaMall", "WorkQuotaTab", "WorkQuotaPage", "WorkQuotaBack"
            ], trace
            assert names.index("WorkQuotaBack") < names.index("WorkAutoOpen"), trace
            assert not {"PassUpperClaim", "PassLowerClaim"}.intersection(names), trace
        if not success:
            assert names[-1] == FAILURE and not result.nodes[-1].completed, trace
            assert [n for n in names if n in RETRIES] == list(RETRIES), trace
        return names

    # 首次点击丢失后只能再点一次新定位的首格。收据、已领页和主页来自历史实领。
    tail = ["003-RewardPopupClose_Daily", "004-DailyLoginRewardClose", "005-Main"]
    names = run(["timeout", "retry1", *tail], 5, entry="Startup")
    assert [name for name in names if name] == [
        "Startup", "DailyLoginReward", "DailyLoginRewardReview", "DailyLoginRewardRetry",
        "RewardPopupClose_Daily", "DailyLoginRewardClose", "Main",
    ]
    assert controller.inputs[1:3] == [["click", 207, 602], ["click", 205, 506]]
    names = run(["timeout", "retry1", "retry2"], 3, entry="Startup", success=False)
    assert names.count("DailyLoginRewardRetry") == 1 and not set(names).intersection(RECLICKS)

    # 仍是主页时可复按定位针。已进入列表后不得重开，领奖键无论是否变灰都要等到收据。
    for retries in (1, 2):
        names = run([85] * (1 + retries) + [86, 89, 96, 85], 4 + retries, entry="WorkAuto")
        assert names.count("WorkAutoOpen") == names.count("WorkAutoInspect") == 1
        assert names.count("WorkAutoClaim") == names.count("WorkAutoAfterReceipt") == 1
        assert names.count("WorkBoardCleared") == names.count("NavReturn") == 1
        assert work_visits(names) == []  # 入口重试仍是一次进页。队列应接受原生记录。
        assert [n for n in names if n in RECLICKS] == list(RECLICKS[:retries])
        pins = controller.inputs[len(prefix):len(prefix) + 1 + retries]
        assert pins == [["click", 659, 469]] * (1 + retries)
    run([85], 3, entry="WorkAuto", success=False)
    for after in (86, 90):
        names = run([85, 86, after], 2, entry="WorkAuto", success=False)
        assert names.count("WorkAutoClaim") == 1
        assert not {*RECLICKS, "WorkDispatch", "DispatchSubmit"}.intersection(names)
    assert set(run([85, 96, 85], 2, entry="WorkAuto")).isdisjoint(INTERNAL)

    disabled = ("SessionDailyFirst", "SessionDailySecond")
    for retries in (1, 2):
        names = run([42] * (1 + retries) + [41, 42], 2 + retries, disabled=disabled)
        assert [n for n in names if n in RECLICKS] == list(RECLICKS[:retries])
    # 两次复按后仍未进入即失败，同一 Tasker 的下一项可继续，不能继承上项的临时覆盖。
    run([42], 3, success=False, disabled=disabled)
    assert set(run([42, 41, 42], 2, disabled=disabled)).isdisjoint(INTERNAL)
    run([16], 0, entry="SessionXP", success=False)
    run([41], 0, entry="SessionXP", success=False)
    # 每个独立回合都模拟一次点击丢失，仍按三回合各确认一张处理。
    names = run([21, 23, 23, 26, 26, 31, 31, 35, 36], 8, entry="SessionXP")
    assert names.count(RECLICKS[0]) == 3 and names[-1] == "SessionXPEmpty"
    run([21, 23], 4, entry="SessionXP", success=False)
    run([21, 23, 22], 2, entry="SessionXP", success=False)
    # 已扣费或可能扣费的提交永不复按，即使画面始终停在同一按钮。
    for seq, count, entry in (([36, 50], 2, "SessionXP"), ([21], 1, "SessionXP"),
                              ([4, 9], 2, "SweepFarmSelected"), ([42, 20], 2, "SessionDaily"),
                              ([100], 0, "BattleSingleResult")):
        names = run(seq, count, entry=entry, success=False, disabled=disabled if entry == "SessionDaily" else ())
        assert not set(names).intersection(RECLICKS), (seq, names)
    assert run([75], 0, entry="SessionXP")[-1] == "SessionXPComplete"


def retry_navigation(controller, tasker):
    from probe_pipeline import read_frame

    evidence = ROOT / "DevDocs/evidence"
    guild = evidence / "guild-20261229"
    challenge = evidence / "routines-20261228/59-workshop-red-frames"
    # 真实页面模拟入口点击丢失，停在目标页，核对两次定位和一次补点。
    for entry, before, after, destination in (
        ("GuildOpenWish", guild / "03-lobby.png", guild / "04-wish.png", "GuildPoolCardLoaded"),
        ("GuildOpenPool", guild / "04-wish.png", guild / "05-pool-panel.png", "GuildPoolLoaded"),
        ("GuildOpenEscape", guild / "16-return.png", guild / "17-escape.png", "GuildEscapePageLoaded"),
        ("GuildOpenContribution", guild / "17-escape.png", guild / "18-escape-panel.png", "GuildEscapeLoaded"),
        ("BattleChallengeFromHome", next(challenge.glob("004-*.png")), next(challenge.glob("006-*.png")),
         "BattleChallengeOpen"),
    ):
        controller.frame = read_frame(before)
        controller.frames = iter([controller.frame, read_frame(after)])
        controller.inputs.clear()
        patch = {entry: {"timeout": 350}, destination: {"next": [], "action": {"type": "DoNothing"}},
                 RETRIES[0]: {"timeout": 600}}
        result = tasker.post_task(entry, patch).wait().get()
        names = [n.name for n in result.nodes if n.name]
        assert result.status.succeeded and names == [entry, RETRIES[0], RECLICKS[0], destination], (entry, names)
        assert len(controller.inputs) == 2 and controller.inputs[0] == controller.inputs[1]


def slow_capture(controller, tasker):
    from time import sleep
    import numpy as np
    from maa.context import ContextEventSink
    from maa.event_sink import NotificationType
    from probe_pipeline import read_frame

    # 模拟设备取图延迟。恢复窗口原本只够一帧，第二帧才回到主页。
    evidence = ROOT / "DevDocs/evidence"
    home = read_frame(evidence / "routines-20261228/26-login-retry-frames/005-Main.png")
    blank = np.zeros_like(home)

    class Delayed(ContextEventSink):
        source = ""
        retries = 0

        def on_node_pipeline_node(self, context, noti_type, detail):
            if noti_type == NotificationType.Starting:
                self.source = detail.name

        def capture(self):
            if self.source in ("Startup", RETRIES[0]):
                sleep(.32)
            if self.source == RETRIES[0]:
                self.retries += 1
            return home if self.retries >= 2 else blank

    delayed = Delayed()
    tasker.add_context_sink(delayed)
    controller.screencap = delayed.capture
    controller.inputs.clear()
    result = tasker.post_task("Startup", {
        "Startup": {"timeout": 130, "rate_limit": 0, "next": ["Main"]},
        RETRIES[0]: {"timeout": 130, "rate_limit": 0},
        "Main": {"post_wait_freezes": 0},
    }).wait().get()
    names = [n.name for n in result.nodes if n.name]
    assert result.status.succeeded and names == ["Startup", RETRIES[0], "Main"], (names, delayed.retries)
    assert len(controller.inputs) == 1


if __name__ == "__main__":
    import numpy as np
    from tests.native_agent import add_battle_replays, registered, shorten_static_waits
    from tools.measure.startup import bind
    from probe_pipeline import Tasker, LoggingLevelEnum, DEFAULT_RESOURCE, load_bundle

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    bundle = load_bundle(DEFAULT_RESOURCE)
    add_battle_replays(bundle)
    shorten_static_waits(bundle)
    player, tasker = bind(bundle, [np.zeros((1280, 720, 3), dtype=np.uint8)])
    with registered(bundle, "server" in sys.argv[1:], events=SimpleNamespace(player=player, tasker=tasker)):
        replay(bundle, player, tasker)
        retry_navigation(player, tasker)
        slow_capture(player, tasker)

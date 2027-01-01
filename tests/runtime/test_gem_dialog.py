"""虹石保护只在指定流程触发。构造图、真实弹窗与替换费用的画面分别验证。"""

from __future__ import annotations

import json
import subprocess
import sys

import cv2
import numpy as np
import pytest

from tools.paths import EVIDENCE, ROOT
from tools.pipeline_nodes import load_pipeline

BASE = ROOT / "assets/resource/base"
NODES = load_pipeline(BASE / "pipeline")


def test_cost_areas_have_one_guard_before_any_commit():
    for prefix in ("Daily", "XP"):
        for step in ("Exchange", "InspectExchange"):
            assert NODES[f"Session{prefix}{step}"]["next"][0] == "SessionExchangeGem"
        assert NODES[f"Session{prefix}Voucher"]["next"][:2] == ["SessionExchangeRemaining", "SessionExchangeGem"]
    for scene in ("StoryHard", "BattleWorkshop", "BattleGym"):
        for step in ("Ready", "Start", "SweepOpen"):
            assert NODES[scene + step]["next"][0] == "GemDialog"
    for scene in ("StoryHard", "MaterialWorkshop", "MaterialGym", "Sweep", "EventFarm"):
        for step in ("Inspect", "Review", "Confirm"):
            assert NODES[scene + step]["next"][0] == "GemDialog"
    for scene in ("DailyMarketRefreshOpen", "EssenceMarketRefreshOpen", "MarketRefreshPrompt",
                  "MarketRefreshReview", "MarketRefreshCommit", "MarketRefreshReturned"):
        assert NODES[scene]["next"][0] == "MarketRefreshGem"
    for scene in ("DailyMarketBuyClick", "DailyMarketBuyFreeClick", "EssenceMarketBuyClick", "WorkMarketBuyClick",
                  "EventMarketPay", "MarketPanelReady", "MarketPanelVerify"):
        assert not any("Gem" in target for target in NODES[scene].get("next", []))
    assert NODES["GemDialogCancel"]["action"] == {"type": "Click", "param": {"target_method": "Center"}}
    assert NODES["GemDialogCancel"]["on_error"] == []
    assert NODES["GemDialogCancel"]["next"] == ["[Anchor]GemDialogReturn"]
    for source in ("GemDialog", "WorkRefreshGem", "MarketRefreshGem", "SessionPendingGem", "SessionExchangeGem",
                   "SessionExchangeRemaining", "StoryPotionPaidRemainder"):
        node = NODES[source]
        assert "GemDialogReturn" in node["anchor"]
        assert node["next"][-1] == "GemDialogCancel" and node["on_error"] == []


def test_full_screen_matches_must_belong_to_this_dialog():
    from utils.dialog import single_cancel

    frame = (84, 450, 553, 353)
    cancel = (179, 695, 40, 57)
    outside = [(179, 140, 40, 57), (179, 800, 40, 57), (422, 695, 40, 57), (46, 695, 40, 57)]
    assert single_cancel(frame, [cancel, *outside]) == cancel
    assert single_cancel(frame, outside) is None
    assert single_cancel(frame, [(355, 720, 40, 57), (179, 765, 40, 57), (179, 695, 0, 57)]) is None
    assert single_cancel(frame, [cancel, (220, 695, 40, 57)]) is None


def _image(name):
    return cv2.imdecode(np.frombuffer((BASE / "image" / name).read_bytes(), np.uint8), cv2.IMREAD_COLOR)


def _paste(image, pattern, x, y):
    h, w = pattern.shape[:2]
    image[y:y+h, x:x+w] = pattern


def _drawing(top, height, *, payment=True, buttons=1):
    """用已有的无文字图标与人工渐变色画一个框。绝不作为游戏实拍。"""
    screen = np.zeros((1280, 720, 3), np.uint8)
    sky, sea = (219, 0, 199), (139, 221, 0)
    for column in (85, 628):
        screen[top+25:top+height, column:column+7] = np.linspace(sky, sea, height - 25)[:, None]
    screen[top+25:top+32, 85:635] = sky
    screen[top:top+49, 172:548] = sky
    screen[top+height-7:top+height, 85:635] = sea
    _paste(screen, _image("work/auto_header.png"), 144, top - 1)
    _paste(screen, _image("battle/refill_gem.png"), 556, 79)
    if payment:
        _paste(screen, _image("daily/market_currency_diamond.png"), 441, top + height - 128)
    for i in range(buttons):
        _paste(screen, _image("navigation/cancel.png"), 179 + i * 86, top + height - 108)
    return screen


@pytest.mark.parametrize("server", [False, True], ids=["native", "agent"])
def test_dialog_routes(server):
    args = [sys.executable, "-X", "utf8", "-m", __name__]
    if server:
        args.append("--server")
    proc = subprocess.run(args, cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=200)
    assert proc.returncode == 0, (proc.stdout + proc.stderr)[-2600:]


def exercise(resource, live):
    from maa.context import ContextEventSink
    from maa.event_sink import NotificationType
    from tests.native_agent import static_wait_overrides
    from tools.measure.startup import bind

    controller, tasker = bind(resource, [_drawing(250, 450)])
    options = {key: {"timeout": 1100, "rate_limit": 40, "pre_wait_freezes": 0, "post_wait_freezes": 0}
               for key in NODES}
    for name, value in static_wait_overrides(NODES).items():
        options[name].update(value)
    options["FlowRetryFirst"] = {"enabled": False}

    class ChangeAfter(ContextEventSink):
        def on_node_action(self, context, event, detail):
            if event == NotificationType.Succeeded and detail.name == self.trigger:
                self.remaining -= 1
                if self.remaining == 0:
                    controller.frame = self.image

    def run(label, entry, frames, expected, *, ok=True, patch=None, change=None, allow=()):
        controller.frame, controller.frames = frames[0], iter(frames[1:])
        controller.inputs.clear()
        if change:
            swap = ChangeAfter()
            swap.trigger, swap.remaining, swap.image = change
            handle = tasker.add_context_sink(swap)
            assert handle is not None
        try:
            job = tasker.post_task(entry, {**options, **(patch or {})}).wait()
        finally:
            if change:
                tasker.remove_context_sink(handle)
        if change:
            assert swap.remaining == 0, label
        names = [n.name for n in job.get().nodes if n.name]
        clicks = [tuple(data[1:]) for data in controller.inputs]
        print(json.dumps(dict(case=label, trace=names, inputs=controller.inputs, success=job.succeeded),
                         ensure_ascii=False), flush=True)
        assert job.succeeded == ok and len(clicks) == len(expected), (label, names, clicks)
        for point, target in zip(clicks, expected, strict=True):
            if len(target) == 2:
                assert point == target, (label, point, target)
            else:
                # 市集入口及刷新图标使用 Maa 的框内随机点击。取消始终核对精确位置。
                x, y, w, h = target
                assert x <= point[0] < x + w and y <= point[1] < y + h, (label, point, target)
        assert all(data[0] == "click" for data in controller.inputs)
        blocked = {"MarketRefreshCommit", "SessionDailyVoucher", "SessionXPVoucher", "StoryPotionConfirm",
                   "DispatchSubmit", "WorkAutoConfirm", "StoryHardConfirm", "MaterialGymConfirm", "MaterialWorkshopConfirm"}
        assert not set(names).intersection(blocked.difference(allow))
        return names

    stop = {"CheckHomepage_Template": {"next": []}}
    # #7 挑战菜单上的卡片有足够多的紫色像素，但没有支付框的底边。
    # 用同尺寸色块走真实识别，必须在底边处短路，避免把 60px 标题送进 52px 搜索框。
    from tools.device import _run_reco
    card = np.zeros((1280, 720, 3), np.uint8)
    card[179:379, 104:620] = (219, 0, 199)
    dialog = NODES["DialogFrame"]["recognition"]
    check = _run_reco(tasker, dialog["type"], dialog["param"], card)
    assert not check.hit and check.raw_detail[0]["box"] == [104, 179, 516, 200]
    assert [i["algorithm"] for i in check.raw_detail] == ["ColorMatch", "ColorMatch"]
    for y, h in [(155, 388), (395, 450), (610, 560)]:
        image = _drawing(y, h)
        # 干扰项在屏幕里、弹窗外。取消按钮的绝对位置不固定。
        _paste(image, _image("navigation/cancel.png"), 81, 48)
        trace = run("constructed-shift", "GemDialog", [image], [(199, y + h - 80)], patch=stop)
        assert trace.count("GemDialogCancel") == 1
    for count in (0, 2):
        image = _drawing(338, 506, buttons=count)
        _paste(image, _image("navigation/cancel.png"), 179, 86)
        trace = run("constructed-missing-or-ambiguous", "GemDialog", [image], [], ok=False, patch=stop)
        assert "GemDialogCancel" not in trace
    for case in ("wallet-only", "no-title", "no-foot"):
        image = _drawing(396, 440, payment=case != "wallet-only")
        if case == "no-title":
            image[385:460, 140:210] = 0
        if case == "no-foot":
            # 只抹去下沿，保留虹石和取消键。弹框内部的青绿滑条不能代替底边。
            image[829:836] = 0
            image[621:637, 228:482] = (139, 221, 0)
        run("constructed-" + case, "GemDialog", [image], [], ok=False, patch=stop)
    # 看到虹石后弹框消失或已换成别的框，不能沿用刚才的位置。
    run("constructed-dialog-changed", "GemDialog", [_drawing(350, 480)], [], ok=False,
        change=("GemDialog", 1, _drawing(350, 480, payment=False)), patch=stop)
    if live:
        _real_frames(run)
        # 720 实拍等比放大，再由 Maa 按短边 720 重新采样。中、繁原先会把同一键认成两个候选。
        from tools.probe_pipeline import read_frame

        controller, tasker = bind(resource, [np.zeros((1920, 1080, 3), dtype=np.uint8)])
        for lang in ("cn", "tw", "en", "ja", "ko"):
            screen = read_frame(EVIDENCE / f"routines-20261228/66-{lang}-max-frames/022-SweepCancel.png")
            _paste(screen, _image("daily/market_currency_diamond.png"), 441, 745)
            trace = run("scaled-" + lang, "GemDialog", [cv2.resize(screen, (1080, 1920))],
                        [(299, 1199)], patch=stop)
            assert trace.count("GemDialogCancel") == 1


def _real_frames(run):
    from tools.probe_pipeline import read_frame

    def frame(relative):
        return read_frame(EVIDENCE / relative)

    def charged(original, x, y, *, large=False):
        image = original.copy()
        _paste(image, _image("battle/refill_gem.png" if large else "daily/market_currency_diamond.png"), x, y)
        return image

    home = frame("daily-20261227/42-home.png")
    refill = frame("potion-20261231/05-refill.png")
    # 真实无药框用作缺次数弹窗的异布局对照。各关卡替换图标的测试不代表实际耗尽次数。
    scenes = [
        ("StoryHard", "story-daily-20261227/57-hard-sweep-preview-frames/011-StoryHardReady.png",
         "story-daily-20261227/57-hard-sweep-preview.png"),
        ("BattleGym", "refresh-20261227/26-gym.png", "refresh-20261227/27-gym-sweep.png"),
        ("BattleWorkshop", "refresh-20261227/23-workshop.png", "refresh-20261227/24-workshop-sweep.png"),
    ]
    for scene, ready_path, panel_path in scenes:
        ready, panel = frame(ready_path), frame(panel_path)
        for kind, popup, point in [
            ("fee", charged(panel, 442, 744), (199, 799)),
            ("attempts", charged(panel, 438, 496, large=True), (199, 799)),
            ("other-layout", refill, (199, 816)),
        ]:
            trace = run(scene + "-" + kind, scene + "Ready", [ready, popup, ready, home],
                        [(267, 1211), point, (687, 1214)])
            assert trace.count("GemDialogCancel") == 1 and scene + "Start" not in trace
            assert trace[-1] == "AtHomepage_Template"
        # 出击后才出现另一种补次数页面，也不能重复出击。
        trace = run(scene + "-manual", scene + "Start", [ready, refill, ready, home],
                    [(500, 1200), (199, 816), (687, 1214)])
        assert trace.count(scene + "Start") == trace.count("GemDialogCancel") == 1

    zero = frame("daily-20261227/36-zero.png")
    exchange = frame("daily-20261227/50-play-add.png")
    for style, popup, point in [
        ("same-layout", charged(exchange, 443, 716), (199, 769)),
        ("other-layout", refill, (199, 816)),
    ]:
        trace = run("session-" + style, "SessionXP", [zero, popup, zero], [(697, 104), point])
        assert trace[-1] == "SessionXPStay" and trace.count("GemDialogCancel") == 1

    trace = run("pending-session", "SessionDaily", [charged(exchange, 443, 716), zero, home],
                [(199, 769), (687, 1214)])
    assert "SessionPendingGem" in trace and trace[-1] == "AtHomepage_Template"

    # 最后一券已到账，下一份报价变成虹石。沿用房间的开局判断，不会再次兑换。
    credited = charged(frame("daily-20261227/52-ticket-success.png"), 443, 716)
    playable = frame("daily-20261227/21-card-room.png")
    trace = run("session-credited", "SessionXP", [zero, exchange, credited, playable],
                [(697, 104), (460, 769), (199, 769), (359, 1211)],
                allow=("SessionXPVoucher",), patch={"SessionXPPlay": {"next": []}})
    assert trace.count("SessionXPVoucher") == trace.count("GemDialogCancel") == trace.count("SessionXPPlay") == 1
    assert "SessionExchangeRemaining" in trace

    board = frame("dispatch-20261226/23-board.png")
    daily = frame("market-20261230/03-daily-refresh.png")
    # 缺少打工刷新付费框。把真实市集刷新框放在打工列表的暗色背景上。
    work = cv2.convertScaleAbs(board, alpha=.35)
    work[443:808, 80:640] = charged(daily, 441, 669)[443:808, 80:640]
    trace = run("work-refresh", "WorkAuto", [work, board, home], [(199, 723), (33, 1212)])
    assert trace.count("WorkRefreshGem") == trace.count("GemDialogCancel") == 1
    rewards = frame("refresh-20261227/17-work-confirm-frames/002-WorkAutoConfirm.png")
    trace = run("work-reward", "WorkAuto", [charged(rewards, 366, 716, large=True)], [])
    assert trace[-1] == "WorkAutoRewardPreview"

    market = "market-20261230/"
    frames = [frame(market + name + ".png") for name in (
        "00-start", "02-daily", "04-daily-back", "06-essence-list",
        "09-essence-refresh", "08-essence-back", "16-back-home",
    )]
    start, shelf, after, shards, shuffle, after_shards, done = frames
    for scene, sequence, options in [
        ("DailyMarket", [start, shelf, charged(daily, 444, 671), after, done],
         {"pick_discount_金酒铃": True}),
        ("EssenceMarket", [start, shelf, shards, charged(shuffle, 444, 671), after_shards, done],
         {"pick_tier_M": True, "pick_tier_L": True, "pick_tier_XL": True}),
    ]:
        expected = [(88, 973, 40, 36), (647, 360, 42, 41), (199, 723), (31, 1212)]
        if scene == "EssenceMarket":
            expected.insert(1, (312, 1159, 51, 48))
            expected[-1] = (29, 1212)
        trace = run(scene + "-refresh", scene + "Refresh", sequence, expected,
                    patch={scene + "Config": {"attach": options}})
        assert trace.count("MarketRefreshStopped") == trace.count("GemDialogCancel") == 1
        assert trace.count(scene + "RefreshOpen") == 1 and trace[-1] == "AtHomepage_Template"

    # 第一轮核券、取消查看、买完名单后再次开窗。已授权本轮扣券，提交前突然换价。
    archive = EVIDENCE / market
    record = json.loads((archive / "20-one-shuffle-override.json").read_text(encoding="utf-8-sig"))
    ids = record["EssenceMarketConfig"]["attach"]["xxl_ids"].split(",")
    settings = {"EssenceMarketConfig": {"attach": {"pick_shard_" + i: True for i in ids}},
                "EssenceMarketRefresh": record["EssenceMarketRefresh"]}

    def captured(index):
        path, = (archive / "20-one-shuffle-frames").glob(f"{index:03d}-*.png")
        return read_frame(path)

    conflict = charged(captured(20), 404, 612)
    seq = [captured(i) for i in (3, 7, 8, 12, 15, 18, 15)] + [done]
    expected = [(88, 973, 40, 36), (312, 1159, 51, 48), (647, 360, 42, 41),
                (257, 725), (647, 360, 42, 41), (199, 723), (0, 1174, 87, 76)]
    trace = run("market-changed-before-submit", "EssenceMarketRefresh", seq, expected,
                patch=settings, change=("MarketRefreshReview", 2, conflict))
    assert trace.count("MarketRefreshReview") == 2 and trace.count("MarketRefreshStopped") == 1
    assert trace[-1] == "AtHomepage_Template"


def replay(server, *, live):
    sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "tools")]
    from tests.native_agent import registered
    from tools.measure.startup import LoggingLevelEnum, Tasker, load_bundle

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(BASE)
    with registered(resource, server, "Flow.WaitStable"):
        exercise(resource, live)


if __name__ == "__main__":
    replay("--server" in sys.argv, live=(EVIDENCE / "potion-20261231/05-refill.png").exists())

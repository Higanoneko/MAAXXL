"""用历史实拍模拟加载途中换价、换商品、按钮失效。控制器只记录内存输入。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from time import monotonic

from tools.paths import EVIDENCE, ROOT

SAMPLES = EVIDENCE / "stability-20261230"
MORNING = EVIDENCE / "refresh-20261227/02-morning-frames"
FRAMES = {
    "moving": SAMPLES / "27-pass-read-only-frames/004-WorkQuotaPage.png",
    "settled": SAMPLES / "27-pass-read-only-frames/005-WorkQuotaBack.png",
    "free": MORNING / "04-CheckHomepage_Gacha/004-ClickFreeGacha.png",
    "ticket": SAMPLES / "09-free-gacha-frames/007-GachaTicketOnly.png",
    "claim": EVIDENCE / "routines-20261228/35-real-extended-frames/02-CheckHomepage_Mail/007-GetMailReward.png",
    "empty": SAMPLES / "07-mail-frames/007-MailNothingToClaim.png",
    "list": MORNING / "05-DailyMarket/009-DailyMarketPick.png",
    "shuffle": MORNING / "05-DailyMarket/012-DailyMarketBuyFreeClick.png",
    "energy": EVIDENCE / "navigation-20261226/03-free-panel.png",
    "paid": EVIDENCE / "daily-market/panel-quantity-5of5.png",
    "work": EVIDENCE / "work-market-20261226/historical-work-5of5.png",
    "play": EVIDENCE / "daily-20261227/21-card-room.png",
    "got": EVIDENCE / "daily-20261227/52-ticket-success.png",
    "spent": EVIDENCE / "daily-20261227/36-zero.png",
    "voucher": EVIDENCE / "daily-20261227/50-play-add.png",
    "event": EVIDENCE / "daily-20261227/04-event-prepare.png",
    "low": EVIDENCE / "daily-20261227/90-event-low.png",
    "hard": EVIDENCE / "story-daily-20261227/57-hard-sweep-preview-frames/011-StoryHardReady.png",
    "limit": EVIDENCE / "routines-20261228/59-hard-red-frames/016-StoryHardShortage.png",
}


def replay(server=False, entries=()):
    sys.path.insert(0, str(ROOT / "tools"))
    import cv2
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from device import DEFAULT_RESOURCE, WaitEvents, load_bundle
    from tests.native_agent import registered
    from tools.measure.market_payments import button_samples
    from tools.measure.startup import LoginSlides
    from tools.probe_pipeline import read_frame

    images = {key: read_frame(path) for key, path in FRAMES.items()}
    images["missing"] = dict(button_samples())["no_right"]
    # 用已知虹石图标在内存中构造费用突变，绝不改写实拍。
    gem = cv2.imread(str(ROOT / "assets/resource/base/image/daily/market_currency_diamond.png"))
    images["synthetic_gem"] = images["voucher"].copy()
    images["synthetic_gem"][716:736, 443:463] = gem
    images["room_gem"] = images["play"].copy()
    images["room_gem"][1200:1220, 393:413] = gem
    Tasker.set_stdout_level(LoggingLevelEnum.Off)

    class Changes(LoginSlides):
        # 在市集里由真实选品动作建立 pending_item。只在点开商品后开始切换面板。
        before, after = "ticket", "free"
        initial, repeat = None, False
        started = None

        def screencap(self):
            if self.initial and not self.inputs:
                return images[self.initial]
            now = monotonic()
            if self.started is None:
                self.started = now
            elapsed = now - self.started
            phase = int(elapsed / 0.57) % 2 if self.repeat else int(elapsed >= 0.57)
            return images[self.after if phase else self.before]

    resource = load_bundle(DEFAULT_RESOURCE)
    with registered(resource, server, action="Flow.WaitStable"):
        controller = Changes([images["ticket"]])
        controller.set_screenshot_target_short_side(720)
        tasker = Tasker()
        assert controller.post_connection().wait().succeeded and tasker.bind(resource, controller)
        sink = WaitEvents()

        def run(entry, before, after, result, repeat=False):
            controller.inputs.clear()
            sink.waits.clear()
            controller.before, controller.after, controller.repeat = before, after, repeat
            # 需要前置点击时，从按钮真实待点的帧开始，到记录首个输入后才开启变帧时钟。
            controller.initial = {"DailyMarketPick": "list", "SessionDailyGotOne": "got",
                                  "SessionXPGotOne": "got"}.get(entry)
            controller.started = None
            # 截断已判定的出口。页面识别、等待参数、超时策略、重新截图均沿用正式配置。
            if controller.initial == "list":
                patch = {
                    "DailyMarketConfig": {"attach": {"buy_discount": False, "buy_coin": False}},
                    "MarketPanelVerify": {"next": []}, "MarketPanelCancel": {"next": []},
                }
                gate = "MarketPanelReady"
            else:
                patch = {key: {"next": []} for key in (
                    "GachaTicketOnly", "ClickFreeGacha", "GetMailReward", "MailNothingToClaim",
                    "SessionDailyPlay", "SessionDailyGem", "SessionXPGem",
                    "SessionXPPlay", "SessionXPVoucher", "GemDialogCancel", "BattleEnergyLow",
                    "BattleMaterialStartNoAttempts", "StoryHardMode", "StartBattle_Auto_Event_Story",
                    "WorkQuotaBack", "WorkQuotaUnclear", "WorkQuotaRecover")}
                if entry == "SessionXPDecide":
                    patch["SessionXPExchange"] = {"enabled": False}
                gate = "SessionAfterVoucher" if controller.initial == "got" else entry
            job = tasker.post_task(entry, patch).wait()
            names = [step.name for step in job.get().nodes if step.name]
            report = dict(entry=entry, before=before, after=after, repeat=repeat,
                          succeeded=job.succeeded, names=names, inputs=list(controller.inputs),
                          waits=list(sink.waits))
            print(json.dumps(report, ensure_ascii=False), flush=True)
            # Flow.WaitStable 在首轮超时后还有一次补采。持续变帧必须两轮都失败。
            checks = [item for item in sink.waits if item["node"] == gate]
            assert len(checks) == (2 if repeat else 1), report
            assert all(wait["ok"] != repeat for wait in checks), report
            # 标题外的按钮被遮挡时，等待不会重置，必须靠下一张图重验按钮拒绝。
            delay = 0 if after == "missing" or before == "list" else 300
            assert all(wait["elapsed_ms"] >= wait["time_ms"] + delay for wait in checks), report
            assert not set(names).intersection({"DailyMarketBuyClick", "DailyMarketBuyFreeClick",
                                                "MarketMaxClick"}), report
            if controller.initial == "got":
                assert controller.inputs[:1] == [["click", 260, 769]], report
                assert not set(names).intersection({"SessionDailyExchange", "SessionXPExchange",
                                                    "SessionDailyVoucher", "SessionXPVoucher",
                                                    "SessionXPAttempt"}), report
            if result is None:
                assert not job.succeeded and len(controller.inputs) == int(bool(controller.initial)), report
                assert not set(names).intersection({"ClickFreeGacha", "GachaTicketOnly"}), report
            else:
                assert job.succeeded and names[-1] == result, report
                expected = int(bool(controller.initial)) + int(result in {
                    "ClickFreeGacha", "GetMailReward", "MarketPanelCancel", "GemDialogCancel",
                    "WorkQuotaBack", "SessionDailyPlay", "SessionXPPlay"})
                assert len(controller.inputs) == expected, report
                if result in ("SessionDailyPlay", "SessionXPPlay"):
                    assert controller.inputs[-1] == ["click", 359, 1211], report
                if result == "WorkQuotaBack":
                    click, = controller.inputs
                    assert click[0] == "click" and abs(click[1] - 33) <= 3 and abs(click[2] - 1212) <= 3
                if result == "GemDialogCancel":
                    assert controller.inputs == [["click", 199, 769]], report
                if result == "MarketPanelCancel":
                    assert controller.inputs[-1] == ["click", 259, 811], report
            return report

        cases = [
            ("WorkQuotaPage", "moving", "settled", "WorkQuotaBack"),
            ("GachaInspect", "free", "ticket", "GachaTicketOnly"),
            ("GachaInspect", "ticket", "free", "ClickFreeGacha"),
            ("GachaInspect", "ticket", "free", None, True),
            ("MailInspect", "claim", "empty", "MailNothingToClaim"),
            ("MailInspect", "empty", "claim", "GetMailReward"),
            ("SessionXPDecide", "play", "spent", "SessionXPEmpty"),
            ("SessionXPInspectExchange", "voucher", "synthetic_gem", "GemDialogCancel"),
            ("SessionDailyGotOne", "spent", "play", "SessionDailyPlay"),
            ("SessionXPGotOne", "spent", "play", "SessionXPPlay"),
            ("SessionDailyGotOne", "play", "room_gem", "SessionDailyGem"),
            ("SessionXPGotOne", "play", "room_gem", "SessionXPGem"),
            ("SessionXPGotOne", "play", "spent", None, True),
            ("CheckIsBattle_Auto_Event_Story", "event", "low", "BattleEnergyLow"),
            ("StoryHardReady", "hard", "limit", "BattleMaterialStartNoAttempts"),
            ("DailyMarketPick", "list", "shuffle", "MarketPanelVerify"),
            ("DailyMarketPick", "energy", "shuffle", "MarketPanelVerify"),
            ("DailyMarketPick", "shuffle", "paid", "MarketPanelCancel"),
            ("DailyMarketPick", "shuffle", "work", "MarketPanelCancel"),
            ("DailyMarketPick", "shuffle", "missing", "MarketPanelCancel"),
            ("DailyMarketPick", "shuffle", "energy", "MarketPanelCancel", True),
        ]
        unknown = set(entries) - {case[0] for case in cases}
        if unknown:
            raise ValueError(f"没有回放样本的入口 {sorted(unknown)}")
        with sink.monitor(tasker):
            return [run(*case) for case in cases if not entries or case[0] in entries]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", action="store_true")
    parser.add_argument("--entry", action="append", default=[], help="仅重放指定入口，可多次指定")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = replay(args.server, args.entry)
    if args.out:
        args.out.write_text(json.dumps({"server": args.server, "cases": result}, indent=2,
                                        ensure_ascii=False) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()

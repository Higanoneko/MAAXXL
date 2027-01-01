"""离线测量市集货架与购买流程。保留正式等待时长，所有输入仅推进内存截图。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

from maa.define import LoggingLevelEnum
from maa.event_sink import NotificationType
from maa.tasker import Tasker

from tools.device import DEFAULT_RESOURCE, WaitEvents, load_bundle
from tools.measure.market_replay import Replay, daily_checks, frame, shard_checks, sold_work_shelf
from tools.paths import EVIDENCE, ROOT


def daily_idle(run):
    """商务护照 18 格，仅领免费，免费格已售罄。"""
    folder = EVIDENCE / "gacha-skip-20261229"
    settings = {"DailyMarketConfig": {"attach": {"buy_discount": False, "buy_coin": False}}}
    frames = [folder / key for key in ("11-market.png", "12-market-bottom.png", "14-market-return.png")]
    nodes = run("daily-idle", "DailyMarket", frames, settings, start=folder / "10-home.png")
    assert nodes.count("DailyMarketSwipe") == 1 and nodes.count("DailyMarketPick") == 2
    assert "MarketPanelReady" not in nodes and nodes[-1] == "AtHomepage_Template"


def shards_idle(run):
    settings = {"EssenceMarketConfig": {"attach": {"pick_tier_" + tier: True for tier in ("M", "L", "XL")}}}
    nodes = run("shards-idle", "EssenceMarket", [2, 6, 16], settings)
    assert nodes.count("EssenceMarketPick") == 1 and "MarketPanelReady" not in nodes
    assert nodes[-1] == "AtHomepage_Template"


def work_preview(run):
    folder = EVIDENCE / "assistant-20261226"
    nodes = run("work-preview", "WorkMarket", [2, folder / "62-work-top.png", folder / "63-work-bottom.png", 16],
                {"WorkMarketConfig": {"attach": {"buy_work": False, "allow_scroll": True}}})
    assert nodes.count("WorkMarketSwipe") == 1 and "MarketPanelReady" not in nodes


def work_sold(run, *, before=False):
    settings = {"WorkMarketConfig": {"attach": {"buy_work": True, "pick_work_金酒铃": True, "pick_work_虹石": True}}}
    frames = [2, sold_work_shelf()]
    if before:
        frames.append(EVIDENCE / "assistant-20261226/63-work-bottom.png")
    nodes = run("work-sold", "WorkMarket", [*frames, 16], settings)
    assert nodes.count("WorkMarketSwipe") == int(before) and "MarketPanelReady" not in nodes
    assert nodes.count("WorkMarketPick") == 1 + int(before) and nodes[-1] == "AtHomepage_Template"


def work_order(run):
    folder = EVIDENCE / "work-market-20261226"
    shelf, one, five = (folder / f"historical-work{suffix}.png" for suffix in ("", "-1of5", "-5of5"))
    # 第一格规格不符取消，第二格点最大再确认。实拍缺少奖励层，截断在模拟提交处。
    settings = {"WorkMarketConfig": {"attach": {"buy_work": True, "allow_scroll": False, "pick_work_金酒铃": True}},
                "WorkMarketBuyClick": {"next": []}}
    nodes = run("work-order", "WorkMarket", [0, 2, shelf, five, shelf, one, five, five], settings, start=shelf)
    assert nodes.count("MarketPanelCancel") == nodes.count("WorkMarketBuyClick") == 1
    assert nodes[-1] == "WorkMarketBuyClick"


SCENES = {
    "idle": daily_idle, "sold": work_sold, "fragments": shards_idle,
    "work": work_preview, "daily": daily_checks, "shards": shard_checks, "order": work_order,
}


class Timeline(WaitEvents):
    def __init__(self):
        super().__init__()
        self.steps = []

    def on_node_action(self, context, noti_type, detail):
        super().on_node_action(context, noti_type, detail)
        if noti_type == NotificationType.Succeeded:
            self.steps.append((detail.name, time.perf_counter()))


def measure(replay, scene, *, before=False):
    def run(label, entry, frames, settings, *, start=0):
        # 磁盘读取排除在计时外。保留标题稳定、核价、领取回执和返回的真实流程。
        images, initial = [frame(item) for item in frames], frame(start)
        timeline = Timeline()
        with timeline.monitor(replay.tasker):
            begin = time.perf_counter()
            nodes = replay.run(label, entry, images, settings, start=initial)
            elapsed = time.perf_counter() - begin
        steps = []
        previous = begin
        for name, finished in timeline.steps:
            steps.append({"node": name, "ms": round((finished - previous) * 1000)})
            previous = finished
        report.update(replay.records[label], elapsed_ms=round(elapsed * 1000), steps=steps, waits=timeline.waits)
        return nodes

    report = {"scene": scene}
    if before and scene == "sold":
        work_sold(run, before=True)
    else:
        SCENES[scene](run)
    return report


def package_idle_queue(client, resource, *, before: bool):
    """使用包内解释器和资源连续跑三个市集。首项只领免费，其余按同一购买配置。"""
    assert client.connect() and "DailyMarket.PickAction" in client.custom_action_list
    replay = Replay(resource)
    records = [measure(replay, scene, before=before) for scene in ("idle", "sold", "fragments")]
    for record in records:
        assert record["nodes"][-1] == "AtHomepage_Template" and record["success"]
        assert not any(n.endswith("BuyClick") or n == "MarketRefreshCommit" for n in record["nodes"])
    return dict(entry="MarketTiming", adb=False, before=before, scenes=records, succeeded=True,
                elapsed_ms=sum(r["elapsed_ms"] for r in records))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--server", action="store_true", help="使用独立 AgentServer")
    parser.add_argument("--before", type=Path, help="载入旧项目的资源和 AgentServer。sold 场景以仍需翻页的旧版为基线")
    parser.add_argument("--scenes", nargs="+", choices=SCENES, default=list(SCENES))
    args = parser.parse_args()
    if args.before and not args.server:
        parser.error("--before 只用于 --server")
    sys.path.insert(0, str(ROOT / "tools"))
    from tests.native_agent import registered

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    agent_root = args.before.resolve() if args.before else ROOT
    with args.out.open("x", encoding="utf-8") as out:
        for scene in args.scenes:
            # 每个场景单独启动 AgentServer，避免相同历史截图命中前一场的图片缓存。
            # 当前资源可能带有旧 Agent 尚未注册的识别，必须与各自版本配套。
            resource = load_bundle(agent_root / DEFAULT_RESOURCE.relative_to(ROOT))
            replay = Replay(resource)
            with registered(resource, args.server, "DailyMarket.PickAction", agent_root=agent_root, events=replay):
                row = measure(replay, scene, before=bool(args.before))
            info = {"server": args.server, "before": bool(args.before), **row}
            print(json.dumps(info, ensure_ascii=False), file=out, flush=True)
            print(scene, row["elapsed_ms"], "ms", flush=True)


if __name__ == "__main__":
    main()

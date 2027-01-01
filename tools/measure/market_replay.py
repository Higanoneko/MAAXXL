"""用已保存的市集画面跑 MaaFramework。只绑定内存控制器，不能向设备发送输入。"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import sys

from tools.paths import ROOT, EVIDENCE

sys.path.insert(0, str(ROOT / "agent"))
from maa.define import LoggingLevelEnum
from maa.tasker import Tasker
from tools.device import DEFAULT_RESOURCE, load_bundle, register_agent_customs, wait_for_task
from tools.probe_pipeline import OfflineController, read_frame

S = EVIDENCE / "market-20261230"
CONVERSION = EVIDENCE / "essence-conversion-20261231" / "appeared.png"


@dataclass(frozen=True)
class DelayedPopup:
    """刚切到精华市集先露出货架，下一次截图起持续显示提示，直到收到点击。"""
    shelf: int
    popup: int | Path


def frame(name):
    if isinstance(name, int):
        path, = S.glob(f"{name:02d}-*.png")
        return read_frame(path)
    if isinstance(name, Path):
        return read_frame(name)
    return name


def sold_work_shelf():
    """按 03:23 的三格售罄记录构造对照。实拍已有两格金酒铃售罄，仅替换虹石的售罄状态。"""
    import cv2
    from market.infra.layout import visible_grid

    top = frame(EVIDENCE / "assistant-20261226/62-work-top.png")
    layout = visible_grid(top)
    sold, gem = layout.cells[1], layout.cells[4]
    assert sold.row == gem.row == 0
    y = layout.row_price_top(gem.row)
    art = top[gem.y:y, gem.x:gem.x + gem.w]
    art[:] = cv2.convertScaleAbs(art, alpha=.47)
    bottom = gem.y + gem.h
    top[y:bottom, gem.x:gem.x + gem.w] = top[y:bottom, sold.x:sold.x + gem.w]
    return top


class Player(OfflineController):
    def get_features(self):
        return 0

    def screencap(self):
        if isinstance(self.frame, DelayedPopup):
            before, self.frame = frame(self.frame.shelf), frame(self.frame.popup)
            return before
        return self.frame

    def click(self, *point):
        self.inputs.append(tuple(point))
        if self.frames:
            self.frame = frame(self.frames.pop(0))
            return True
        return False

    swipe = click


class Replay:
    def __init__(self, resource=None, *, initial=0):
        Tasker.set_stdout_level(LoggingLevelEnum.Off)
        self.records = {}
        if resource is None:
            resource = load_bundle(DEFAULT_RESOURCE)
            registered = register_agent_customs(resource)
            assert {"Market.PaymentGuard", "Market.TicketGuard", "Market.Refresh"} <= set(registered)
        self.resource = resource
        self.player, self.tasker = Player(), Tasker()
        self.player.frame = frame(initial)
        assert self.player.post_connection().wait().succeeded and self.tasker.bind(self.resource, self.player)

    def run(self, label, entry, frames, settings=None, *, start=0, success=True):
        player = self.player
        player.frames, player.frame, player.inputs = list(frames), frame(start), []
        assert self.tasker.controller.uuid == "maaxxl-offline"
        job = self.tasker.post_task(entry, settings or {})
        status, _ = wait_for_task(self.tasker, job, 180)
        if status == "timeout":
            raise RuntimeError(f"{label} 回放超时")
        result = job.get()
        nodes = [n.name for n in result.nodes]
        record = dict(label=label, entry=entry, inputs=player.inputs, nodes=nodes,
                      unused=len(player.frames), success=result.status.succeeded)
        self.records[label] = record
        print(json.dumps(record, ensure_ascii=False), flush=True)
        assert result.status.succeeded == success and not player.frames and len(player.inputs) == len(frames), label
        return nodes


def late_conversion(run):
    """两个入口都可能在 PageReady 执行期间弹出结果。没有新截图时仍用早期实拍模拟时序。"""
    popup = CONVERSION if CONVERSION.is_file() else 5
    for entry, shelf in (("EssenceMarket", 6), ("EssenceMarketRefresh", EVIDENCE / "essence-market-5col-a.png")):
        nodes = run(entry + "-late-conversion", entry, [2, DelayedPopup(6, popup), shelf, 16])
        pos = nodes.index("EssenceConversionClose")
        assert nodes[pos-1:pos+2] == ["EssenceMarketPageReady", "EssenceConversionClose", "EssenceMarketPageReady"]
        assert nodes.count("EssenceConversionClose") == 1 and nodes[-1] == "AtHomepage_Template"
        assert "MarketPanelReady" not in nodes and "MarketRefreshPrompt" not in nodes


def first_checks(run):
    normal = {"EssenceMarketConfig": {"attach": {"pick_tier_" + k: True for k in ("M", "L", "XL")}}}
    nodes = run("ordinary", "EssenceMarket", [2, 5, 6, 16], normal)
    assert "EssenceConversionClose" in nodes and "MarketPanelReady" not in nodes
    late_conversion(lambda label, entry, frames: run(label, entry, frames, normal))
    set_up = {**normal, "EssenceMarketRefresh": {"attach": {"ticket_reserve": 53}}}
    nodes = run("at-ticket-floor", "EssenceMarketRefresh", [2, 6, 9, 8, 16], set_up)
    assert "MarketRefreshCancel" in nodes and "MarketRefreshCommit" not in nodes
    settings = {"DailyMarketRefresh": {"attach": {"ticket_reserve": 366}},
                "DailyMarketConfig": {"attach": {"pick_discount_金酒铃": True}}}
    nodes = run("daily-at-ticket-floor", "DailyMarketRefresh", [2, 3, 4, 16], settings)
    assert "MarketRefreshCancel" in nodes and "MarketRefreshCommit" not in nodes
    settings = {"EssenceMarketConfig": {"attach": {"pick_shard_10447": True}},
                "EssenceMarketBuyClick": {"next": []}}
    nodes = run("shard-payment-gate", "EssenceMarket", [2, 6, 7, 7], settings)
    assert nodes[-1] == "EssenceMarketBuyClick"


def captured(index: int, series="20-one-shuffle") -> Path:
    path, = (S / f"{series}-frames").glob(f"{index:03d}-*.png")
    return path


def shard_sequence():
    """整段实录的输入后继帧。使用实录中的授权范围，不导入实机的额外提交次数限制。"""
    original = json.loads((S / "20-one-shuffle-override.json").read_text(encoding="utf-8-sig"))
    # 仅在回放时将旧实录的授权转换为当前图标勾选，不修改历史凭证。
    ids = original["EssenceMarketConfig"]["attach"]["xxl_ids"].split(",")
    config = {"pick_shard_" + i: True for i in ids}
    settings = {"EssenceMarketConfig": {"attach": config},
                "EssenceMarketRefresh": original["EssenceMarketRefresh"]}
    frames = [captured(i) for i in (7, 8, 12, 15, 18, 21, 26, 29, 31, 35, 36, 38, 42, 43, 47)]
    return frames, settings


def shard_checks(run):
    frames, settings = shard_sequence()
    nodes = run("real-shuffle-orders", "EssenceMarketRefresh", frames, settings, start=captured(3))
    assert nodes.count("MarketRefreshCommit") == 1 and nodes.count("MarketRefreshCancel") == 2
    assert nodes.count("EssenceMarketBuyClick") == nodes.count("MarketRewardClose") == 2
    assert nodes[-1] == "AtHomepage_Template"


def daily_sequence():
    """模拟每日换货。仅在内存里拼接实测两种货架和数字，保留原有的特卖型录图标与报价。"""
    from market.wallet import balance, tickets

    first = frame(EVIDENCE / "gacha-skip-20261229/11-market.png")
    bottom = frame(EVIDENCE / "gacha-skip-20261229/12-market-bottom.png")
    last = frame(EVIDENCE / "navigation-20261226/31-free-sold.png").copy()
    last[80:128, 385:707] = first[80:128, 385:707]
    assert [balance(img, "diamond") for img in (first, bottom, last)] == [1338] * 3

    def catalog(index, count):
        result = frame(3).copy()
        result[89:117, 603:688] = frame(captured(index))[89:117, 603:688]
        assert tickets(result, "sale_catalog") == count
        return result

    before, after = catalog(12, 50), catalog(26, 49)
    config = {"DailyMarketRefresh": {"attach": {"ticket_reserve": 49}},
              "DailyMarketConfig": {"attach": {"buy_coin": False, "pick_discount_金酒铃": True}}}
    return [first, before, first, bottom, first, before, last, after, last, 16], config


def daily_checks(run):
    frames, config = daily_sequence()
    nodes = run("daily-simulated-change", "DailyMarketRefresh", frames, config)
    assert nodes.count("DailyMarketSwipe") == nodes.count("DailyMarketRefreshTop") == 1
    assert nodes.count("MarketRefreshCommit") == 1 and nodes.count("MarketRefreshCancel") == 2
    assert "DailyMarketBuyClick" not in nodes and nodes[-1] == "AtHomepage_Template"


def exercise_package(folder, client, resource, mxu):
    """只接 ZIP 中运行的 AgentServer，所有输入交给内存控制器。"""
    from maa import Library
    from tools.measure.event_replay import exercise_options
    assert client.connect() and client.connected
    assert {"Market.PaymentGuard", "Market.TicketGuard", "Market.Refresh", "EventMarket.View", "EventMarket.Route"} <= set(
        client.custom_action_list + client.custom_recognition_list)
    assert not any((folder / p).exists() for p in ("DevDocs", "config", "userdata"))
    replay = Replay(resource)
    default = {s["entry"]: s["patches"] for s in mxu["defaults"]}

    def client_run(label, entry, frames, variant=None, **kwargs):
        if variant is None:
            patches = default[entry]
        else:
            patches, = [s["patches"] for s in mxu["variants"] if s["entry"] == entry and s["name"] == variant
                        and (variant == "组合" or s["value"] == "No")]
        return replay.run(label, entry, frames, patches, **kwargs)

    nodes = client_run("weekly-stock", "WorkMarket", [2, 11, 12, 16], "兑换打工商品")
    assert nodes.count("WorkMarketSwipe") == 1 and "MarketPanelReady" not in nodes
    nodes = client_run("weekly-sold", "WorkMarket", [2, sold_work_shelf(), 16])
    assert nodes.count("WorkMarketPick") == 1 and nodes[-1] == "AtHomepage_Template"
    assert "WorkMarketSwipe" not in nodes and "MarketPanelReady" not in nodes
    nodes = client_run("ordinary", "EssenceMarket", [2, 5, 6, 16])
    assert "EssenceConversionClose" in nodes and "MarketPanelReady" not in nodes
    late_conversion(client_run)
    for entry, frames in [
        ("DailyMarketRefresh", [EVIDENCE / "stability-20261230/13-market-free-frames/008-DailyMarketPick.png", 16]),
        ("EssenceMarketRefresh", [2, EVIDENCE / "essence-market-5col-a.png", 16]),
    ]:
        nodes = client_run(entry + "-below-floor", entry, frames)
        assert "MarketRefreshPrompt" not in nodes and nodes[-1] == "AtHomepage_Template"

    def combination(label, entry, frames, config, **kwargs):
        return client_run(label, entry, frames, "组合", **kwargs)

    daily_checks(combination)
    shard_checks(combination)
    exercise_options(client_run)
    assert not any((folder / "userdata").rglob("*"))
    return dict(entry="Market", framework=Library.version(), adb=False,
                cases=replay.records, succeeded=True)


def repeat_checks(run):
    """同任务连续换两次货。按 A → B → A 循环，第二次不允许复用 A 的首次扫描结论。"""
    from market.wallet import tickets

    frames, _ = shard_sequence()
    # 49 末位取自 026 的 x=647，8 取自 02 的 x=659。只换上栏一个数字，不改变券种和报价。
    after = frame(captured(26)).copy()
    after[98:111, 647:657] = frame(2)[98:111, 659:669]
    assert tickets(after, "essence_shuffle") == 48
    settings = {"EssenceMarketConfig": {"attach": {"pick_shard_10444": True}},
                "EssenceMarketRefresh": {"attach": {"ticket_reserve": 48}}}
    frames = frames[:8] + [captured(26), captured(15), after, captured(15), 16]
    nodes = run("two-simulated-shuffles", "EssenceMarketRefresh", frames, settings)
    assert nodes.count("MarketRefreshCommit") == nodes.count("MarketRefreshReturned") == 2
    assert nodes.count("MarketRefreshCancel") == 3 and nodes[-1] == "AtHomepage_Template"
    assert "EssenceMarketBuyClick" not in nodes


def safety_checks(run):
    # 清空普通档位和角色后，旧编号不能让刷新任务获得用券许可。
    empty = {"EssenceMarketConfig": {"attach": {"xxl_mode": "search", "xxl_ids": "10425"}}}
    nodes = run("no-icons-no-shuffle", "EssenceMarketRefresh", [], empty, success=False)
    assert "EssenceMarketOpen" not in nodes and "MarketRefreshCommit" not in nodes
    frames, settings = shard_sequence()
    # 换了货，券却没有扣。取消复核框后不买、不再确认。
    nodes = run("missing-debit", "EssenceMarketRefresh",
                frames[:6] + [captured(18), captured(29), 16], settings)
    assert nodes.count("MarketRefreshCommit") == 1 and "EssenceMarketBuyClick" not in nodes
    # 扣了券，但仍停在同一批商品。不能当成新的货架。
    nodes = run("unchanged-stock", "EssenceMarketRefresh",
                frames[:5] + [captured(15), captured(26), captured(15)], settings, success=False)
    assert nodes.count("MarketRefreshCommit") == 1 and "EssenceMarketBuyClick" not in nodes
    # 列表、报告和 UI 都应拒绝串用特卖型录。
    nodes = run("wrong-ticket", "EssenceMarketRefresh", [2, 6, 3, 6, 16], settings)
    assert "MarketRefreshCancel" in nodes and "MarketRefreshCommit" not in nodes
    nodes = run("below-currency-floor", "EssenceMarketRefresh",
                [2, EVIDENCE / "essence-market-5col-a.png", 16], settings)
    assert "MarketRefreshPrompt" not in nodes and "EssenceMarketBuyClick" not in nodes
    # 按钮已点，但没收到奖励层。只允许取消一次和报告失败。
    config = {"EssenceMarketConfig": {"attach": {"pick_shard_10447": True}}}
    nodes = run("lost-order-receipt", "EssenceMarket", [2, 6, 7, 7, 6], config, success=False)
    assert nodes.count("EssenceMarketBuyClick") == nodes.count("MarketCancelUnconfirmed") == 1
    assert "MarketRewardClose" not in nodes


CHECKS = {"first": first_checks, "shard": shard_checks, "daily": daily_checks, "safety": safety_checks, "repeat": repeat_checks}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CHECKS, default="first")
    args = parser.parse_args()
    CHECKS[args.case](Replay().run)


if __name__ == "__main__":
    main()

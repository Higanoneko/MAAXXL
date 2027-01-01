"""在内存控制器对照连续任务、领奖和速通的完整等待。全程不用 ADB。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from time import perf_counter

from maa.define import LoggingLevelEnum
from maa.tasker import Tasker

from tools.device import DEFAULT_RESOURCE, WaitEvents, load_bundle
from tools.node_reports import BATTLE_STARTS, BATTLE_STOPS, sweep_summary
from tools.measure.market_replay import Replay, frame
from tools.paths import EVIDENCE, ROOT


def queue(replay, steps, frames=(), initial=0, *, sweep_count=0):
    player = replay.player
    player.frame, player.frames, player.inputs = frame(initial), [frame(f) for f in frames], []
    timing = WaitEvents()
    with timing.monitor(replay.tasker):
        begin = perf_counter()
        jobs = [replay.tasker.post_task(name, data) for name, data in steps]
        results, nodes = [], []
        for job in jobs:
            detail = job.wait().get()
            assert job.succeeded, (detail.entry, [n.name for n in detail.nodes], player.inputs)
            current = detail.nodes
            results.append([node.name for node in current])
            nodes.extend(current)
        elapsed = round((perf_counter() - begin) * 1000)
    profile = timing.times.report(nodes, timing.waits, "succeeded", battle=steps[0][0].startswith("Battle"),
                                  starts=BATTLE_STARTS, stops=BATTLE_STOPS)
    if sweep_count:
        # 对齐同一笔速通的每个节点。可以区分画面等待、金额 OCR 与返回导航的波动。
        names = {node.node_id: node.name for node in nodes}
        profile["intervals"] = [
            {"node": names.get(record.node_id, ""), "ms": round(record.elapsed_ns / 1_000_000, 1)}
            for record in timing.times.records
        ]
    print(json.dumps(dict(nodes=results, inputs=player.inputs, elapsed_ms=elapsed, timing=profile),
                     ensure_ascii=False), flush=True)
    assert not player.frames and len(player.inputs) == len(frames)
    assert profile["interval_count"] >= len(nodes) and not profile["unfinished"], profile
    if sweep_count:
        summary = sweep_summary(nodes)
        assert summary["confirm_clicks"] == 1 and summary["completed_runs"] == sweep_count, summary
    return results


def home(replay):
    for first in ("Main", "AtHomepage_Template"):
        a, b, c = queue(replay, [(first, {}), ("TaskStartHome", {}), ("TaskStartHome", {})])
        assert a == [first] and b == ["TaskStartHome", "QueueHome"], (a, b)
        assert c[-1] == "AtHomepage_Template" and "QueueHome" not in c
    # 末节点不是主页，或者当前帧出现阻塞，决不能跳过恢复。
    for previous, current in [({"Main": {"next": ["CheckHomepage_Template"]},
                                 "CheckHomepage_Template": {"next": []}}, {}),
                              ({}, {"QueueHomeBlocked": {"recognition": {"type": "DirectHit"}}})]:
        a, b = queue(replay, [("Main", previous), ("TaskStartHome", current)])
        assert b[-1] == "AtHomepage_Template" and "QueueHome" not in b


def markets(replay, *, separate=False, baseline=False):
    from tools.measure.market_replay import sold_work_shelf

    daily = EVIDENCE / "gacha-skip-20261229"
    steps = [
        ("DailyMarket", {"DailyMarketConfig": {"attach": {"buy_discount": False, "buy_coin": False}}}),
        ("WorkMarket", {"WorkMarketConfig": {"attach": {
            "buy_work": True, "pick_work_金酒铃": True, "pick_work_虹石": True,
        }}}),
        ("EssenceMarket", {"EssenceMarketConfig": {"attach": {
            "pick_tier_" + tier: True for tier in ("M", "L", "XL")
        }}}),
    ]
    frames = [daily / "11-market.png", daily / "12-market-bottom.png", sold_work_shelf(), 5, 6, 16]
    if separate or baseline:
        frames[3:3] = [16, 2]
        frames[2:2] = [16, 2]
    if separate and not baseline:
        for name, settings in steps:
            settings["QueuePageEnd"] = {"enabled": False}
            settings["QueueHome"] = {"enabled": False}
    results = queue(replay, steps, frames, daily / "10-home.png")
    a, b, c = results
    assert a.count("DailyMarketSwipe") == 1 and b.count("WorkMarketPick") == 1
    assert c.count("EssenceConversionClose") == 1 and c[-1] == "AtHomepage_Template"
    assert all("MarketPanelReady" not in row for row in results)
    if separate or baseline:
        assert all(row[-1] == "AtHomepage_Template" for row in results)
    else:
        assert a[-1] == b[-1] == "QueuePageEnd"
        for path, name in [(b, "WorkMarket"), (c, "EssenceMarket")]:
            assert "QueuePageStart" in path and name + "Open" not in path
            assert path.count(name + "SelectTab") == 1


def short_tasks(replay, baseline):
    """真实帧与测试中相同，保留原等待时间，逐个核实收据和结束状态。"""
    from tools.measure.monthly_pass import EVIDENCE as shop
    from tools.measure.sweep_batch import R

    first = R / "35-real-extended-frames"
    bonus = R / "36-real-resume-frames/03-CheckHomepage_Energy"
    energy = [*(next((first / "03-CheckHomepage_Energy").glob(f"{i:03}-*.png")) for i in (15, 16, 17)),
              first / "03-CheckHomepage_Energy.png",
              *(next(bonus.glob(f"{i:03}-*.png")) for i in (16, 17, 18)), R / "61-gym-close.png"]
    path, = queue(replay, [("CheckHomepage_Energy", {"TaskStartHome": {"enabled": False}})], energy[1:], energy[0])
    assert path.count("RollSausageEnergy") == path.count("SausageRewardClose") == 2
    assert path.count("SausageInspect") == (3 if baseline else 2) and path[-1] == "AtHomepage_Template"

    slides = [shop / (s + ".png") for s in (
        "02-store", "03-month", "33-pass-upper/006-PassReceipt", "34-upper-after",
        "35-pass-lower/004-PassReceipt", "35-pass-lower/007-PassBothDone", "01-current",
    )]
    path, = queue(replay, [("MonthPass", {})], slides, shop / "01-current.png")
    assert path.count("PassReceipt") == 2 and path[-1] == "AtHomepage_Template"
    assert path.count("PassPage") == (3 if baseline else 1)
    gym_batch(replay)


def gym_batch(replay):
    """独立重放健身三场速通，保留全部票数、虹石检查和真实等待。"""
    from tools.measure.sweep_batch import R

    slides = [R / (s + ".png") for s in (
        "57-gym-preview", "57-gym-max", "60-gym-batch-frames/027-MaterialSweepComplete", "60-gym-batch",
        "61-gym-close-frames/002-BattleGymShortage", "61-gym-close",
    )]
    path, = queue(replay, [("BattleGymReady", {})], slides, R / "57-gym-cancel.png", sweep_count=3)
    assert path.count("MaterialSweepCompleteAgain") == 1 and path[-1] == "AtHomepage_Template"


def challenge(replay, baseline):
    """工坊列表无券和准备页无券两条路径。健身仅到列表，菜单用真实工坊返回画面。"""
    old = EVIDENCE / "assistant-20261226"
    routine = EVIDENCE / "routines-20261228"
    red = routine / "59-workshop-red-frames"

    def shot(i):
        return next(red.glob(f"{i:03}-*.png"))

    home, mode, menu = shot(4), shot(6), shot(7)
    back = old / "27-challenge.png"
    gym = old / "28-gym.png"
    stop = {"BattleGymSelect": {"next": []}, "BattleGymStart": {"enabled": False}}
    first = {"BattleWorkshopStart": {"enabled": False}, "BattleWorkshopReady": {"next": []}}
    tasks = [("BattleWorkshopPreview", first), ("BattleGymPreview", stop)]
    # 只用已实测的红色「1」替换准备页对应的白色数字。名单、项目、券种均沿用原帧。
    empty = frame(old / "25-workshop-prepare.png").copy()
    source = frame(routine / "61-gym-close-frames/003-BattleMaterialStartNoAttempts.png")
    empty[1209:1234, 495:527] = source[1209:1234, 495:527]
    for prepared in (False, True):
        frames = [mode, menu]
        if prepared:
            frames.extend([old / "24-workshop-list.png", empty])
        else:
            frames.extend([shot(9), shot(13)])
        if baseline:
            frames.extend([home, mode, menu])
        else:
            if prepared:
                frames.append(old / "26-workshop-back.png")
            frames.append(back)
        frames.append(gym)
        a, b = queue(replay, tasks, frames, home)
        assert "BattleMaterial" + ("Start" if prepared else "Row") + "NoAttempts" in a
        assert b[-1] == "BattleGymSelect" and b.count("BattleGymEnter") == 1
        if baseline:
            assert a[-1] == "AtHomepage_Template" and "BattleChallengeFromHome" in b
        else:
            assert a[-1] == "QueuePageEnd" and "QueuePageStart" in b
            assert a.count("WorkshopPrepareBack") == int(prepared) and a.count("WorkshopListBack") == 1
            assert "BattleChallengeFromHome" not in b
    if not baseline:
        # 单任务绝不因为可能有下一项而留在挑战页。
        a, = queue(replay, tasks[:1], [mode, menu, shot(9), shot(13), home], home)
        assert "WorkshopReturn" not in a and a[-1] == "AtHomepage_Template"
        # 点一次返回后若游戏意外回到主页，使用普通恢复，不再重按。
        for name, start in [("WorkshopPrepareBack", empty), ("WorkshopListBack", shot(13))]:
            path, = queue(replay, [(name, {name: {"timeout": 500}})], [home], start)
            # 原生框架把一次后继识别超时记为空节点。
            assert path == [name, "", "CheckHomepage_Template", "AtHomepage_Template"], path
        live = EVIDENCE / "optimization-20261231/20-challenge-frames"
        if live.is_dir():
            shots = {int(f.name[:3]): f for f in live.glob("*.png")}
            a, b = queue(replay, tasks, [shots[i] for i in (6, 7, 9, 12, 17, 23)], shots[4])
            assert a[-4:] == ["WorkshopReturn", "WorkshopListBack", "WorkshopMenuReady", "QueuePageEnd"]
            assert b[-3:] == ["QueuePageStart", "BattleGymEnter", "BattleGymSelect"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", action="store_true")
    parser.add_argument("--scene", choices=("home", "markets", "separate", "short", "challenge", "gym"), default="home")
    parser.add_argument("--baseline", type=Path, help="对照用的旧版完整项目目录，含 agent 和 assets")
    args = parser.parse_args()
    if args.baseline and (not args.server or args.scene not in {"markets", "short", "challenge", "gym"}):
        parser.error("--baseline 须搭配 --server --scene markets、short、challenge 或 gym")
    sys.path.insert(0, str(ROOT / "tools"))
    from tests.native_agent import registered

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    root = args.baseline.resolve() if args.baseline else ROOT
    resource = load_bundle(root / DEFAULT_RESOURCE.relative_to(ROOT))
    replay = Replay(resource)
    with registered(resource, args.server, events=replay, agent_root=root):
        if args.scene == "home":
            home(replay)
        elif args.scene == "short":
            short_tasks(replay, bool(args.baseline))
        elif args.scene == "gym":
            gym_batch(replay)
        elif args.scene == "challenge":
            challenge(replay, bool(args.baseline))
        else:
            markets(replay, separate=args.scene == "separate", baseline=bool(args.baseline))


if __name__ == "__main__":
    main()

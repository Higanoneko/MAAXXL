"""同一 Tasker 先跑免费日常，再跑扩展日常，验证各任务按实时页面领取或跳过。只能传入离线控制器，不能操作设备。"""

from __future__ import annotations

from pathlib import Path
import time

from tools.node_reports import month_pass_summary
from tools.replay.rewards import energy_frames, localized_tabs, rewards
from tools.measure.daily_rewards import REFRESH, LIVE
from tools.measure.startup import LoginSlides
from tools.measure.work_visit import basic_handover_frames
from tools.probe_pipeline import read_frame
from tools.replay.policy import BLOCKED_NODES, require
from tools.replay.reports import reward_summary, work_visits
from tools.replay_preset import load_plan


def sample(record: str, step: str, *indices: int):
    folder = REFRESH / f"{record}-frames" / step
    for index in indices:
        path, = folder.glob(f"{index:03d}-*.png")
        yield read_frame(path)


def pictures(entry: str, *, repeat: bool):
    """每个任务首帧来自同次采集的起始页，后续每次输入只推进一张。"""
    if entry == "QuestRewards":
        return list(map(read_frame, rewards("repeat" if repeat else "claim")))
    cold = "41-cold-extended"
    morning = "02-morning"
    if repeat:
        later = "99-receipt-extended"
        if entry == "CheckHomepage_Energy":
            return [read_frame(LIVE / "09-energy-home.png")]
        if entry == "CheckHomepage_Gacha":
            home, = sample(later, "02-CheckHomepage_Mail", 7)
            return [home, read_frame(REFRESH / "09-gacha-after.png"), home]
        if entry == "GuildDailyRewards":
            home, lobby, *quests = sample(cold, "06-GuildDailyRewards", 2, 3, 5, 6, 7, 10)
            live = REFRESH.parent / "guild-20261229"
            # 使用已捐满的许愿池和密室，实拍分段拼接到旧的未领奖画面。
            return [home, lobby, *(read_frame(next(live.glob(f"{i:02}-*.png"))) for i in (15, 16, 23, 24)),
                    *quests]
        if entry == "WorkAuto":
            return list(map(read_frame, basic_handover_frames()))
        # 已领的市集和活跃度仍进入检查。公会和培欲此时有可领的奖励。
        steps = {
            "Startup": (later, "01-Startup", 2),
            "CheckHomepage_Mail": (later, "02-CheckHomepage_Mail", 2, 4, 7),
            "DailyMarket": (later, "05-DailyMarket", 2, 5, 8),
            "SessionDaily": (later, "09-SessionDaily", 2, 3, 4, 5, 6, 9),
        }
        return list(sample(*steps[entry]))
    steps = {
        "Startup": (cold, "01-Startup", 2, 3),
        "CheckHomepage_Mail": (cold, "02-CheckHomepage_Mail", 2, 4, 7),
        "DailyMarket": (morning, "05-DailyMarket", 6, 9, 12, 13, 15, 18),
        "SessionDaily": (cold, "09-SessionDaily", 2, 3, 4, 5, 8),
    }
    if entry in ("CheckHomepage_Energy", "CheckHomepage_Gacha"):
        before, *results = sample(morning, "03-CheckHomepage_Energy", 2, 4, 5, 6, 7, 10)
        if entry.endswith("Energy"):
            return [before, *results]
        free, = sample(morning, "04-CheckHomepage_Gacha", 4)
        door, end, ticket = (read_frame(REFRESH / f"{f}.png") for f in
                             ("03-gacha-live", "07-gacha-end", "09-gacha-after"))
        return [results[-1], free, door, end, ticket, results[-1]]
    return list(sample(*steps[entry]))


def bonus_pictures():
    """串接 28 日两次真实领取画面，不依赖设备时间，不修改柜台。"""
    first = REFRESH.parent / "routines-20261228/35-real-extended-frames"
    later = first.parent / "36-real-resume-frames"
    task = "03-CheckHomepage_Energy"

    def frame(folder, index):
        path, = (folder / task).glob(f"{index:03}-*.png")
        return read_frame(path)

    return [*(frame(first, i) for i in (13, 15, 16, 17)), read_frame(first / f"{task}.png"),
            *(frame(later, i) for i in (16, 17, 18, 21))]


def run_step(tasker, ctrl: LoginSlides, entry: str, frames: list, override: dict | list[dict]):
    require(isinstance(ctrl, LoginSlides) and tasker.controller.uuid == "maaxxl-offline", "仅支持内存控制器")
    ctrl.frame, ctrl.frames = frames[0], iter(frames[1:])
    ctrl.inputs.clear()
    job = tasker.post_task(entry, override)
    limit = time.monotonic() + 115
    while not job.done and time.monotonic() < limit:
        time.sleep(0.15)
    if not job.done:
        tasker.post_stop().wait()
        raise RuntimeError(f"{entry} 离线回放超时")
    result = job.get()
    trace = [node.name for node in result.nodes]
    terminal = "Main" if entry == "Startup" else "AtHomepage_Template"
    require(result.status.succeeded and trace[-1] == terminal, f"{entry} 未正常回家 {trace}")
    require(len(ctrl.inputs) == len(frames) - 1 + int(entry == "Startup"),
            f"{entry} 输入次数与场景不符 {ctrl.inputs}")
    require(not BLOCKED_NODES.intersection(trace) and not any(name.startswith("Flow") for name in trace),
            f"{entry} 存在意外跳转 {trace}")
    report = {"entry": entry, "inputs": len(ctrl.inputs), "nodes": trace, "rewards": reward_summary(entry, trace)}
    if entry == "QuestRewards":
        report["month_pass"] = month_pass_summary(result.nodes)
    return report


def run_queue(assets: Path, ctrl: LoginSlides, tasker) -> dict:
    first = {
        "Startup": ["TapToStart"],
        "CheckHomepage_Mail": ["MailNothingToClaim"],
        "CheckHomepage_Energy": ["IntoSausageEnergy", "RollSausageEnergy", "SausageRewardClose", "SausageResultReturn", "SausageClosed"],
        "CheckHomepage_Gacha": ["IntoGacha", "ClickFreeGacha", "GachaReveal", "CloseGachaResult", "GachaDrawConfirmed"],
        "DailyMarket": ["DailyMarketBuyFreeClick", "MarketRewardClose"],
        "SessionDaily": ["SessionClaim", "SessionClaimResult"],
        "QuestRewards": ["QuestOpenRegular", "QuestDailyClaim", "QuestDailyChest60Confirmed",
                         "QuestDailyFinalLocked", "QuestWeeklyClaim", "QuestWeeklyFinalClaimed",
                         "QuestMilestonesDone", "PassBothDone", "QuestEventClaim", "QuestEventDone"],
    }
    second = {
        "Startup": ["Main"],
        "CheckHomepage_Mail": ["MailNothingToClaim"],
        "CheckHomepage_Energy": ["SausageEntryUnavailable"],
        "CheckHomepage_Gacha": ["IntoGacha", "GachaTicketOnly"],
        "DailyMarket": ["DailyMarketPick"],
        "GuildDailyRewards": ["GuildClaim", "QuestCloseReward", "GuildClaimDone"],
        "WorkAuto": ["WorkQuotaStart", "WorkQuotaMall", "WorkQuotaTab", "WorkQuotaPage", "WorkQuotaBack",
                     "WorkAutoOpen", "WorkAutoInspect", "WorkAutoClaim", "QuestCloseReward",
                     "WorkAutoAfterReceipt", "WorkDispatch", "DispatchFinish", "NavReturn"],
        "SessionDaily": ["SessionClaim", "SessionClaimResult", "SessionDismissLevel"],
        "QuestRewards": ["QuestOpenRegular", "QuestDailyInspect", "QuestDailyFinalClaimed",
                         "QuestWeeklyInspect", "QuestWeeklyFinalClaimed", "QuestMilestonesDone",
                         "PassBothDone", "QuestEventInspect", "QuestEventDone"],
    }
    results = {}
    for name, expected in (("免费日常", first), ("扩展日常", second)):
        plan = load_plan(name, assets=assets)
        require([s["entry"] for s in plan] == list(expected), f"{name} 任务或顺序不符")
        repeat = name == "扩展日常"
        results[name] = []
        for step in plan:
            entry = step["entry"]
            outcome = run_step(tasker, ctrl, entry, pictures(entry, repeat=repeat), step["override"])
            trace = outcome["nodes"]
            if entry == "WorkAuto":
                work_visits(trace)
                require(trace.count("DispatchOpenRow") == trace.count("DispatchLeaveTeam") == 8
                        and not {"WorkQuotaRecover", "WorkQuotaUnclear", "DispatchPickOpen", "DispatchForm",
                             "WorkAutoMatch", "WorkAutoConfirm", "DispatchSubmit"}.intersection(trace),
                        "月卡读取失败或上一班未交班时进入派遣")
            if entry == "QuestRewards":
                cards = [] if repeat else ["upper", "lower"]
                require(outcome["month_pass"] == dict.fromkeys(("clicked", "receipts", "verified"), cards)
                        and trace.count("PassReceipt") == len(cards), f"{name} 月卡实收记录异常")
                require(trace.count("QuestCloseReward") == (0 if repeat else 3)
                        and trace.count("QuestTabComplete") == 2, f"{name} 收据或页签跳转不符")
                earned = [] if repeat else ["每日任务", "日活跃度 60 档宝箱", "每周任务", "上方月卡", "下方月卡", "活动任务"]
                require(outcome["rewards"]["confirmed"] == earned, f"{name} 领奖汇总不符")
            require(all(trace.count(node) == 1 for node in expected[entry]), f"{name}/{entry} 缺失或重复关键步骤 {trace}")
            if repeat:
                require(not {"RollSausageEnergy", "ClickGetEnergy", "ClickFreeGacha", "DispatchSubmit", "DailyMarketBuyFreeClick",
                             "QuestDailyClaim", "QuestWeeklyClaim", "QuestMilestonesClaim", "QuestEventClaim",
                             "QuestEventSecondClaim",
                             "PassUpperClaim", "PassLowerClaim"}.intersection(trace),
                        f"{name}/{entry} 重复领取或重复派遣")
            results[name].append(outcome)
            print("offline", name, entry, outcome["inputs"], flush=True)
    return results


def verify_recheck(ctrl: LoginSlides, tasker, mxu: dict) -> dict:
    """用相同的客户端默认值连续更换游戏画面，前次跳过、领取均不得妨碍下次判断。"""
    manual = {s["entry"]: s["patches"] for s in mxu["defaults"]}
    results = {}
    energy = "CheckHomepage_Energy"
    gacha = "CheckHomepage_Gacha"
    early = "QuestDailyEnergy"
    for mode, end in (("claim", "QuestEnergyReceived"), ("claimed", "QuestEnergyAlready"),
                      ("below", "QuestEnergyBelow"), ("available", "QuestEnergyReceived")):
        result = run_step(tasker, ctrl, early, energy_frames(mode, read_frame), manual[early])
        trace = result["nodes"]
        require(trace.count(end) == 1 and trace.count("QuestOpenRegular") == 1
                and trace.count("QuestDailyClaim") == trace.count("QuestCloseReward") == int(mode == "claim")
                and trace.count("QuestDailyChest20") == trace.count("QuestDailyChest20Confirmed")
                == int(end == "QuestEnergyReceived")
                and not any(s.startswith(("QuestWeekly", "QuestMilestones", "QuestEvent", "Pass"))
                            for s in trace), f"{mode} 每日任务体力流程异常 {trace}")
        result["source"] = "synthetic-locked" if mode == "below" else "captured-composite"
        results[f"daily_energy_{mode}"] = result
    for lang, start, finish in localized_tabs():
        # 同一每日页首档已领、普通任务可领。前置直接跳过，收尾不能被上次的锚点拦截。
        for entry, paths in ((early, start), ("QuestRewards", finish)):
            result = run_step(tasker, ctrl, entry, list(map(read_frame, paths)), manual[entry])
            trace = result["nodes"]
            collect = entry == "QuestRewards"
            require(trace.count("QuestEnergyAlready") == int(not collect)
                    and trace.count("QuestDailyClaim") == trace.count("QuestCloseReward") == int(collect)
                    and trace.count("QuestWeeklyFinalClaimed") == int(collect)
                    and result["rewards"]["confirmed"] == (["每日任务"] if collect else []),
                    f"{lang} {entry} 已领首箱仍有日常奖励时动作不符 {trace}")
            result["source"] = "localized-tabs-composite"
            results[f"{entry}_{lang}"] = result
    both = bonus_pictures()
    for label, frames, count in (
        ("bonus_Energy", both, 2),
        ("remaining_Energy", [both[0], *both[4:]], 1),
        ("repeat_Energy", pictures(energy, repeat=True), 0),
    ):
        result = run_step(tasker, ctrl, energy, frames, manual[energy])
        trace = result["nodes"]
        require(all(trace.count(n) == count for n in ("RollSausageEnergy", "SausageRewardClose",
                                                        "SausageResultReturn"))
                and trace.count("SausageClosed" if count else "SausageEntryUnavailable") == 1
                and result["rewards"]["confirmed"] == ["掷骰体力", "额外掷骰体力"][:count],
                f"{label} 提交、收据或回家不符 {trace}")
        results[label] = result
    for label, repeat in (("available_Gacha", False), ("repeat_Gacha", True)):
        result = run_step(tasker, ctrl, gacha, pictures(gacha, repeat=repeat), manual[gacha])
        trace = result["nodes"]
        require(trace.count("IntoGacha") == 1 and trace.count("GachaTicketOnly") == int(repeat)
                and trace.count("ClickFreeGacha") == trace.count("GachaDrawConfirmed") == int(not repeat)
                and result["rewards"]["confirmed"] == ([] if repeat else ["常驻免费单抽"]),
                f"{label} 单抽或跳过不符 {trace}")
        results[label] = result
    return results

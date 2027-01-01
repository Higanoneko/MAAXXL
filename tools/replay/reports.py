"""将已完成的节点序列还原为实际领奖回执及打工访问记录。"""

from __future__ import annotations

import re

from tools.reward_review import PHASES
from .policy import QUOTA_NODES, require


def reward_summary(entry: str, nodes: list[str]) -> dict:
    """只报告实际观察到的弹窗和后置状态，避免把回主页当成领取凭证。"""
    confirmed, observations = [], []

    def observed(*sequence: str) -> bool:
        trace = iter(nodes)
        return all(key in trace for key in sequence)

    if entry == "QuestRewards":
        # 每页都可能出现同名的关闭收据节点，只在本页的执行区间内找。
        starts = [i for i, node in enumerate(nodes) if node in PHASES]
        for start, end in zip(starts, [*starts[1:], len(nodes)]):
            part = reward_summary(nodes[start], nodes[start:end])
            confirmed.extend(part["confirmed"])
            period = {"QuestDaily": "每日", "QuestWeekly": "每周"}.get(nodes[start], "")
            observations.extend(period + s if s.startswith("活跃度") else s for s in part["observations"])
    elif entry == "QuestEvent" and "QuestEventSecondSwitch" in nodes:
        split = nodes.index("QuestEventSecondSwitch")
        for key, section in (("QuestEvent", nodes[:split]), ("QuestEventSecond", nodes[split:])):
            part = reward_summary(key, section)
            confirmed.extend(part["confirmed"])
            observations.extend(part["observations"])
    elif entry == "QuestDailyEnergy":
        part = reward_summary("QuestDaily", nodes)
        confirmed.extend(part["confirmed"])
        observations.extend(part["observations"])
        if "QuestEnergyAlready" in nodes:
            observations.append("每日任务体力已领")
        elif "QuestEnergyBelow" in nodes:
            observations.append("每日活跃度未满 20")
        elif "QuestEnergyReceived" in nodes and "日活跃度 20 档宝箱" in confirmed:
            observations.append("已领 20 体力，游戏同时结算其他已解锁的宝箱")
    elif entry == "MonthPass":
        # 上、下卡共用弹层。切到下一张卡后，收据不能补记到上一张。
        starts = [i for i, n in enumerate(nodes) if n in ("PassUpperClaim", "PassLowerClaim")]
        for start, end in zip(starts, [*starts[1:], len(nodes)]):
            kind = nodes[start].removesuffix("Claim")
            label = "上方月卡" if kind == "PassUpper" else "下方月卡"
            segment = iter(nodes[start:end])
            if "PassReceipt" in segment and kind + "After" in segment:
                confirmed.append(label)
            else:
                observations.append(label + "已点击，未确认领取结果")
        if not starts and ("PassBothDone" in nodes or "PassExit" in nodes):
            observations.append("月卡当前无可领项目")
    elif entry == "Startup":
        if observed("DailyLoginReward", "RewardPopupClose_Daily"):
            confirmed.append("每日签到")
        # 每次单独核对相邻的 EVENT 页和奖励回执。只有切页或返回主页不计作领取。
        for page, following in zip(nodes, nodes[1:]):
            if page == "EventLoginReward" and following == "RewardPopupClose_Event":
                confirmed.append("限时登录奖励")
        observations.append("已确认主页")
    elif entry == "CheckHomepage_Energy":
        # 同一份体力可能同时出现奖励弹窗和掷骰结果。凭据只归给最近一次提交，不能重复计数。
        methods = {"RollSausageEnergy": "掷骰体力", "ClickGetEnergy": "固定体力"}
        pending = None
        for node in nodes:
            if node in methods:
                pending = methods[node]
            elif pending and node in ("SausageRewardClose", "RewardPopupClose_Template", "SausageResultReturn"):
                confirmed.append(("额外" if confirmed else "") + pending)
                pending = None
            elif node in ("SausageInspect", "SausageClosed", "CheckHomepage_Template"):
                pending = None
        if "SausageEntryUnavailable" in nodes:
            observations.append("本次未见体力入口")
        elif "SausageClosed" in nodes:
            observations.append("柜台已无可领取体力")
    elif entry == "CheckHomepage_Gacha":
        if observed("ClickFreeGacha", "CloseGachaResult", "GachaDrawConfirmed"):
            confirmed.append("常驻免费单抽")
        elif observed("CloseGachaResult", "GachaDrawConfirmed"):
            observations.append("已收尾先前的召唤")
        elif "GachaTicketOnly" in nodes:
            observations.append("今日已抽取，单抽需券，本次跳过")
    elif entry == "DailyMarket":
        # 同时支持合并面板前保存的实机报告。
        if any(observed("DailyMarketBuyFreeClick", receipt)
               for receipt in ("MarketRewardClose", "DailyMarketRewardClose")):
            confirmed.append("市集免费商品")
        elif "DailyMarketBuyFreeClick" in nodes:
            observations.append("已点击免费购买，未确认奖励弹窗")
        else:
            observations.append("本次未点击免费购买")
    else:
        claims = {
            "CheckHomepage_Mail": ("GetMailReward", "RewardPopupClose_Template", "MailNothingToClaim", "邮件"),
            "GuildDailyRewards": ("GuildClaim", "QuestCloseReward", "GuildClaimDone", "公会任务"),
            "WorkAuto": ("WorkAutoClaim", "QuestCloseReward", "WorkAutoAfterReceipt", "打工产出"),
            "SessionDaily": ("SessionClaim", "SessionClaimResult", "SessionDone", "培欲放置"),
            **{name: (name + "Claim", "QuestCloseReward", name + "Done", label) for name, label in (
                ("QuestDaily", "每日任务"), ("QuestWeekly", "每周任务"),
                ("QuestEvent", "活动任务"), ("QuestEventSecond", "活动任务下期"), ("QuestMilestones", "里程碑"),
            )},
        }
        if observed("GuildSignConfirm", "GuildOpenWish") or observed("GuildSignConfirm", "GuildOpenQuests"):
            confirmed.append("公会签到")
        if entry == "GuildDailyRewards":
            for prefix, label in (("GuildPool", "许愿池"), ("GuildEscape", "密室")):
                if observed(prefix + "Submit", "QuestCloseReward", prefix + "Receipt"):
                    confirmed.append(label + "捐赠奖励")
                elif prefix + "Submit" in nodes:
                    observations.append(label + "已提交，未确认回执")
                elif prefix + "Full" in nodes:
                    observations.append(label + "已达捐赠上限")
                elif prefix + "Cancel" in nodes:
                    observations.append(label + "未捐赠")
            if observed("GuildWishReceive", "QuestCloseReward", "GuildWishNew"):
                confirmed.append("本人许愿单")
            if "GuildWishNew" in nodes:
                observations.append("请手动选择下一枚碎片")
        if entry == "WorkAuto":
            attempts = nodes.count("DispatchSubmit")
            if "DispatchFinish" in nodes:
                if "WorkBoardCleared" in nodes:
                    observations.append("今日打工列表已清空")
                else:
                    observations.append(f"打工检查结束，逐项提交 {attempts} 次")
            elif "DispatchShortfall" in nodes:
                observations.append("没有可确认的候选，在岗数量未达到目标")
            elif attempts:
                observations.append(f"已尝试逐项派遣 {attempts} 次，未确认最终在岗数量")
        if entry in claims:
            click, popup, done, label = claims[entry]
            # WorkAutoAfterReceipt 是锚点的路由节点。必须再次看到列表灰键或空列表。
            settled = (any(observed(click, popup, done, page) for page in ("WorkDispatch", "WorkBoardCleared"))
                       if entry == "WorkAuto" else observed(click, popup, done))
            if settled:
                confirmed.append(label)
            elif entry == "WorkAuto" and observed(click, popup):
                observations.append("已识别打工奖励弹窗，未确认收尾")
            elif click in nodes:
                observations.append(f"{label}已点击，未确认奖励弹窗")
            elif done in nodes:
                observations.append(f"{label}当前无可领项目")
        for name in nodes:
            if match := re.fullmatch(r"Quest(Daily|Weekly)Chest(\d+)Confirmed", name):
                prefix = name.removesuffix("Confirmed")
                if observed(prefix, prefix + "Reward", f"Quest{match[1]}ChestClose", name):
                    period = "日" if match[1] == "Daily" else "周"
                    confirmed.append(f"{period}活跃度 {match[2]} 档宝箱")
        if entry + "FinalClaimed" in nodes:
            observations.append("活跃度末档已领")
            if entry == "QuestDaily":
                observations.append("每日已完成，其他任务可选")
        elif entry + "FinalLocked" in nodes:
            observations.append("活跃度末档未达标")
        elif "QuestActivityUnverified" in nodes:
            observations.append("活跃度状态未确认")
    return {"confirmed": confirmed, "observations": observations}


def work_visits(nodes: list[str]) -> list[int]:
    """保留起点回家的自由，只约束进入打工之后。每个返回值对应一轮新建表。"""
    require(nodes[:1] == ["WorkAuto"] and nodes[-1:] == ["AtHomepage_Template"], "入口或收尾不符")
    for name in ("WorkAutoOpen", "WorkAutoInspect", "DispatchFinish"):
        require(nodes.count(name) == 1, f"{name} 缺失或重复")
    start, end = nodes.index("WorkAutoOpen"), nodes.index("DispatchFinish")
    visit = nodes[start:end + 1]
    lead_in = nodes[:start]
    require(lead_in.count("TaskStartHome") == 1, "进入打工前未检查起点")
    home = lead_in.index("TaskStartHome")
    require("AtHomepage_Template" in lead_in[home+1:] or lead_in[home+1:home+2] == ["QueueHome"],
            "进入打工前未确认主页")
    inspect = nodes.index("WorkAutoInspect")
    require(start < inspect < end, "未确认打工页")
    # 入口点击丢失时没有进过列表。只有仍匹配主页定位针的复按能夹在这两步之间。
    opening = [name for name in nodes[start + 1:inspect] if name]
    for suffix in ("First", "Second"):
        if not opening or opening[0] != "FlowRetry" + suffix:
            break
        opening.pop(0)
        if opening and opening[0] == "FlowReenter" + suffix:
            opening.pop(0)
    lead = [name for name in nodes[:start] if name in QUOTA_NODES]
    if lead:
        require(lead in (["WorkQuotaStart", "WorkQuotaMall", "WorkQuotaPage", "WorkQuotaBack"],
                         ["WorkQuotaStart", "WorkQuotaMall", "WorkQuotaTab", "WorkQuotaPage", "WorkQuotaBack"])
                and not opening, "打工额度未完成同轮核对")
    else:
        require(not opening, "打工进页前出现额外动作或异常复按")
    require(not any(name.startswith("FlowReenter") for name in nodes[inspect:end]),
            "不允许复按领取或派遣")
    require(not {"DispatchHome", "DispatchNickname", "DispatchIdentity", "TaskStartHome", "AtHomepage_Template",
                 "QueueHome", "QueuePageStart", "QueuePageEnd",
                 "NavGoHome", "NavReturn", "CheckHomepage_Template", "BackToHomepage_Template"}.intersection(visit),
            "打工途中离开列表或进入旧身份分支")
    require(sum(name in ("NavReturn", "NavGoHome") for name in nodes[end:]) == 1, "收尾没有正常返回")
    require(all(start <= i <= end for i, n in enumerate(nodes) if i and n.startswith(("Work", "Dispatch")) and n not in lead),
            "列表之外出现打工操作")
    chain = ["WorkAutoClaim", "QuestCloseReward", "WorkAutoAfterReceipt"]
    actions = [n for n in visit if n in (*chain, "WorkDispatch", "WorkBoardCleared")]
    stop = "WorkBoardCleared" if "WorkBoardCleared" in visit else "WorkDispatch"
    require(actions in ([stop], [*chain, stop]), "领取或收据顺序不符")
    check = nodes.index(stop, start)
    require(not any(name.startswith("Dispatch") or name in {"WorkAutoMatch", "WorkAutoConfirm", "WorkAutoSent"}
                    for name in nodes[start:check]), "确认领取状态前已操作派遣")
    require("DispatchShortfall" not in visit, "缺额不能计为完成")
    submissions = [i for i, name in enumerate(nodes) if name in ("DispatchSubmit", "WorkAutoConfirm")]
    require(all(check < i < end for i in submissions), "未先领取或未确认列表就已提交")
    if stop == "WorkBoardCleared":
        require(not any(n.startswith(("Work", "Dispatch")) for n in nodes[check + 1:end]),
                "空列表仍发生派遣")
        return []
    rounds = [check, *submissions]
    for begin, finish in zip(rounds, [*submissions, end], strict=True):
        require("DispatchScan" in nodes[begin+1:finish], "没有完成初次建表或派遣后的回执检查")
    return rounds

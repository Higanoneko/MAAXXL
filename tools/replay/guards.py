"""在运行回放前核对实际 Pipeline 的消费、领奖、派遣与等待限制。"""

from __future__ import annotations

from tools.reward_review import ANCHORS, ANCHOR_READERS, check_rewards
from .policy import (
    BLOCKED_NODES, CLAIM_RETURNS, EXTRA_ENTRIES, SESSION_CLAIMS, SESSION_GATES, WORK_NODES,
    fields, require,
)


def reviewed_waits() -> dict:
    """只核对固定入口的已审核局部等待。不能从待检查的资源反生成允许列表。"""
    slots = {
        "GuildSignLoaded": ([283, 799, 153, 46], 1500),
        "GuildLobbyLoaded": ([186, 228, 87, 152], 1500),
        "GuildPoolCardLoaded": ([499, 391, 114, 41], 2500),
        "GuildDoorLoaded": ([324, 305, 74, 23], 1800),
        "GuildEscapePageLoaded": ([283, 1038, 154, 48], 2500),
        "GuildQuestsTargetLoaded": ([453, 245, 124, 103], 1500),
        "GuildInspect": ([270, 1178, 180, 67], 2500),
        "GuildPoolLoaded": ([173, 196, 408, 35], 1800),
        "GuildEscapeLoaded": ([173, 196, 408, 35], 1800),
        "MailInspect": ([367, 1179, 45, 65], 1500),
        "SausageInspect": ([195, 1061, 362, 60], 1500),
        "GachaInspect": ([235, 889, 116, 68], 1800),
        "PassPage": ([91, 752, 55, 54], 2500),
        "WorkQuotaPage": ([91, 752, 55, 54], 2500),
        "DailyMarketPageReady": ([80, 1130, 130, 100], 1800),
        "WorkMarketPageReady": ([483, 1146, 100, 65], 1800),
        "MarketPanelReady": ([130, 355, 460, 75], 1800),
    }
    for name in ("QuestDaily", "QuestWeekly", "QuestMilestones", "QuestEvent", "QuestEventSecond"):
        slots[name + "Inspect"] = ([270, 1178, 180, 67], 1500)
    return {name: {"type": "Custom", "param": {
        "custom_action": "Flow.WaitStable", "custom_action_param": {
            "target": target, "time": ms, "threshold": 0.95, "method": 5,
            "rate_limit": 160, "timeout": 6500 if name == "WorkQuotaPage" else ms + 3200,
        }}} for name, (target, ms) in slots.items()}


def reviewed_actions() -> dict:
    """只读比对已审查的动作，不向游戏发送这里的坐标或动作。"""
    center = {"target_method": "Center"}
    clicks = dict.fromkeys((
        "TapToStart", "CheckMail", "ClickFreeGacha", "ClickGetEnergy", "GachaReveal", "CloseGachaResult", "DailyLoginReward",
        "DailyLoginRewardRetry", "DailyLoginRewardClose", "ExpandMenu_Mail", "GetMailReward", "IntoGacha", "IntoSausageEnergy",
        "NavGoHome", "NavReturn", "NavGuildSignClose", "NavSslRetry", "BattleRefillCancel", "GemDialogCancel", "ProxyConfirm", "StartupSslRetry", "StartupTimedOut", "QuestOpenRegular", "RecommendationCheckbox",
        "RollSausageEnergy", "SausageResultReturn",
        "GuildOpenLobby", "GuildSignConfirm", "GuildOpenQuests", "GuildClaim",
        "GuildOpenWish", "GuildOpenPool", "GuildWishReceive", "GuildLeaveWish", "GuildOpenEscape",
        "GuildOpenContribution", "GuildLeaveEscape",
        *(f"Guild{place}{step}" for place in ("Pool", "Escape") for step in ("Add", "Submit", "Cancel")),
        "SessionOpen", "SessionBackToList", "SessionClaim", "SessionDismissLevel", "SessionDeclineMemory",
        "QuestEventGo", "QuestEventMenu", "QuestEventTicket", "QuestEventFirstSwitch", "QuestEventSecondSwitch",
        "PassMallOpen", "PassTab", "PassUpperClaim", "PassLowerClaim",
    ), center)
    clicks["QuestEventCard"] = {**center, "target_offset": [229, -2, 0, 0]}
    clicks["QuestEventSecondClaim"] = clicks["QuestEventClaim"] = {**center, "target": [359, 1212]}
    # 日活与周活的宝箱同列，均在确认所属页签、灰态、红标和光效后才能点。
    for prefix, step in (("QuestDailyChest", 20), ("QuestWeeklyChest", 200)):
        for index, x in enumerate((235, 319, 402, 485, 569), 1):
            clicks[f"{prefix}{index * step}"] = {**center, "target": [x, 330]}
        clicks[prefix + "Close"] = {**center, "target": [362, 901]}
    for node, point in {
        "NavCancelPurchase": [259, 811], "QuestCloseReward": [362, 901], "PassReceipt": [360, 901],
        "SessionClaimResult": [360, 910],
        "QuestDailyClaim": [359, 1212], "QuestMilestonesClaim": [359, 1212], "QuestWeeklyClaim": [359, 1212],
        "QuestDailySwitch": [120, 1132], "QuestMilestonesSwitch": [600, 1132], "QuestWeeklySwitch": [360, 1132],
        "RewardPopupClose_Template": [360, 1216], "SausageRewardClose": [360, 1216],
    }.items():
        clicks[node] = {**center, "target": point}
    for node, point in {
        "MarketCancelUnconfirmed": [259, 811], "MarketPanelCancel": [259, 811],
        "DailyMarketHideSoldFix": [56, 323], "DailyMarketHideSoldRestore": [56, 323],
        "EventLoginReward": [360, 1200],
        "RewardPopupClose_Daily": [360, 1200], "RewardPopupClose_Event": [360, 1200],
    }.items():
        clicks[node] = {"target": point}
    actions = {node: {"type": "Click", "param": param} for node, param in clicks.items()}
    for node in ("DailyMarketOpenMarket", "DailyMarketBuyFreeClick"):
        actions[node] = {"type": "Click"}
    for node in ("PressBackToHomepage_Template", "RecommendationBack"):
        actions[node] = {"type": "ClickKey", "param": {"key": [4]}}
    actions["Startup"] = {"type": "StartApp", "param": {"package": "com.nightfun.xxlwoofia"}}
    actions["DailyMarketSwipe"] = {"type": "Swipe", "param": {
        "begin": [360, 1000], "end": [360, 640], "duration": 400,
    }}
    restore = {"restore_node": "DailyMarketHideSoldRestore", "restore_confirmed_node": "DailyMarketRestoreConfirmed",
               "abort_node": "DailyMarketAborted"}
    for node, custom, extra in (
        ("Aborted", "MarkFailed", {"fatal": True}),
        ("FailureCleanup", "PickAction", {**restore, "abort_reason": "市集操作或购买结果未确认，终止本轮购买"}),
        ("HideSoldFixMark", "HideSoldFixMark", None),
        ("MarkFailed", "MarkFailed", None),
        ("MaxClick", "MaxVerify", None),
        ("PanelVerify", "PanelGuard", None),
        ("Pick", "PickAction", {**restore, "finish_next": ["QueuePageEnd", "CheckHomepage_Template"],
                                "scroll_node": "DailyMarketSwipe", "panel_node": "MarketPanelReady",
                                "quantity_node": "MarketMaxClick", "free_node": "DailyMarketBuyFreeClick",
                                "paid_node": "DailyMarketBuyClick"}),
        ("RewardClose", "RewardClose", {"close": [360, 1216]}),
    ):
        param = {"custom_action": f"DailyMarket.{custom}"}
        if node not in ("Aborted", "FailureCleanup"):
            param["target"] = [0, 0, 0, 0]
        if extra:
            param["custom_action_param"] = extra
        prefix = "Market" if node in ("MaxClick", "PanelVerify", "RewardClose") else "DailyMarket"
        actions[prefix + node] = {"type": "Custom", "param": param}
    for name in ("WorkQuotaMall", "WorkQuotaTab", "WorkQuotaBack", "WorkQuotaUnclear", "WorkAutoOpen", "WorkAutoClaim", "DispatchOpenRow", "DispatchForm",
                 "DispatchLeaveTeam", "DispatchSubmit", "DispatchPickOpen", "DispatchPickMember",
                 "DispatchPickConfirm", "DispatchPickCancel"):
        actions[name] = {"type": "Click", "param": center}
    actions.update(reviewed_waits())
    for name in ("WorkDispatch", "DispatchScan", "DispatchEmpty", "DispatchFilled", "DispatchShortfall",
                 "DispatchPickRead"):
        actions[name] = {"type": "Custom", "param": {"custom_action": "Work.Route"}}
    for name, x, y1, y2, duration in (("DispatchPickMore", 358, 1105, 950, 800),
                                       ("DispatchPickTop", 358, 802, 1120, 330)):
        actions[name] = {"type": "Swipe", "param": {"begin": [x, y1], "end": [x, y2], "duration": duration}}
    for name, y1, y2 in (("DispatchUp", 520, 820), ("DispatchDown", 820, 520)):
        actions[name] = {"type": "Swipe", "param": {"begin": [360, y1], "end": [360, y2], "duration": 650}}
    return actions


def check_claim_guards(nodes: dict, extended: bool) -> None:
    """活动包含在两种日常内。公会和派遣仅在扩展日常启用。"""
    guards = {
        "GuildOpenLobby": (1, ["AtHomepage_Template", "GuildHomeFlag"]),
        "GuildSignConfirm": (4, ["GuildSignLobby", "GuildSignPeople", "GuildSignCoin", "GuildSignEdge", "GuildSignFill"]),
        "GuildOpenQuests": (0, ["GuildLobbyReady"]),
        "GuildOpenWish": (1, ["GuildLobbyReady", "GuildLobbyStar"]),
        "GuildOpenPool": (1, ["GuildPoolCard", "GuildPoolButton"]),
        "GuildWishReceive": (1, ["GuildOwnCard", "GuildOwnGold", "GuildWishComplete"]),
        "GuildLeaveWish": (1, ["GuildWishPage", "NavBack"]),
        "GuildOpenEscape": (1, ["GuildLobbyReady", "GuildDoorEar", "GuildPreparing"]),
        "GuildOpenContribution": (1, ["GuildEscapePage", "GuildEscapeButton"]),
        "GuildLeaveEscape": (1, ["GuildEscapePage", "NavBack"]),
        "GuildClaim": (2, ["GuildQuestsReady", "QuestClaimReady", "GuildClaimFill"]),
        "WorkQuotaMall": (0, ["PassMallOpen"]),
        "WorkQuotaTab": (0, ["PassTab"]),
        "WorkQuotaUnclear": (0, ["WorkQuotaPage"]),
        "WorkAutoOpen": (1, ["AtHomepage_Template", "WorkHomePin"]),
        "WorkAutoClaim": (3, ["WorkPageReady", "WorkGoldLeft", "WorkGoldRight", "WorkGoldFill"]),
        "QuestEventGo": (0, ["AtHomepage_Template"]),
        "QuestEventMenu": (0, ["BattleModeEventArrow", "BattleModeChallengeHex", "NavGo"]),
        "QuestEventCard": (0, ["BattleEventCard", "BattleEventHeader", "NavHome"]),
        "QuestEventTicket": (1, ["BattleEventLobby", "BattleEventTicket"]),
        "QuestEventFirstSwitch": (2, ["QuestEventPage", "QuestEventSecondTab", "QuestEventFirstAvailable"]),
        "QuestEventSecondSwitch": (1, ["QuestEventDone", "QuestEventSecondAvailable"]),
        "QuestEventSecondClaim": (0, ["QuestEventSecondInspect", "QuestClaimReady"]),
        "QuestEventClaim": (0, ["QuestEventInspect", "QuestClaimReady"]),
    }
    limits = {"GuildPoolAdd": 4, "GuildEscapeAdd": 3}
    for place in ("GuildPool", "GuildEscape"):
        guards.update({
            place + "Add": (1, [place + "Panel", place + "Pick"]),
            place + "Submit": (1, [place + "Panel", "GuildPanelConfirm", place + "Ready"]),
            place + "Cancel": (1, [place + "Panel", "GuildPanelCancel"]),
        })
    for name, (box, anchors) in guards.items():
        if not extended and not name.startswith("QuestEvent"):
            continue
        node = nodes[name]
        require(node.get("max_hit") == limits.get(name, 1) and node["recognition"] == {
            "type": "And", "param": {"all_of": anchors, "box_index": box},
        }, f"{name} 的点击条件已变化")
    if not extended:
        return
    for name, roi in {
        "GuildPoolButton": [499, 391, 114, 41], "GuildOwnGold": [102, 607, 115, 42],
        "GuildPanelConfirm": [382, 872, 153, 46], "GuildEscapeButton": [283, 1038, 154, 48],
    }.items():
        matcher = nodes[name]["recognition"]
        require(matcher["type"] == "ColorMatch" and matcher["param"]["roi"] == roi
                and matcher["param"]["count"] >= 2500, f"公会按钮越界或失去填色保护 {name}")
    for name in ("GuildWishComplete", "GuildPoolReceived", "GuildPoolPick", "GuildEscapePick",
                 "GuildPoolReady", "GuildEscapeReady"):
        require(nodes[name]["recognition"] == {"type": "Custom", "param": {"custom_recognition": "Guild.View"}},
                f"缺少公会额度或回执判定 {name}")
    # 打工页左侧为一键打工。点击目标必须是右侧金色领取按钮，不能只检查动作类型。
    for name, x, y in (("WorkGoldFill", 376, 1188), ("GuildClaimFill", 283, 1188), ("GuildSignFill", 283, 799)):
        require(nodes[name]["recognition"] == {"type": "ColorMatch", "param": {
            "roi": [x, y, 153, 46], "lower": [233, 205, 50], "upper": [255, 239, 85],
            "connected": False, "count": 4600, "method": 4,
        }}, f"{name} 的目标区域或金色判据已变化")


def check_energy(nodes: dict) -> None:
    """只检查从柜台进入、每份提交后必须经历的凭据和原路返回。"""
    require(nodes["CheckHomepage_Energy"]["next"] == [
        "[JumpBack]TaskStartHome", "SausageResultReturn", "SausageInspect", "IntoSausageEnergy",
        "SausageWaitEntrance", "[JumpBack]BackToHomepage_Template",
    ], "体力须直接从主页检查入口")
    require(nodes["SausageChoices"]["recognition"] == {"type": "And", "param": {
        "all_of": ["SausagePageReady", "SausageFixedLabel", "SausageDiceLabel",
                   "SausageFixedButton", "SausageDiceButton"], "box_index": 0,
    }}, "两组数值和两个免费按钮必须同时可见")
    proof = ["SausageRewardClose", "SausageResultReturn", "SausageClosed"]
    for name, checks, index, targets in (
        ("SausageInspect", ["SausagePageReady"], 0, ["SausageClosed", "ClickGetEnergy", "RollSausageEnergy"]),
        ("RollSausageEnergy", ["SausageChoices", "SausageDiceButton"], 1, proof),
        ("ClickGetEnergy", ["SausageChoices", "SausageFixedButton"], 1, proof),
        ("SausageRewardClose", ["RewardPopupVisible_Template"], 0,
         ["SausageResultReturn", "SausageClosed", "SausageInspect"]),
        ("SausageResultReturn", ["SausageResultReady", "NavBack"], 1, ["SausageClosed", "SausageInspect"]),
        ("SausageClosed", ["SausagePageReady", "SausageEmptyCounter", "SausageClosedBanner"], 0,
         ["CheckHomepage_Template"]),
    ):
        node = nodes[name]
        require("max_hit" not in node and "on_error" not in node and node["next"] == targets
                and node["recognition"] == {"type": "And", "param": {"all_of": checks, "box_index": index}},
                f"{name} 须先确认本次领取结果，才可复查柜台")
    require(nodes["SausageResultReady"]["recognition"] == {"type": "And", "param": {
        "all_of": ["SausageBolt", "NavBack", "SausageGain", "SausageGainBar"], "box_index": 0,
    }} and nodes["RewardPopupVisible_Template"]["recognition"] == {"type": "And", "param": {
        "all_of": ["RewardStripeTop", "RewardStripeBottom"], "box_index": 0,
    }}, "领取回执不可省略或改成柜台识别")


# 只允许经审查的正常前驱。其他节点即使用已有的动作名，也不能越过检查或从失败分支进入。
CHECKED_PREDECESSORS = {
    "DailyLoginRewardRetry": "DailyLoginRewardReview",
    "GetMailReward": "MailInspect", "ClickFreeGacha": "GachaInspect",
    "ClickGetEnergy": "SausageInspect", "RollSausageEnergy": "SausageInspect",
    "PassUpperClaim": ("PassPage", "PassContinueUpper"), "PassLowerClaim": ("PassPage", "PassContinueLower"),
    "PassContinueUpper": "PassLowerAfter", "PassContinueLower": "PassUpperAfter", "WorkQuotaBack": "WorkQuotaPage",
    "GuildPoolSubmit": "GuildPoolReview", "GuildEscapeSubmit": "GuildEscapeReview",
    "GuildSignConfirm": "GuildSignLoaded", "GuildOpenWish": "GuildLobbyLoaded",
    "GuildOpenPool": "GuildPoolCardLoaded", "GuildPoolFull": "GuildPoolCardLoaded",
    "GuildOpenEscape": "GuildDoorLoaded", "GuildEscapeRunning": "GuildDoorLoaded",
    "GuildOpenContribution": "GuildEscapePageLoaded", "GuildEscapeFull": "GuildEscapePageLoaded",
    "GuildOpenQuests": ("GuildQuestsTargetLoaded", "GuildEscapeRunning"),
    "MarketPanelReady": "DailyMarketPick", "MarketPanelVerify": "MarketPanelReady",
    "MarketMaxClick": "MarketPanelVerify", "DailyMarketBuyFreeClick": "MarketMaxClick",
    **{prefix + "Claim": prefix + "Inspect" for prefix in
       ("QuestDaily", "QuestWeekly", "QuestMilestones", "QuestEvent", "QuestEventSecond", "Guild")},
}


def check_stable_decisions(nodes: dict) -> None:
    """检查入边和失败出口。仅在动作清单中登记等待无法防止改道绕过。"""
    transitions = {
        "CheckMail": "MailInspect", "IntoGacha": "GachaInspect", "IntoSausageEnergy": "SausageInspect",
        "QuestDailySwitch": "QuestDailyInspect",
        "QuestWeeklySwitch": "QuestWeeklyInspect", "QuestMilestonesSwitch": "QuestMilestonesInspect",
        "QuestEventFirstSwitch": "QuestEventInspect", "QuestEventSecondSwitch": "QuestEventSecondInspect", "GuildOpenQuests": "GuildInspect",
        "GuildResumeQuests": "GuildInspect",
        "GuildSignConfirm": "GuildLobbyLoaded", "GuildOpenWish": "GuildPoolCardLoaded",
        "GuildLeaveWish": "GuildDoorLoaded", "GuildOpenEscape": "GuildEscapePageLoaded",
        "GuildEscapeRunning": "GuildOpenQuests", "GuildLeaveEscape": "GuildQuestsTargetLoaded",
        "GuildOpenPool": "GuildPoolLoaded", "GuildOpenContribution": "GuildEscapeLoaded",
        "DailyMarketOpenMarket": "DailyMarketPageReady", "DailyMarketPick": "MarketPanelReady",
    }
    for source, gate in transitions.items():
        require(nodes[source]["next"] == [gate], f"{source} 必须先经过 {gate} 的稳态检查")
    ssl = nodes["NavSslRetry"]
    require(ssl["max_hit"] == 2 and not ssl.get("next") and ssl["recognition"] == {
        "type": "And", "param": {"all_of": ["NavSslButton", "NavSslHeader", "StartupSslMessage"], "box_index": 0},
    } and nodes["StartupSslMessage"]["recognition"]["param"]["expected"] == r"(?i)Unable\s*to\s*complete\s*SSL",
            "只允许确认游戏内单黄键 SSL 断线弹窗")
    require(nodes["PassTab"]["next"] == ["PassPage", "[JumpBack]NavSslRetry"]
            and nodes["PassMallOpen"]["next"] == ["PassPage", "PassTab", "[JumpBack]NavSslRetry"]
            and nodes["MailInspect"]["next"] == ["MailNothingToClaim", "GetMailReward"],
            "月卡入口或邮件稳态检查有变化")
    for prefix in ("GuildPool", "GuildEscape"):
        gate = nodes[prefix + "Loaded"]
        require(gate["next"] == [prefix + "Review"] and gate["on_error"] == [prefix + "Cancel"]
                and gate["recognition"] == {"type": "And", "param": {
                    "all_of": [prefix + "Panel"], "box_index": 0}},
                f"{prefix} 必须在库存稳定后重新检查捐赠面板")
    for key, action in reviewed_waits().items():
        node = nodes[key]
        require(node.get("action") == action and node.get("enabled", True) is True
                and not any(node.get(k) for k in ("pre_delay", "post_delay", "pre_wait_freezes", "post_wait_freezes")),
                f"{key} 的局部稳态检查已变化")
        if key not in {"GuildPoolLoaded", "GuildEscapeLoaded", "WorkQuotaPage",
                       "MarketPanelReady"}:
            require("on_error" not in node, f"{key} 稳态检查失败时不可改道提交")


DAILY_MARKET_ANCHORS = {
    "MarketReview": "MarketPanelVerify",
    "MarketShelf": "DailyMarketUnchecked",
    "MarketAfterCancel": "DailyMarketMarkFailed",
    "MarketFailure": "DailyMarketFailureCleanup",
}

# 每日仅领免费时不绑定 EventMarketDirectPay。四个出口的目标和使用位置一起审核。
MARKET_ROUTES = {
    ("MarketPanelReady", "next"): ["[Anchor]MarketReview", "[Anchor]EventMarketDirectPay"],
    ("MarketPanelVerify", "next"): ["MarketMaxClick"],
    ("MarketMaxClick", "next"): ["DailyMarketAborted"],
    ("DailyMarketBuyFreeClick", "next"): ["MarketRewardClose"],
    ("DailyMarketBuyFreeClick", "on_error"): ["MarketCancelUnconfirmed", "DailyMarketFailureCleanup"],
    ("MarketRewardClose", "next"): ["[Anchor]MarketShelf"],
    ("MarketPanelCancel", "next"): ["[Anchor]MarketAfterCancel"],
    ("MarketCancelUnconfirmed", "next"): ["[Anchor]MarketFailure"],
    **{(name, "on_error"): ["MarketPanelCancel", "[Anchor]MarketFailure"]
       for name in ("MarketPanelReady", "MarketPanelVerify", "MarketMaxClick")},
    **{(name, "on_error"): ["[Anchor]MarketFailure"] for name in ("MarketPanelCancel", "MarketRewardClose")},
}


def check_queue(nodes: dict) -> None:
    """交接只读。市集的收尾目标由 PickAction 动态设置，静态遍历看不到。"""
    start = nodes["TaskStartHome"]
    require(start.get("max_hit") == 1 and start.get("next") == [
        "QueueHome", "QueuePageStart", "CheckHomepage_Template",
    ], "公共主页复核顺序已变化")
    require(nodes["QueueHome"]["recognition"] == {"type": "And", "param": {
        "all_of": [{"sub_name": "PreviousHome", "recognition": {
            "type": "Custom", "param": {"custom_recognition": "Flow.QueueHome"},
        }}, "AtHomepage_Template"], "box_index": 1,
    }} and nodes["AtHomepage_Template"]["recognition"] == {"type": "And", "param": {
        "all_of": ["MainPage_Template", "NavDrink"], "box_index": 0,
    }} and nodes["QueueHomeBlocked"]["recognition"] == {"type": "Or", "param": {
        "any_of": ["NavSslRetry", "StartupTimedOut", "TapToStart", "RewardPopupVisible_Template", "DialogFrame"],
    }}, "交接必须复核当前主页和阻塞弹窗")
    for name in ("QueueHome", "QueuePageStart", "QueuePageEnd"):
        node = nodes[name]
        fields(node, {"$__mpe_code", "desc", "recognition", "timeout"}, name)
        if name != "QueueHome":
            require(node["recognition"] == {"type": "Custom", "param": {
                "custom_recognition": "Flow.QueuePage",
            }}, f"{name} 只允许已核实的相邻任务交接")


def check_daily_login(nodes: dict) -> None:
    daily = nodes["DailyLoginReward"]
    review = nodes["DailyLoginRewardReview"]
    retry = nodes["DailyLoginRewardRetry"]
    require(daily.get("on_error") == ["DailyLoginRewardReview"] and daily.get("max_hit") == 1
            and daily["recognition"] == {"type": "And", "param": {
                "all_of": ["SignInPage", "SignInLastTileLit", "SignInGlow"], "box_index": 2,
            }}
            and review.get("next") == daily["next"] + ["DailyLoginRewardRetry"]
            and retry.get("max_hit") == 1 and retry.get("next") == daily["next"]
            and not retry.get("on_error") and retry["recognition"] == {"type": "And", "param": {
                "all_of": ["SignInPage", "SignInLastTileLit", "SignInFirstDayGlow"], "box_index": 2,
            }}, "签到只能在复核原后继后补点一次新一轮首格")


def check_actions(nodes: dict, entries: list[str]) -> None:
    check_stable_decisions(nodes)
    check_queue(nodes)
    if "Startup" in entries:
        check_daily_login(nodes)
    notice = nodes["NavGuildSignClose"]
    require(notice.get("max_hit") == 1 and not notice.get("next") and notice["recognition"] == {
        "type": "And", "param": {"all_of": ["GuildSignConfirm"], "box_index": 0},
    } and nodes["GuildSignConfirm"]["recognition"] == {"type": "And", "param": {
        "all_of": ["GuildSignLobby", "GuildSignPeople", "GuildSignCoin", "GuildSignEdge", "GuildSignFill"],
        "box_index": 4,
    }}, "公共回家只能关闭已入包的公会签到收据")
    cancel = nodes["GemDialogCancel"]
    require(cancel.get("next") == ["[Anchor]GemDialogReturn"] and cancel.get("on_error") == []
            and cancel["recognition"] == {"type": "And", "param": {
                "all_of": ["GemDialog", {"sub_name": "DialogCancel", "recognition": {
                    "type": "Custom", "param": {"custom_recognition": "Flow.DialogCancel", "roi": "GemDialog"},
                }}], "box_index": 1,
            }} and nodes["DialogCancelAnywhere"]["recognition"] == {"type": "TemplateMatch", "param": {
                "roi": [0, 0, 720, 1280], "template": ["navigation/cancel.png"], "method": 10001, "threshold": 0.955,
            }}, "虹石确认框只允许点击当前弹窗内唯一的左侧取消键")
    refill = nodes["BattleRefillCancel"]
    require(refill.get("max_hit") == 1 and refill["recognition"] == {"type": "Or", "param": {
        "any_of": ["BattleRefillGemPanel", "BattleRefillDrinkPanel"],
    }} and nodes["BattleRefillGemPanel"]["recognition"] == {"type": "And", "param": {
        "all_of": ["BattleRefillGemArrow", "GemDialogCancel"], "box_index": 1,
    }} and nodes["NavCancel"]["recognition"]["param"]["roi"] == [164, 765, 77, 89]
            and nodes["BattleRefillDrinkPanel"]["recognition"] == {"type": "And", "param": {
        "all_of": ["BattleRefillFlag", "BattleRefillBefore", "BattleRefillAfter", "BattleRefillArrow",
                   "BattleRefillAccept", "BattleRefillDecline"], "box_index": 5,
    }} and nodes["BattleRefillDecline"]["recognition"]["param"]["roi"] == [180, 856, 160, 54],
            "补充能量弹窗只能点左侧取消")
    for name, target in (("FlowRetryFirst", "FlowRetrySecond"), ("FlowRetrySecond", "FlowTransitionFailed"),
                         ("FlowTransitionFailed", "")):
        node = nodes[name]
        require(node.get("action") == {"type": "Custom", "param": {"custom_action": "Flow.Recover"}}
                and not node.get("next") and node.get("on_error") == ([target] if target else []),
                f"{name} 重试策略已变化")
    for name, target in (("FlowReenterFirst", "FlowRetrySecond"), ("FlowReenterSecond", "FlowTransitionFailed")):
        node = nodes[name]
        require(node.get("action") == {"type": "Click", "param": {"target_method": "Center"}}
                and node.get("enabled") is False and not node.get("next") and node.get("on_error") == [target],
                f"{name} 不应默认发出动作")
    extended = bool(set(entries).intersection(EXTRA_ENTRIES.values()))
    if extended or "QuestRewards" in entries:
        check_claim_guards(nodes, extended)
    if "QuestRewards" in entries or "QuestDailyEnergy" in entries:
        check_rewards(nodes)
    if "CheckHomepage_Energy" in entries:
        check_energy(nodes)
    if "CheckHomepage_Gacha" in entries:
        require(nodes["CheckHomepage_Gacha"]["next"] == [
            "[JumpBack]TaskStartHome", "CloseGachaResult", "GachaInspect", "IntoGacha",
            "[JumpBack]BackToHomepage_Template",
        ] and nodes["GachaInspect"]["next"] == ["GachaTicketOnly", "ClickFreeGacha"],
                "每日单抽须直接从游戏核实免费状态，先排除券价")
        for key, checks in (
            ("GachaRegularSingle", ["GachaPageReady", "GachaRegularPool", "GachaSingleMark"]),
            ("GachaTicketOnly", ["GachaRegularSingle", "GachaTicketPrice"]),
            ("GachaDrawConfirmed", ["GachaTicketOnly"]),
        ):
            require(nodes[key]["recognition"] == {"type": "And", "param": {"all_of": checks, "box_index": 0}},
                    f"{key} 须核对常驻单抽和价格")
        for key in ("GachaTicketOnly", "GachaDrawConfirmed"):
            require(nodes[key]["next"] == ["CheckHomepage_Template"] and "on_error" not in nodes[key],
                    f"{key} 需券时只允许回主页")
        for key, checks, index, targets in (
            ("ClickFreeGacha", ["GachaRegularSingle", "GachaFreeBadge", "GachaFreeText"], 2,
             ["CloseGachaResult", "GachaReveal"]),
            ("GachaReveal", ["GachaSkipIcon", "StorySkipLatin"], 1, ["CloseGachaResult", "GachaReveal"]),
            ("CloseGachaResult", ["GachaResultReady"], 0, ["GachaDrawConfirmed"]),
        ):
            node = nodes[key]
            hits = 3 if key == "GachaReveal" else 1
            require(node.get("max_hit") == hits and node.get("next") == targets
                    and node.get("action") == {"type": "Click", "param": {"target_method": "Center"}}
                    and node.get("repeat", 1) == 1 and not node.get("on_error") and node["recognition"] == {
                "type": "And", "param": {"all_of": checks, "box_index": index},
            }, f"{key} 的单次免费召唤保护已变化")
        require(nodes["GachaResultReady"]["recognition"] == {"type": "And", "param": {
            "all_of": ["GachaResultOne", "GachaResultTen", "GachaCloseEdge", "GachaCloseFill"], "box_index": 3,
        }} and nodes["GachaCloseFill"]["recognition"]["param"]["roi"] == [283, 1188, 153, 46]
                and nodes["GachaSkipIcon"]["recognition"]["param"]["roi"] == [73, 72, 40, 44]
                and nodes["StorySkipLatin"]["recognition"]["param"]["expected"] == ["(?i)^SKIP$"],
                "召唤演出只允许点击 SKIP 和结果页底部关闭")
    if "SessionDaily" in entries:
        for key, guards, box in (
            ("SessionOpen", ["AtHomepage_Template", "SessionHomeLink"], 1),
            ("SessionBackToList", ["SessionRoomReady", "NavBack"], 1),
            ("SessionClaim", ["SessionListReady", "WorkGoldLeft", "WorkGoldRight", "WorkGoldFill"], 3),
            ("SessionClaimResult", ["SessionResult", "SessionDimFilm"], 0),
        ):
            require(nodes[key].get("max_hit") == 1 and nodes[key]["recognition"] == {
                "type": "And", "param": {"all_of": guards, "box_index": box},
            }, f"{key} 的点击条件已变化")
        for key, checks, index, limit in (
            ("SessionDeclineMemory", ["SessionNoticeBase", "SessionMemoryConfirm", "SessionMemoryCancel",
                                      "SessionMemoryText"], 2, 3),
            ("SessionDismissLevel", ["SessionNoticeBase", "SessionLevelFill", "SessionLevelText"], 1, 5),
        ):
            require(nodes[key].get("max_hit") == limit and nodes[key]["recognition"] == {
                "type": "And", "param": {"all_of": checks, "box_index": index},
            }, f"{key} 弹窗确认条件有变化")
        require(nodes["WorkGoldFill"]["recognition"]["param"]["roi"] == [376, 1188, 153, 46],
                "培欲结算必须使用右侧领取区域")
    require("DailyMarketBuyClick" in nodes, "付费禁用目标缺失")
    config = nodes["DailyMarketConfig"]["attach"]
    fields(config, {"page_node", "grid_roi", "badge_roi", "ocr_threshold", "allow_scroll",
                    "buy_discount", "buy_coin", "pool", "discount_pick", "coin_pick"}, "市集参数")
    require(config["page_node"] == "DailyMarketPageReady", "市集页面判据已变化")
    require(nodes["DailyMarketPick"]["attach"] == {"carrier": "DailyMarketConfig"}, "市集参数来源已变化")
    require(nodes["MarketPanelReady"]["recognition"] == {
        "type": "And", "param": {"all_of": ["DailyMarketBuyButton"], "box_index": 0}}
        and nodes["DailyMarketPick"].get("anchor") == DAILY_MARKET_ANCHORS
        and all(nodes[key].get(edge) == expected for (key, edge), expected in MARKET_ROUTES.items()),
        "市集稳态、核价、取消或收据返回路径已变化")
    require(nodes["DailyMarketPick"]["recognition"] ==
            {"type": "Custom", "param": {"custom_recognition": "DailyMarket.Pick"}}, "市集选品识别已变化")
    require(nodes["DailyMarketBuyFreeClick"]["recognition"] == {"type": "And", "param": {
        "all_of": ["DailyMarketBuyButton", "DailyMarketFreePrice", "DailyMarketZeroText"]
    }} and nodes["DailyMarketZeroText"]["recognition"]["param"]["expected"] == ["^0$"], "市集零价校验已变化")
    require(nodes["DailyMarketBuyButton"]["recognition"] == {"type": "And", "param": {
        "all_of": ["MarketPurchaseDialog", "DailyMarketBuyLeft", "DailyMarketBuyRight", "DailyMarketBuyFill"],
        "box_index": 3,
    }} and nodes["DailyMarketBuyFill"]["recognition"]["param"]["roi"] == [383, 786, 153, 46],
            "市集确认按钮或点击区域已变化")
    receipt = nodes["QuestCloseReward"]
    require(receipt.get("next") == ["[Anchor]QuestAfterClaim"] and receipt.get("max_hit") == 5
            and receipt["recognition"] == {"type": "And", "param": {
                "all_of": ["RewardPopupVisible_Template"], "box_index": 0,
            }}, "领取后必须先确认收据，再返回原页面")
    # PickAction 还会用 override_next 跳到静态 next 中看不到的动作。
    pending = entries + ["DailyMarketSwipe", "DailyMarketHideSoldRestore", "DailyMarketBuyFreeClick"]
    actions, seen = reviewed_actions(), set()
    if "WorkAuto" in entries:
        guard = nodes["WorkRefreshGem"]
        require(guard.get("anchor") == {"GemDialogReturn": "CheckHomepage_Template"}
                and guard.get("next") == ["WorkAutoRewardPreview", "GemDialogCancel"] and guard.get("on_error") == []
                and guard["recognition"] == {"type": "And", "param": {"all_of": ["WorkAutoDimPin", "GemDialog"]}}
                and not nodes["WorkAutoRewardPreview"].get("next"), "打工刷新不得转向付费或派遣")
        submit = nodes["DispatchSubmit"]
        require(submit.get("max_hit") == 6 and submit.get("enabled") is True and submit["recognition"] == {
            "type": "Custom", "param": {"custom_recognition": "Work.View"}} and submit.get("next") == ["WorkRefreshGem", "DispatchScan"],
            "派遣必须复核满队并回到列表核实结果")
        require(nodes["WorkQuotaStart"].get("enabled") is True
                and nodes["WorkQuotaStart"]["next"] == ["WorkQuotaMall"]
                and nodes["WorkQuotaMall"]["next"] == ["WorkQuotaPage", "WorkQuotaTab", "[JumpBack]NavSslRetry"]
                and nodes["WorkQuotaTab"]["next"] == ["WorkQuotaPage", "[JumpBack]NavSslRetry"]
                and nodes["WorkQuotaPage"]["next"] == ["WorkQuotaBack"]
                and nodes["WorkQuotaBack"]["next"] == ["WorkAutoOpen"]
                and not nodes["WorkQuotaPage"].get("post_delay")
                and not nodes["WorkQuotaPage"].get("post_wait_freezes")
                and nodes["WorkQuotaPage"].get("on_error") == ["WorkQuotaUnclear", "WorkQuotaRecover"]
                and all(nodes[n].get("on_error") == ["WorkQuotaRecover"]
                        for n in ("WorkQuotaStart", "WorkQuotaMall", "WorkQuotaTab"))
                and nodes["WorkQuotaRecover"]["next"] == ["WorkAutoOpen", "[JumpBack]BackToHomepage_Template"]
                and not nodes["WorkQuotaRecover"].get("action")
                and nodes["WorkQuotaUnclear"]["next"] == ["WorkAutoOpen"]
                and nodes["WorkDispatch"]["attach"]["limit"] == "half", "半数模式须只读当次商务护照")
        require(nodes["WorkQuotaBack"]["recognition"] == {
            "type": "Custom", "param": {"custom_recognition": "Work.View"}}
                and nodes["WorkQuotaBack"].get("max_hit") == 1, "打工额度识别被修改")
        for name, checks in {
            "WorkQuotaPage": ["PassPage", "PassLowerGraphic", "PassLowerInfo", "NavBack"],
            "WorkQuotaActive": ["WorkQuotaGreen", "PassLowerClock", "WorkQuotaActiveButton"],
            "WorkQuotaInactive": ["WorkQuotaYellow", "WorkQuotaOrange", "PassLowerReward"],
        }.items():
            require(nodes[name]["recognition"]["param"]["all_of"] == checks, "商务护照状态校验被修改")
        require(nodes["WorkQuotaPage"]["recognition"]["param"]["box_index"] == 3, "商务护照只能点击返回")
        require(nodes["WorkAuto"]["next"] == ["WorkRefreshGem", "[JumpBack]TaskStartHome", "WorkQuotaStart", "WorkAutoOpen",
                                                "[JumpBack]BackToHomepage_Template"]
                and nodes["WorkAutoOpen"]["next"] == ["WorkRefreshGem", "WorkAutoInspect"]
                and nodes["WorkAutoInspect"]["next"] == ["WorkRefreshGem", "WorkAutoClaim", "WorkBoardCleared", "WorkDispatch"]
                and nodes["WorkAutoAfterReceipt"]["next"] == ["WorkRefreshGem", "WorkBoardCleared", "WorkDispatch"],
                "打工必须先核查产出，领取后留在原列表")
        start = nodes["WorkDispatch"]
        require(start["recognition"] == {"type": "And", "param": {"all_of": ["WorkClaimDone"], "box_index": 0}}
                and start.get("next") == ["WorkRefreshGem", "DispatchScan"] and start.get("max_hit") == 1
                and nodes["WorkClaimDone"]["recognition"] == {"type": "And", "param": {
                    "all_of": ["WorkPageReady", "WorkGrayLeft", "WorkGrayRight", "WorkGrayFill"], "box_index": 0}},
                "必须在领取灰态下开始且只初始化一次打工")
        for key in ("DispatchScan", "DispatchEmpty", "DispatchFilled", "DispatchPickRead"):
            attach = nodes[key]["attach"]
            guard = ["WorkRefreshGem"] if key == "DispatchScan" else []
            require(attach.get("guard") == (guard[0] if guard else None)
                    and [*guard, *attach["routes"]] == nodes[key]["next"], "打工分支与许可范围不一致")
        for key in (k for k in WORK_NODES if k.startswith("DispatchPick")):
            require(nodes[key].get("recognition") == submit["recognition"], f"{key} 缺少选人实帧复核")
        stale = nodes["DispatchPickStale"]
        require(nodes["DispatchPickRead"].get("on_error") == ["DispatchPickStale", "FlowRetryFirst"]
                and stale.get("next") == ["DispatchPickCancel"] and "on_error" not in stale
                and "action" not in stale and stale.get("enabled", True) is True,
                "选人超时只能复核原空队后取消，或进入默认转场复核")
        require(nodes["DispatchPickConfirm"]["next"] == nodes["DispatchForm"]["next"] == ["DispatchFilled"]
                and nodes["DispatchPickCancel"]["next"] == ["DispatchLeaveTeam", "DispatchForm"]
                and nodes["DispatchFilled"]["next"] == ["DispatchLeaveTeam", "DispatchSubmit"],
                "派遣前必须复核实际队员和条件绿字")
    while pending:
        name = pending.pop()
        require(name in nodes, f"回放缺少跳转目标 {name}")
        require(not name.startswith("Once") and name != "DailyOnce", "免费任务禁止进入旧档案或记录分支")
        if name in seen:
            continue
        seen.add(name)
        if name.startswith(("Work", "Dispatch")):
            require("WorkAuto" in entries and name in WORK_NODES, f"未知打工节点 {name}")
        if name.startswith("Session"):
            require("SessionDaily" in entries and name in SESSION_CLAIMS, f"禁止培欲非领取节点 {name}")
        if name.startswith("Guild"):
            require(extended, f"原免费预设不可进入扩展节点 {name}")
        if name.startswith(("QuestEvent", "Pass", "MonthPass")):
            require("QuestRewards" in entries, f"{name} 必须通过领取奖励进入")
        node = nodes[name]
        if name == "DailyMarketPick":
            pending.extend(DAILY_MARKET_ANCHORS.values())
        elif name in ("WorkRefreshGem", "SessionPendingGem"):
            require(node.get("anchor") == {"GemDialogReturn": "CheckHomepage_Template"},
                    "免费预设取消虹石弹框后只能回主页")
            if name == "SessionPendingGem":
                require(node.get("next") == ["GemDialogCancel"] and node.get("on_error") == []
                        and node["recognition"] == {"type": "And", "param": {"all_of": ["SessionDimLink", "GemDialog"]}},
                        "培欲待处理的付费弹框只能取消")
            pending.append("CheckHomepage_Template")
        elif name in CLAIM_RETURNS:
            after = CLAIM_RETURNS[name]
            require(node.get("anchor") == {"QuestAfterClaim": after}
                    and node.get("next") == ["QuestCloseReward"] and node.get("max_hit") == 1
                    and "on_error" not in node, f"{name} 的单次领取或收据返回页已变化")
            pending.append(after)
        elif name in ANCHORS:
            require(node.get("anchor") == ANCHORS[name], f"{name} 的领奖返回页已变化")
            pending.extend(ANCHORS[name].values())
        else:
            require("anchor" not in node, f"{name} 未经审查的锚点")
        fields(node, {"$__mpe_code", "action", "anchor", "attach", "desc", "enabled", "focus", "max_hit", "next",
                      "on_error", "post_delay", "post_wait_freezes", "pre_delay", "pre_wait_freezes",
                      "rate_limit", "recognition", "timeout"} | ({"inverse"} if name == "PassNoAlerts" else set()), name)
        require(name not in BLOCKED_NODES
                and node.get("action") == actions.get(name),
                f"未经审查的动作 {name}")
        for key in ("next", "on_error"):
            for target in node.get(key, []):
                require(isinstance(target, str), f"{name} 跳转配置已变化")
                # 只跳过入口处被 PI 显式关闭、并在每步执行前再次强制禁用的房间分支。
                if name == "SessionDaily" and key == "next" and target in SESSION_GATES:
                    continue
                if name == "GemDialogCancel" and key == "next" and target == "[Anchor]GemDialogReturn":
                    continue
                if key == "next" and target == ANCHOR_READERS.get(name):
                    continue  # 仅允许固定调用者。每个绑定点的目标已加入检查，未绑定的边由框架跳过。
                if target.startswith("[Anchor]") and target in MARKET_ROUTES.get((name, key), ()):
                    continue
                literal = target.removeprefix("[JumpBack]")
                require(not literal.startswith("[Anchor]"), f"{name} 包含未经审查的动态跳转")
                if literal == "DailyLoginRewardReview":
                    require(name == "DailyLoginReward" and key == "on_error" and target == literal,
                            f"{name} 不能直接进入签到补点复核")
                if literal in ("DispatchPickStale", "FlowRetryFirst"):
                    require(name == "DispatchPickRead" and key == "on_error" and target == literal,
                            f"{name} 不能直接进入 {literal}")
                    if literal == "FlowRetryFirst":
                        continue  # 默认重试链已逐项核验，只允许此处显式接回默认入口。
                if source := CHECKED_PREDECESSORS.get(literal):
                    allowed = source if isinstance(source, tuple) else (source,)
                    require(name in allowed and key == "next" and target == literal,
                            f"{name} 不能绕过 {source} 的稳态或提交检查进入 {literal}")
                if literal == "QuestCloseReward":
                    require(name in CLAIM_RETURNS and key == "next", f"未经审查的领奖调用 {name}")
                if literal == "PassReceipt":
                    require(name in ("PassUpperClaim", "PassLowerClaim") and key == "next",
                            f"未经审查的月卡调用 {name}")
                pending.append(literal)

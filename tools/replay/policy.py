"""受限回放允许的入口、敏感节点和字段检查。避免配置与实际回放各自维护一份。"""

from __future__ import annotations

SESSION_GATES = {"SessionPlanBegin"}
SESSION_CLAIMS = {"SessionDaily", "SessionPendingGem", "SessionOpen", "SessionBackToList", "SessionClaim",
                  "SessionClaimResult", "SessionDone", "SessionDismissLevel", "SessionDeclineMemory"}
EXTRA_ENTRIES = {
    "公会每日奖励": "GuildDailyRewards",
    "自动打工": "WorkAuto",
}
# 每类领取先绑定同一收据节点的返回页。只允许这组固定的绑定和调用者。
CLAIM_RETURNS = {
    "GuildClaim": "GuildClaimDone", "WorkAutoClaim": "WorkAutoAfterReceipt",
    "GuildPoolSubmit": "GuildPoolReceipt", "GuildEscapeSubmit": "GuildEscapeReceipt",
    "GuildWishReceive": "GuildWishNew",
    **{f"Quest{k}Claim": f"Quest{k}Done" for k in ("Daily", "Weekly", "Milestones", "Event", "EventSecond")},
}
QUOTA_NODES = {"WorkQuotaStart", "WorkQuotaMall", "WorkQuotaTab", "WorkQuotaPage", "WorkQuotaBack",
               "WorkQuotaUnclear", "WorkQuotaRecover"}
WORK_NODES = {
    *QUOTA_NODES,
    "WorkAuto", "WorkAutoOpen", "WorkAutoInspect", "WorkAutoClaim", "WorkAutoAfterReceipt",
    "WorkRefreshGem", "WorkAutoRewardPreview",
    "WorkBoardCleared", "WorkDispatch", "DispatchScan", "DispatchUp", "DispatchDown",
    "DispatchOpenRow", "DispatchEmpty", "DispatchForm", "DispatchFilled", "DispatchLeaveTeam",
    "DispatchSubmit", "DispatchShortfall", "DispatchFinish",
    "DispatchPickOpen", "DispatchPickRead", "DispatchPickMember", "DispatchPickMore",
    "DispatchPickTop", "DispatchPickConfirm", "DispatchPickCancel", "DispatchPickStale",
}
BLOCKED_NODES = {"StoryPotionMainOpen", "StoryPotionEventOpen", "StoryPotionConfirm",
                 "MarketRefreshCommit", "EssenceMarketBuyClick", "EventMarketPay",
                 "BellPay0", "BellPay300", "BellPay400", "GuildGiftSubmit",
                 "EscapeNextFloor", "EscapeBag", "EscapeOpen", "EscapePreview", "EscapeFight",
                 "DailyMarketBuyClick", "WorkMarketBuyClick", "WorkAutoMatch", "WorkAutoConfirm",
                 *SESSION_GATES, "SessionXP", "SessionDailyPlay", "SessionXPPlay", "SessionAccelerate",
                 "SessionDailyExchange", "SessionXPExchange", "SessionDailyVoucher", "SessionXPVoucher"}


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def fields(obj: dict, allowed: set[str], where: str) -> None:
    require(isinstance(obj, dict) and obj.keys() <= allowed, f"{where} 存在不支持的配置")

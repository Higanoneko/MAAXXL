"""自定义动作的显式登记表：`名称 → 实例`。

Pipeline 里的 `action: Custom` 用 `custom_action` 字段引用这里的键名。
这里只登记。业务判断由各领域模块提供。
"""

from __future__ import annotations

from custom.action.finish import FinishRoute
from custom.action.rooms import RoomsRoute
from custom.action.story import StoryRoute
from custom.action.expedition import ExpeditionRecord
from custom.action.dispatch import DispatchRoute
from custom.action.recovery import RecoverTransition
from custom.action.sweep import SweepRoute
from custom.action.stable import WaitStable
from market.event_actions import EventMarketRoute

from custom.action.market import (
    MarketRefreshAction,
    DailyMarketHideSoldFixMark,
    DailyMarketMarkFailed,
    DailyMarketMaxVerify,
    DailyMarketPanelGuard,
    DailyMarketPickAction,
    DailyMarketRewardClose,
)

ACTIONS = {
    "End.Route": FinishRoute(),
    "Battle.SweepRoute": SweepRoute(),
    "Story.Route": StoryRoute(),
    "Expedition.Record": ExpeditionRecord(),
    "Rooms.Route": RoomsRoute(),
    "Flow.Recover": RecoverTransition(),
    WaitStable.name: WaitStable(),
    "Work.Route": DispatchRoute(),
    "DailyMarket.PickAction": DailyMarketPickAction(),
    "Market.Refresh": MarketRefreshAction(),
    EventMarketRoute.name: EventMarketRoute(),
    "DailyMarket.HideSoldFixMark": DailyMarketHideSoldFixMark(),
    "DailyMarket.PanelGuard": DailyMarketPanelGuard(),
    "DailyMarket.MaxVerify": DailyMarketMaxVerify(),
    "DailyMarket.RewardClose": DailyMarketRewardClose(),
    "DailyMarket.MarkFailed": DailyMarketMarkFailed(),
}

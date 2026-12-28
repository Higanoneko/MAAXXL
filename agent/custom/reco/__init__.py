"""自定义识别的显式登记表：`名称 → 实例`。

Pipeline 里的 `recognition: Custom` 用 `custom_recognition` 字段引用这里的键名。
"""

from __future__ import annotations

from custom.reco.rooms import RoomsView
from custom.reco.story import StoryView
from custom.reco.daily_market import DailyMarketPick
from custom.reco.payment import MarketPaymentGuard
from custom.reco.dispatch import DispatchView
from custom.reco.quests import QuestRead
from custom.reco.potion import PotionCost, PotionReceived
from custom.reco.material import MaterialBudget, MaterialCost, StandardCost, SweepPlan

RECOGNITIONS = {
    "Battle.SweepPlan": SweepPlan(),
    "Story.View": StoryView(),
    "Rooms.View": RoomsView(),
    "Battle.PotionCost": PotionCost(),
    "Battle.PotionReceived": PotionReceived(),
    "Battle.MaterialBudget": MaterialBudget(),
    "Battle.MaterialCost": MaterialCost(),
    "Battle.StandardCost": StandardCost(),
    "Work.View": DispatchView(),
    "Quest.Read": QuestRead(),
    "DailyMarket.Pick": DailyMarketPick(),
    "Market.PaymentGuard": MarketPaymentGuard(),
}

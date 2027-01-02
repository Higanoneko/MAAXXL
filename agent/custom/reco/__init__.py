"""自定义识别的显式登记表：`名称 → 实例`。

Pipeline 里的 `recognition: Custom` 用 `custom_recognition` 字段引用这里的键名。
"""

from __future__ import annotations

from custom.reco.bells import BellCarousel, BellFunds
from custom.reco.dialog import DialogCancel
from custom.reco.escape import EscapeView
from custom.reco.guild import GuildView
from custom.reco.rooms import RoomsView
from custom.reco.story import StoryView
from custom.reco.daily_market import DailyMarketPick
from custom.reco.payment import MarketPaymentGuard, MarketTicketGuard
from market.event_actions import EventMarketView
from custom.reco.dispatch import DispatchView
from custom.reco.queue import QueueHome, QueuePage
from custom.reco.material import BatchCanCancel, MaterialBudget, MaterialCost, StandardCost, SweepPlan

RECOGNITIONS = {
    EscapeView.name: EscapeView(),
    BellCarousel.name: BellCarousel(),
    BellFunds.name: BellFunds(),
    QueueHome.name: QueueHome(),
    QueuePage.name: QueuePage(),
    DialogCancel.name: DialogCancel(),
    "Battle.SweepPlan": SweepPlan(),
    BatchCanCancel.name: BatchCanCancel(),
    "Story.View": StoryView(),
    "Rooms.View": RoomsView(),
    "Battle.MaterialBudget": MaterialBudget(),
    "Battle.MaterialCost": MaterialCost(),
    "Battle.StandardCost": StandardCost(),
    "Guild.View": GuildView(),
    "Work.View": DispatchView(),
    "DailyMarket.Pick": DailyMarketPick(),
    "Market.PaymentGuard": MarketPaymentGuard(),
    "Market.TicketGuard": MarketTicketGuard(),
    EventMarketView.name: EventMarketView(),
}

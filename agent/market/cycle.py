"""单次任务内市集刷新状态。券只在刷新框可见，购买余额则在商品列表和购买面板可见。"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, auto

from .currency import COIN, DIAMOND, ESSENCE
from .payment import Order


class Phase(Enum):
    PROBE = auto()      # 首次查券，只取消
    SHOP = auto()       # 核验过余额，允许按名单购物
    RENEW = auto()      # 本页已买完，检查是否可以扣券
    SUBMIT = auto()     # 本轮唯一一次刷新许可
    RECEIPT = auto()    # 等待扣券回执，只取消
    STOP = auto()


@dataclass(frozen=True)
class Reserves:
    currency: str
    tickets: int
    money: int

    @property
    def kind(self):
        return "sale_catalog" if self.currency == DIAMOND else "essence_shuffle"

    @property
    def market(self):
        return "DailyMarket" if self.currency == DIAMOND else "EssenceMarket"

    @classmethod
    def from_node(cls, node: str, fields: dict) -> Reserves:
        currency = {"DailyMarketRefresh": DIAMOND, "EssenceMarketRefresh": ESSENCE}[node]
        values = fields.get("ticket_reserve"), fields.get("balance_reserve")
        if any(type(n) is not int or not 0 <= n <= 999_999_999 for n in values):
            raise ValueError("市集保留量必须为非负整数")
        return cls(currency, *values)


def different(before: tuple[str, ...], after: tuple[str, ...]) -> bool:
    """缺图、遮挡或剩余库存变化不能证明已换货。至少一对同位置有效名称发生变化。"""
    return any(a and b and a != b for a, b in zip(before, after))


@dataclass
class Cycle:
    limits: Reserves
    phase: Phase = Phase.PROBE
    tickets: int | None = None
    money: int | None = None
    previous: tuple[str, ...] = ()
    rounds: int = 0
    reason: str = ""

    def stop(self, reason: str) -> None:
        self.reason = reason
        self.phase = Phase.STOP

    def check_money(self, value: int | None) -> None:
        if type(value) is not int or value < 0:
            self.stop("余额或币种不明确")
        elif self.money is not None and value != self.money:
            self.stop("余额与上次确认的收支不符")
        elif value <= self.limits.money:
            self.stop(f"余额 {value:,} 已达保留量 {self.limits.money:,}")
        else:
            self.money = value

    def check_tickets(self, value: int | None) -> None:
        """只有已完成本页购物且两次券数一致才可进入提交态。"""
        if type(value) is not int or value < 0:
            self.stop("未确认对应刷新券和单张费用，禁止付费刷新")
        elif self.phase is Phase.RECEIPT:
            if self.tickets is None or value != self.tickets - 1 or value < self.limits.tickets:
                self.stop("未确认恰好扣除一张刷新券，停止且不重试")
            else:
                self.tickets = value
                self.phase = Phase.SHOP
        elif self.phase not in (Phase.PROBE, Phase.RENEW):
            self.stop("刷新操作顺序异常")
        elif value <= self.limits.tickets:
            self.stop(f"刷新券 {value} 张，保留 {self.limits.tickets} 张")
        elif self.phase is Phase.PROBE:
            self.tickets = value
            self.phase = Phase.SHOP
        elif self.tickets != value or self.money is None or self.money <= self.limits.money:
            self.stop("刷新前余额变化，停止用券")
        else:
            self.phase = Phase.SUBMIT

    def can_submit(self, count: int | None) -> bool:
        return bool(self.phase is Phase.SUBMIT and any(self.previous) and self.money is not None
                    and self.money > self.limits.money and type(count) is int
                    and count == self.tickets and count > self.limits.tickets)

    def charged(self, order: Order) -> None:
        if self.phase is not Phase.SHOP or order.node != self.limits.market + "BuyClick":
            self.stop("购买回执与当前市集不符")
            return
        if order.currency == COIN and self.limits.currency == DIAMOND:
            return
        if (order.currency != self.limits.currency or order.balance is None or order.balance != self.money
                or order.reserve != self.limits.money or type(order.quantity) is not int or order.quantity <= 0
                or order.quantity > order.allowed_count(order.panel_limit or 0)):
            self.stop("购买回执与本轮订单不符")
            return
        self.money -= order.unit_price * order.quantity

    def ready(self, names: tuple[str, ...]) -> None:
        if self.phase is not Phase.SHOP or not self.tickets or self.tickets <= self.limits.tickets:
            self.stop("已达刷新券保留量")
        elif not any(names):
            self.stop("无法确认本轮商品内容")
        else:
            self.previous = names
            self.phase = Phase.RENEW

    def returned(self) -> None:
        if self.phase is not Phase.SUBMIT or not self.tickets:
            self.stop("刷新后缺少对应的提交记录")
        elif self.tickets == 1 and self.limits.tickets == 0:
            # 用完最后一张后可能改为虹石报价。仍须确认换货，绝不再次点刷新。
            self.tickets = 0
            self.phase = Phase.SHOP
        else:
            self.phase = Phase.RECEIPT

    def check_stock(self, current: tuple[str, ...]) -> None:
        if self.previous:
            if not different(self.previous, current):
                self.stop("未确认新货架，停止且不重复刷新")
                return
            self.previous = ()
            self.rounds += 1

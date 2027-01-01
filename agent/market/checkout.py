"""从一次选品结果构造本单的提交目标。只读配置与本轮余额，不触发框架动作。"""

from __future__ import annotations

from utils.params import as_bool
from .currency import ESSENCE
from .cycle import Cycle, Phase
from .infra.text import ZONE_FREE
from .payment import Order
from .rules import quote_matches, rules_from_attach


def authorize_purchase(pick: str, detail: dict, params: dict, attach: dict,
                       cycle: Cycle | None) -> tuple[str, Order | None]:
    """免费领取没有付费订单。任何不一致都必须在打开商品之前拦截。"""
    rules = rules_from_attach(attach, as_bool=as_bool)
    if pick != rules.market + "Pick" or as_bool(attach.get("preview_only")):
        raise ValueError("预览模式或市集与选品入口不一致")
    if cycle and (cycle.phase is not Phase.SHOP or cycle.limits.market != rules.market):
        raise ValueError("刷新任务尚未允许在当前市集选购")

    name, zone = detail.get("item"), detail.get("zone")
    price, currency = detail.get("price"), detail.get("currency")
    if not name:
        raise ValueError("缺少选品结果")
    if zone == ZONE_FREE:
        free = params.get("free_node")
        if free != "DailyMarketBuyFreeClick" or not rules.permits_free(price):
            raise ValueError("免费标记与市集或价格不一致")
        return free, None

    paid = params.get("paid_node")
    if paid != rules.market + "BuyClick" or not rules.permits_paid(zone, name):
        raise ValueError("未获该市集和商品的付费授权")
    if not quote_matches(zone, name, currency, price):
        raise ValueError("未确认商品规格、币种和单价")

    # 连续购物仅为本轮受限币种保留余额。每日市集的金币不占用虹石额度。
    guarded = cycle is not None and currency == cycle.limits.currency
    reserve = cycle.limits.money if guarded else 0
    money = None
    if guarded or currency == ESSENCE:
        money = detail.get("money")
        if type(money) is not int or money - price < reserve or (guarded and money != cycle.money):
            raise ValueError("未确认可用余额")
    return paid, Order(name, currency, price, paid, balance=money, reserve=reserve)

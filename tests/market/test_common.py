"""所有市集共享面板，但订单、收据和失败出口必须指向本次选品的市集。"""


import pytest

from tests import ROOT
from market.checkout import authorize_purchase
from market.currency import COIN, DIAMOND, ESSENCE, WORK
from market.cycle import Cycle, Phase, Reserves
from market.fragments import fragments
from market.infra.text import ZONE_COIN, ZONE_DISCOUNT, ZONE_ESSENCE, ZONE_FREE, ZONE_WORK
from market.payment import Order
from tools.pipeline_nodes import load_pipeline


GRAPH = load_pipeline(ROOT / "assets/resource/base/pipeline/market")
ORDINARY = ("DailyMarket", "WorkMarket", "EssenceMarket")


def routes(market):
    return GRAPH[market + "Pick"]["action"]["param"]["custom_action_param"]


@pytest.mark.parametrize("market", ORDINARY)
def test_common_panel_keeps_only_the_current_market_routes(market):
    pick = GRAPH[market + "Pick"]
    config = routes(market)
    assert pick["attach"] == {"carrier": market + "Config"}
    assert pick["next"] == [config["panel_node"]] == ["MarketPanelReady"]
    assert pick["anchor"] == {
        "MarketReview": "MarketPanelVerify", "MarketShelf": market + "Unchecked",
        "MarketAfterCancel": market + "MarkFailed", "MarketFailure": market + "FailureCleanup",
    }
    assert GRAPH["MarketPanelVerify"]["next"] == [config["quantity_node"]] == ["MarketMaxClick"]
    assert GRAPH["MarketMaxClick"]["next"] == ["DailyMarketAborted"]
    assert config["paid_node"] == market + "BuyClick"
    assert config.get("free_node") == ("DailyMarketBuyFreeClick" if market == "DailyMarket" else None)
    for node in (market + "MarkFailed", market + "FailureCleanup", market + "HideSoldRestore"):
        assert GRAPH[node]["recognition"]["param"]["all_of"] == [market + "Unchecked"]
    assert GRAPH[market + "Unchecked"]["recognition"]["param"]["all_of"] == [
        market + "PageReady", "DailyMarketUncheckedBox",
    ]
    assert GRAPH[market + "BuyClick"]["recognition"]["param"]["custom_recognition"] == "Market.PaymentGuard"
    assert GRAPH[market + "BuyClick"]["on_error"] == ["MarketCancelUnconfirmed", market + "FailureCleanup"]


def test_event_uses_its_own_pricing_and_cannot_fall_back_to_a_regular_order():
    assert GRAPH["EventMarketScan"]["anchor"] == {
        "MarketReview": "EventMarketMax", "EventMarketDirectPay": "EventMarketPay",
        "MarketAfterCancel": "EventMarketFailure", "MarketShelf": "EventMarketVisible",
        "MarketFailure": "EventMarketFailure",
    }
    assert GRAPH["EventMarketOpen"]["next"] == ["MarketPanelReady"]
    assert GRAPH["EventMarketPay"]["on_error"] == ["MarketCancelUnconfirmed", "EventMarketFailure"]
    for name in ("EventMarketOpen", "EventMarketPay", "EventMarketMax"):
        assert GRAPH[name]["recognition"]["param"]["custom_recognition"] == "EventMarket.View"


def test_receipts_and_refreshes_return_to_bound_shelf_without_repeating_submit():
    for key in (*[m + "BuyClick" for m in ORDINARY], "DailyMarketBuyFreeClick", "EventMarketPay"):
        assert GRAPH[key]["next"] == ["MarketRewardClose"]
    assert GRAPH["MarketRewardClose"]["recognition"]["param"]["all_of"] == ["RewardPopupVisible_Template"]
    for key in ("MarketRewardClose", "MarketRefreshCancel", "MarketRefreshAdvance"):
        assert GRAPH[key]["next"] == ["[Anchor]MarketShelf"]
    assert GRAPH["MarketPanelCancel"]["next"] == ["[Anchor]MarketAfterCancel"]
    for key in ("MarketCancelUnconfirmed", "MarketRefreshAbortDialog"):
        assert GRAPH[key]["next"] == ["[Anchor]MarketFailure"]
    assert GRAPH["MarketRefreshCommit"]["on_error"] == []


def select(market, detail, *, settings=None, change=None, cycle=None):
    attach = {**GRAPH[market + "Config"]["attach"], **(settings or {})}
    return authorize_purchase(market + "Pick", detail, {**routes(market), **(change or {})}, attach, cycle)


def test_free_paid_and_preview_do_not_share_authorization():
    free = dict(item="能量饮料", zone=ZONE_FREE, price=0)
    assert select("DailyMarket", free) == ("DailyMarketBuyFreeClick", None)
    only_free = {"buy_coin": False, "buy_discount": False}
    assert select("DailyMarket", free, settings=only_free) == ("DailyMarketBuyFreeClick", None)
    assert select("DailyMarket", dict(free, price=None)) == ("DailyMarketBuyFreeClick", None)
    for invalid in (None, False, "0"):
        with pytest.raises(ValueError):
            select("DailyMarket", dict(free, price=invalid), settings=only_free)
    for market in ORDINARY:
        with pytest.raises(ValueError):
            select(market, free, settings={"preview_only": True})
        with pytest.raises(ValueError):
            select(market, dict(free, price=1))
        if market != "DailyMarket":
            with pytest.raises(ValueError):
                select(market, free, change={"free_node": "DailyMarketBuyFreeClick"})


def test_quote_and_destination_must_belong_to_the_same_market():
    shard = next(f for f in fragments() if f.tier == "M")
    for market, name, zone, price, currency, config in (
        ("WorkMarket", "金酒铃", ZONE_WORK, 15000, WORK, {"pick_work_金酒铃": True}),
        ("DailyMarket", "能量饮料", ZONE_DISCOUNT, 8, DIAMOND, {"pick_discount_能量饮料": True}),
        ("EssenceMarket", shard.name, ZONE_ESSENCE, 3000, ESSENCE, {"pick_tier_M": True}),
    ):
        item = dict(item=name, price=price, currency=currency, zone=zone, money=20000)
        paid = market + "BuyClick"
        assert select(market, item, settings=config) == (
            paid, Order(name, currency, price, paid, balance=20000 if currency == ESSENCE else None),
        )
        for other in set(ORDINARY) - {market}:
            with pytest.raises(ValueError):
                select(market, item, settings=config, change={"paid_node": other + "BuyClick"})
        for invalid in ({"currency": COIN}, {"price": True}, {"price": 0}, {"price": None}):
            with pytest.raises(ValueError):
                select(market, {**item, **invalid}, settings=config)
        with pytest.raises(ValueError):
            select(market, item, settings={**config, "preview_only": True})


def test_daily_refresh_reserves_gems_only_for_discount_items():
    cycle = Cycle(Reserves(DIAMOND, 10, 500), phase=Phase.SHOP, money=508)
    item = dict(item="能量饮料", price=8, currency=DIAMOND, zone=ZONE_DISCOUNT, money=508)
    cfg = {"pick_discount_能量饮料": True, "pick_coin_能量饮料": True}
    _, order = select("DailyMarket", item, settings=cfg, cycle=cycle)
    assert order.allowed_count(5) == 1
    for bad in (None, 507, 509):
        with pytest.raises(ValueError):
            select("DailyMarket", dict(item, money=bad), settings=cfg, cycle=cycle)
    coin = dict(item, zone=ZONE_COIN, currency=COIN)
    _, order = select("DailyMarket", coin, settings=cfg, cycle=cycle)
    assert order.balance is None and order.reserve == 0
    cycle.phase = Phase.SUBMIT
    with pytest.raises(ValueError):
        select("DailyMarket", coin, settings=cfg, cycle=cycle)

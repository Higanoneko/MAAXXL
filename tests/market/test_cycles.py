"""公开市集规则测试。只使用包内表格和合成数据，不读取账号截图。"""

from collections import Counter
from dataclasses import replace
from types import SimpleNamespace

import pytest

from tests import ROOT
from market.currency import COIN, DIAMOND, ESSENCE, WORK
from market.cycle import Cycle, Phase, Reserves, different
from market.fragments import fragments, selected_names
from market.infra.grid import CellRect
from market.infra.text import ZONE_ESSENCE, ZONE_WORK
from market.items import MarketItem
from market.payment import Order, parse_quantity
from market.rules import rules_from_attach
from market.work import offers, weekly_stock_complete
from tools.pipeline_nodes import load_pipeline
from utils.params import as_bool


def item(name, price=3000, zone=ZONE_ESSENCE, currency=ESSENCE):
    return MarketItem(1, CellRect(0, 0, 143, 205, 0, 0),
                      name=name, price=price, zone=zone, currency=currency)


def test_essence_conversion_before_or_after_the_first_shelf_frame():

    folder = ROOT / "assets/resource/base/pipeline/market"
    nodes = load_pipeline(folder)
    for market in ("DailyMarket", "EssenceMarket"):
        assert nodes[market + "Refresh"]["next"] == ["GemDialog", market]
        assert nodes[market + "RefreshOpen"]["on_error"] == ["MarketRefreshAbort"]
    assert nodes["MarketRefreshAbort"]["next"] == [
        "MarketRefreshGem", "MarketRefreshAbortDialog", "[Anchor]MarketFailure",
    ]
    for source in ("EssenceMarket", "EssenceMarketOpen", "EssenceMarketSelectTab", "EssenceMarketPageReady"):
        assert "EssenceConversionClose" in nodes[source]["next"]
    close = nodes["EssenceConversionClose"]
    assert close["recognition"]["param"]["all_of"] == ["EssenceConversionResult", "EssenceConversionOnlyButton"]
    assert close["next"] == ["EssenceMarketPageReady"]


def test_ordinary_selection_and_explicit_xxl_are_separate():
    by_tier = Counter(f.tier for f in fragments())
    assert by_tier == {"M": 15, "L": 12, "XL": 8, "XXL": 47}
    assert all(f.image.is_file() for f in fragments())
    default = {"pick_tier_" + tier: True for tier in ("M", "L", "XL")}
    assert set(selected_names(default)) == {f.name for f in fragments() if f.tier != "XXL"}
    chosen = [f for f in fragments() if f.tier == "XXL"]
    a, b, c = chosen[0], chosen[1], chosen[-1]
    settings = {"market": "essence", "pick_shard_" + a.id: True,
                "pick_shard_" + b.id: False, "pick_shard_" + c.id: True}
    assert selected_names({}) == ()
    assert selected_names(settings) == (a.name, c.name)
    assert set(selected_names({**settings, **default})) == set(selected_names(default)) | {a.name, c.name}
    assert len(selected_names({**default, **{"pick_shard_" + f.id: True for f in chosen}})) == len(fragments())
    rules = rules_from_attach(settings, as_bool=as_bool)
    assert rules.wants(item(a.name)) and rules.wants(item(c.name))
    assert not rules.wants(item(b.name))
    for change in ({"name": a.name[:-1]}, {"price": None}, {"currency": DIAMOND},
                   {"currency": WORK}, {"currency": COIN}, {"price": 0}, {"sold_out": True}):
        assert not rules.wants(replace(item(a.name), **change))


@pytest.mark.parametrize("value", [None, False, 1, "true", "Yes", [], {}])
def test_only_explicit_xxl_icon_checks_authorize_shards(value):
    ordinary = next(f for f in fragments() if f.tier == "M")
    settings = {"xxl_mode": "search", "xxl_ids": "10425,10446", "pick_tier_XXL": True,
                "pick_shard_99999": True, "pick_shard_" + ordinary.id: True, "pick_shard_10425": value}
    assert selected_names(settings) == ()
    assert selected_names({**settings, "pick_shard_10446": True}) == ("代号XY的碎片",)


@pytest.mark.parametrize("shard", [f for f in fragments() if f.tier == "XXL"], ids=lambda f: f.id)
def test_each_icon_authorizes_just_one_character(shard):
    assert selected_names({"pick_shard_" + shard.id: True}) == (shard.name,)


def test_weekly_variants_require_exact_names_and_prices():
    table = offers()
    assert len(table) == 17 and len({name for name, _ in table}) == 14
    stock = [item(name, price, ZONE_WORK, WORK) for name, price in table]
    assert weekly_stock_complete(stock[::-1])
    assert not weekly_stock_complete(stock[:-1])
    assert not weekly_stock_complete([stock[0]] * 17)
    assert not weekly_stock_complete([replace(stock[0], price=stock[6].price), *stock[1:]])
    assert not weekly_stock_complete([replace(stock[0], price=1), *stock[1:]])
    assert weekly_stock_complete([replace(stock[0], sold_out=True, price=None), *stock[1:]])
    rules = rules_from_attach({"market": "work", "pool": list({name for name, _ in table}),
                               "buy_work": True, "pick_work_金酒铃": True, "pick_work_虹石": True},
                              as_bool=as_bool)
    assert {(i.name, i.price) for i in rules.plan(stock)} == {
        ("金酒铃", 35000), ("金酒铃", 15000), ("虹石", 5000)}
    bell = item("金酒铃", 35000, ZONE_WORK, WORK)
    for change in ({"price": 25000}, {"sold_out": True}, {"price": None, "preview_price": 35000},
                   {"name": "金酒铃小福袋"}, {"currency": DIAMOND}, {"zone": ZONE_ESSENCE}):
        assert not rules.wants(replace(bell, **change))


def test_weekly_targets_include_every_selected_pack_and_ignore_other_stock():
    stock = [item(name, price, ZONE_WORK, WORK) for name, price in offers()]
    top = stock[:15]
    chosen = ("金酒铃", "虹石")
    assert weekly_stock_complete(top, names=chosen)
    for incomplete in ((), ("未知商品",), (*chosen, "精华"), (*chosen, "符纹墨水")):
        assert not weekly_stock_complete(top, names=incomplete)
    bell, gems, single = top[1], top[4], top[7]
    assert not weekly_stock_complete([bell, gems], names=chosen)
    assert not weekly_stock_complete([bell, gems, bell], names=chosen)
    assert not weekly_stock_complete([bell, replace(gems, price=10), single], names=chosen)
    sold = [replace(i, name="", raw_text=i.name, price=None, sold_out=True) for i in (bell, gems, single)]
    assert weekly_stock_complete(sold, names=chosen)
    assert weekly_stock_complete([sold[0], gems, single], names=chosen)
    assert not weekly_stock_complete(sold + [bell], names=chosen)
    assert not weekly_stock_complete([*sold[:2], replace(sold[-1], raw_text="")], names=chosen)


@pytest.mark.parametrize("label", ["购买数量", "購買數量", "Amount", "購入数", "구매 수량"])
def test_panel_label_and_ratio_may_be_separate_ocr_boxes(label):
    assert parse_quantity([label, "4/5"]) == (4, 5)
    assert parse_quantity([label, "1/10"]) == (1, 10)
    assert parse_quantity([label, "1/10", "4/5"]) == (None, None)
    assert parse_quantity([label + " 1", "0/10"]) == (None, None)
    assert parse_quantity(["库存", "1/10"]) == (None, None)


@pytest.mark.parametrize("initial,after,expected,clicks", [
    ((1, 1), [], 1, 0),
    ((1, 10), [(1, 10), (10, 10)], 10, 1),
    ((1, 25), [(25, 25)], 25, 1),  # 超过历史周限购和旧版加量步数
    ((4, 5), [(5, 5)], 5, 1),
    ((1, 5), [(1, 5)], None, 1),
    ((1, 5), [(3, 3)], None, 1),
    ((1, 5), [(None, None)], None, 1),
    ((None, None), [], None, 0),
])
def test_work_uses_max_once_and_never_submits_a_partial_order(monkeypatch, initial, after, expected, clicks):
    from market.actions import DailyMarketMaxVerify
    from market.catalog import Catalog
    from utils import session

    monkeypatch.setattr(session, "_SESSIONS", {})
    state = session.session_of(12345)
    state.pending_item = "金酒铃"
    state.catalog = Catalog()
    state.catalog.order = Order("金酒铃", WORK, 15000, "WorkMarketBuyClick")
    args = SimpleNamespace(task_detail=SimpleNamespace(task_id=12345), node_name="MarketMaxClick")
    frames = iter([initial, *after])
    inputs = []

    class Controller:
        def post_screencap(self):
            frame = next(frames, after[-1] if after else initial)
            status = SimpleNamespace(done=True, succeeded=True, cancelled=False)
            return SimpleNamespace(status=status, get=lambda: frame)

        def post_click(self, x, y):
            inputs.append((x, y))
            return SimpleNamespace(wait=lambda: SimpleNamespace(succeeded=True))

    def recognize(node, frame):
        assert node in ("MarketQuantityActive", "NavQuantity")
        active = frame[0] != frame[1]
        return SimpleNamespace(hit=active == (node == "MarketQuantityActive"), box=(514, 693, 88, 39))

    context = SimpleNamespace(tasker=SimpleNamespace(controller=Controller(), stopping=False), run_recognition=recognize)
    action = DailyMarketMaxVerify()
    monkeypatch.setattr(action, "_read", lambda context, order, image: image)
    monkeypatch.setattr(action, "STEP_WAIT", 0)
    assert action.run(context, args) == (expected is not None)
    assert state.catalog.order.quantity == state.catalog.order.panel_limit == expected
    assert inputs == [(583, 712)] * clicks


@pytest.mark.parametrize("key", ["ticket_reserve", "balance_reserve"])
@pytest.mark.parametrize("bad", [-1, 10**9, 1.2, True, None, "5", ""])
def test_reserves_require_nonnegative_integers(key, bad):
    fields = {"ticket_reserve": 10, "balance_reserve": 10_000}
    for node in ("DailyMarketRefresh", "EssenceMarketRefresh"):
        with pytest.raises(ValueError):
            Reserves.from_node(node, {**fields, key: bad})


def shop(*, tickets=11, floor=10, money=19_000):
    cycle = Cycle(Reserves.from_node("EssenceMarketRefresh",
                                     {"ticket_reserve": floor, "balance_reserve": 10_000}))
    cycle.check_money(money)
    if cycle.phase is not Phase.STOP:
        cycle.check_tickets(tickets)
    return cycle


@pytest.mark.parametrize("money,tickets", [(None, 11), (9999, 1000), (10000, 20), (11000, None),
                                           (11000, 0), (1_000_000, 9), (1_000_000, 10)])
def test_at_or_below_either_reserve_stops_before_initial_purchase(money, tickets):
    cycle = shop(tickets=tickets, money=money)
    assert cycle.phase is Phase.STOP and not cycle.can_submit(tickets)


def test_only_purchase_quantity_that_keeps_money_floor():
    cycle = shop()
    order = Order("A", ESSENCE, 3000, "EssenceMarketBuyClick", balance=cycle.money,
                  reserve=cycle.limits.money, panel_limit=5)
    assert order.allowed_count(5) == 3
    assert replace(order, balance=18_999).allowed_count(5) == 2
    assert replace(order, balance=12_999).allowed_count(5) == 0
    assert replace(order, unit_price=0).allowed_count(5) == 0
    cycle.charged(replace(order, quantity=3))
    assert cycle.money == 10_000
    cycle.check_money(10_000)
    assert cycle.phase is Phase.STOP
    for bad in ({"quantity": 4}, {"quantity": None}, {"reserve": 0}, {"balance": 20000},
                {"unit_price": 0}, {"panel_limit": 1}, {"quantity": -1}):
        cycle = shop()
        cycle.charged(replace(order, **{"quantity": 3, **bad}))
        assert cycle.money == 19_000 and cycle.phase is Phase.STOP


def test_daily_coins_do_not_reduce_diamond_allowance():
    cycle = Cycle(Reserves.from_node("DailyMarketRefresh",
                                     {"ticket_reserve": 50, "balance_reserve": 500}))
    cycle.check_money(501)
    cycle.check_tickets(51)
    cycle.charged(Order("A", COIN, 100, "DailyMarketBuyClick", 10))
    assert cycle.money == 501 and cycle.limits.kind == "sale_catalog"
    cycle.check_money(502)
    assert cycle.phase is Phase.STOP


def test_one_ticket_per_distinct_stock_including_last_ticket():
    cycle = shop(tickets=2, floor=0)
    assert cycle.limits.kind == "essence_shuffle"
    for i in (2, 1):
        assert cycle.phase is Phase.SHOP
        assert not cycle.can_submit(i)
        cycle.ready(("A", "B", str(i)))
        assert not cycle.can_submit(i)
        cycle.check_tickets(i)
        assert cycle.can_submit(i)
        assert all(not cycle.can_submit(bad) for bad in (None, i - 1, i + 1))
        cycle.returned()
        assert not cycle.can_submit(i)
        if i > 1:
            assert cycle.phase is Phase.RECEIPT
            cycle.check_tickets(i - 1)
        assert cycle.phase is Phase.SHOP and cycle.tickets == i - 1
        cycle.check_stock(("A", "B", str(i - 1)))
        assert cycle.rounds == 3 - i
    cycle.ready(("A", "B", "0"))
    assert cycle.phase is Phase.STOP and not cycle.can_submit(0)


@pytest.mark.parametrize("seen", [None, 11, 9, 12, 0])
def test_unconfirmed_debit_never_allows_second_submission(seen):
    cycle = shop()
    cycle.ready(("A",))
    cycle.check_tickets(11)
    cycle.returned()
    cycle.check_tickets(seen)
    assert cycle.phase is Phase.STOP and not cycle.can_submit(11)


def test_stock_proof_does_not_use_price_animation_or_blank_cells():
    assert not different(("A", "", "C"), ("A", "B", ""))
    assert different(("A", "B"), ("B", "A"))
    cycle = shop()
    cycle.ready(("", ""))
    assert cycle.phase is Phase.STOP
    cycle = shop()
    cycle.ready(("A", "B"))
    cycle.check_tickets(11)
    cycle.returned()
    cycle.check_tickets(10)
    cycle.check_stock(("A", ""))
    assert cycle.phase is Phase.STOP and cycle.rounds == 0


def test_changed_balance_or_ticket_count_before_commit_stops():
    for value in (10, 12, None):
        cycle = shop()
        cycle.ready(("A",))
        cycle.check_tickets(value)
        assert cycle.phase is Phase.STOP and not cycle.can_submit(value)


def test_uncertain_slots_must_not_be_replaced_by_a_new_shelf():
    rules = rules_from_attach({"market": "essence", "pick_tier_XL": True}, as_bool=as_bool)
    shard = next(f.name for f in fragments() if f.tier == "XL")
    assert rules.unresolved(item(""))
    assert not rules.unresolved(replace(item(""), sold_out=True))
    assert not rules.unresolved(item(shard))
    assert rules.unresolved(item(shard, zone="full", currency=""))
    daily = rules_from_attach({"pool": ["金酒铃"], "pick_coin_金酒铃": True}, as_bool=as_bool)
    assert daily.unresolved(item("金酒铃", zone="full", currency=""))
    assert not daily.unresolved(item("金酒铃", zone="full", currency=DIAMOND))
    assert not daily.unresolved(item("金酒铃", zone="coin", currency=COIN))


def test_special_price_crop_does_not_change_other_products():
    from market.items import price_text_box

    box = 22, 1043, 117, 26
    assert price_text_box(box, "精华", work=True) == (22, 1043, 113, 26)
    assert price_text_box(box, "精华", work=False) == box
    assert price_text_box(box, "银酒铃", work=True) == box


@pytest.mark.parametrize("tier", ["M", "L", "XL", "XXL"])
def test_synthetic_shards_distinguish_same_art_on_list_and_panel(tier):
    """合成素材难度低于实拍。用于查错表、错路径、同图、歧义和尺寸错误。"""
    from types import SimpleNamespace
    import cv2
    import numpy as np

    from market.fragments import match_fragment, panel_fragment

    layout = SimpleNamespace(card_scale=1.0)
    cell = CellRect(0, 0, 142, 166, 0, 0)
    for shard in [f for f in fragments() if f.tier == tier]:
        image = np.full((560, 240, 3), 73, np.uint8)
        raw = cv2.imdecode(np.frombuffer(shard.image.read_bytes(), dtype=np.uint8), -1)
        for x, y, size in [(23, 22, 76), (138, 461, 83)]:
            source = cv2.resize(raw, (size, size), interpolation=cv2.INTER_AREA)
            alpha = source[:, :, 3:4].astype(np.float32) / 255
            image[y:y+size, x:x+size] = source[:, :, :3] * alpha + 73 * (1 - alpha)
        assert match_fragment(image, layout, cell).name == shard.name
        assert panel_fragment(image).name == shard.name

"""购买规则（`market.rules`）：分类总开关、名单、优先级。

用户 2026-09-20 定稿的模型：**免费必买（不给开关）**；打折与金币各有一个**总开关**，
总开关打开后再按名单逐件勾选。总开关与名单**正交**——关掉整类不会清空名单，
下次打开勾选还在。
"""

from __future__ import annotations

import pytest

from market.infra.layout import CellRect
from market.infra.text import ZONE_COIN, ZONE_DISCOUNT, ZONE_FREE, ZONE_FULL_PRICE
from market.items import MarketItem
from market.rules import (
    BUY_COIN_KEY,
    BUY_DISCOUNT_KEY,
    COIN_PREFIX,
    DISCOUNT_PREFIX,
    BuyRules,
    rules_from_attach,
)


def item(index: int, name: str, zone: str, *, price: int | None = 10, sold_out: bool = False) -> MarketItem:
    cell = CellRect(x=(index - 1) * 142, y=438, w=142, h=166, row=0, col=index - 1)
    return MarketItem(
        index=index, cell=cell, name=name, zone=zone, price=price, sold_out=sold_out, click=(0, 0),
        currency="coin" if zone == ZONE_COIN else "diamond",
    )


def pool_order(sequence) -> list[str]:
    return [entry.name for entry in sequence]


RULES = BuyRules(
    pool=("特卖型录", "速通票", "金酒铃", "能量饮料", "碎片重洗牌"),
    discount_names=("速通票", "特卖型录"),
    coin_names=("金酒铃", "能量饮料"),
)


# ---------------------------------------------------------------------------
# 免费：必买，且不提供开关
# ---------------------------------------------------------------------------


def test_free_is_always_bought_even_when_not_in_any_list():
    free = item(1, "碎片重洗牌", ZONE_FREE, price=0)
    assert RULES.wants(free)
    assert RULES.reason(free) == ""


def test_free_has_no_switch_in_the_rule_object():
    """免费不接受开关——它是白拿的，关掉没有意义（用户明确要求不给这一项）。"""
    assert not hasattr(RULES, "buy_free")
    rules = BuyRules(buy_discount=False, buy_coin=False)
    assert rules.wants(item(1, "碎片重洗牌", ZONE_FREE, price=0))


@pytest.mark.parametrize("price", [8, None])
def test_free_only_mode_requires_visible_zero_before_opening_the_panel(price):
    rules = BuyRules(buy_discount=False, buy_coin=False)
    assert not rules.wants(item(1, "能量饮料", ZONE_FREE, price=price))


def test_free_wins_over_every_other_zone():
    items = [
        item(1, "速通票", ZONE_DISCOUNT),
        item(2, "金酒铃", ZONE_COIN),
        item(3, "碎片重洗牌", ZONE_FREE, price=0),
    ]
    assert RULES.pick(items).name == "碎片重洗牌"


# ---------------------------------------------------------------------------
# 打折 / 金币：总开关 × 名单
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "zone,name,buy_discount,buy_coin,in_discount,in_coin,expected",
    [
        (ZONE_DISCOUNT, "速通票", True, True, True, False, True),
        (ZONE_DISCOUNT, "速通票", False, True, True, False, False),  # 总开关关掉
        (ZONE_DISCOUNT, "金酒铃", True, True, False, True, False),  # 不在打折名单里
        (ZONE_COIN, "金酒铃", True, True, False, True, True),
        (ZONE_COIN, "金酒铃", True, False, False, True, False),  # 总开关关掉
        (ZONE_COIN, "速通票", True, True, True, False, False),  # 不在金币名单里
        (ZONE_FULL_PRICE, "速通票", True, True, True, True, False),  # 原价永远不买
    ],
)
def test_switches_and_lists_are_orthogonal(
    zone, name, buy_discount, buy_coin, in_discount, in_coin, expected
):
    rules = BuyRules(
        discount_names=("速通票",) if in_discount else (),
        coin_names=("金酒铃",) if in_coin else (),
        buy_discount=buy_discount,
        buy_coin=buy_coin,
    )
    assert rules.wants(item(1, name, zone)) is expected


def test_turning_a_switch_off_keeps_the_list():
    """总开关关掉时名单必须原样保留，否则用户下次打开开关勾选就丢了。"""
    attach = {
        "pool": ["速通票"],
        f"{DISCOUNT_PREFIX}速通票": True,
        BUY_DISCOUNT_KEY: False,
    }
    rules = rules_from_attach(attach, as_bool=_as_bool)
    assert rules.discount_names == ("速通票",)
    assert rules.buy_discount is False
    assert not rules.wants(item(1, "速通票", ZONE_DISCOUNT))


@pytest.mark.parametrize("price,currency", [(None, "coin"), (0, "coin"), (-1, "coin"), (3, ""), (3, "diamond")])
def test_paid_item_requires_positive_price_and_matching_currency(price, currency):
    target = item(1, "能量饮料", ZONE_COIN, price=price)
    target.currency = currency
    assert not RULES.wants(target)
    assert "币种" in RULES.reason(target)


def test_sold_out_is_never_bought_even_when_free():
    assert not RULES.wants(item(1, "碎片重洗牌", ZONE_FREE, price=0, sold_out=True))
    assert RULES.reason(item(1, "碎片重洗牌", ZONE_FREE, price=0, sold_out=True)) == "已售完"


def test_pool_outsider_is_never_bought_even_with_a_badge():
    """池外的名字不参与名单匹配——`金酒铃小福袋` 这类会被挡掉，绝不会被误买。"""
    outsider = item(1, "", ZONE_DISCOUNT)
    outsider.raw_text = "金酒铃小福袋"
    assert not RULES.wants(outsider)
    assert "不在商品池里" in RULES.reason(outsider)


# ---------------------------------------------------------------------------
# 原因（日志）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "zone,expected",
    [
        (ZONE_DISCOUNT, "不在打折名单里"),
        (ZONE_COIN, "不在金币名单里"),
        (ZONE_FULL_PRICE, "原价商品不买"),
    ],
)
def test_reason_explains_every_refusal(zone, expected):
    item_ = item(1, "培欲房卡", zone)
    assert RULES.reason(item_) == expected


def test_reason_names_the_switch_when_it_is_off():
    rules = BuyRules(discount_names=(), buy_discount=False)
    assert rules.reason(item(1, "速通票", ZONE_DISCOUNT)) == "「打折商品」总开关关着"


# ---------------------------------------------------------------------------
# 优先级
# ---------------------------------------------------------------------------


def test_priority_is_free_then_discount_then_coin():
    items = [
        item(1, "金酒铃", ZONE_COIN),
        item(2, "速通票", ZONE_DISCOUNT),
        item(3, "碎片重洗牌", ZONE_FREE, price=0),
    ]
    assert pool_order(RULES.plan(items)) == ["碎片重洗牌", "速通票", "金酒铃"]


def test_list_order_is_the_priority_within_a_zone():
    rules = BuyRules(discount_names=("特卖型录", "速通票"))
    items = [item(1, "速通票", ZONE_DISCOUNT), item(2, "特卖型录", ZONE_DISCOUNT)]
    assert [entry.name for entry in rules.plan(items)] == ["特卖型录", "速通票"]


def test_pick_returns_none_when_nothing_is_wanted():
    assert RULES.pick([item(1, "培欲房卡", ZONE_FULL_PRICE)]) is None
    assert RULES.pick([]) is None


# ---------------------------------------------------------------------------
# attach → 规则
# ---------------------------------------------------------------------------


def _as_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def test_rules_from_attach_orders_names_by_the_pool():
    """池的顺序就是用户看到的优先级顺序；attach 里键的书写顺序不该影响结果。"""
    attach = {
        "pool": ["特卖型录", "速通票", "金酒铃"],
        f"{DISCOUNT_PREFIX}金酒铃": True,
        f"{DISCOUNT_PREFIX}特卖型录": True,
        f"{COIN_PREFIX}金酒铃": True,
    }
    rules = rules_from_attach(attach, as_bool=_as_bool)
    assert rules.discount_names == ("特卖型录", "金酒铃")
    assert rules.coin_names == ("金酒铃",)


def test_switches_default_to_on_for_old_configs():
    """老配置（只有名单、没有开关键）升级上来时行为不变：整类照买。"""
    rules = rules_from_attach({"pool": ["速通票"]}, as_bool=_as_bool)
    assert rules.buy_discount is True
    assert rules.buy_coin is True


def test_explicit_false_switch_is_honoured():
    attach = {"pool": ["速通票"], BUY_COIN_KEY: False}
    rules = rules_from_attach(attach, as_bool=_as_bool)
    assert rules.buy_coin is False
    assert rules.buy_discount is True

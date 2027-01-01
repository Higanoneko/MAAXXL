"""购买规则与优先级（纯函数，无框架依赖）。

市集的购买规则

1. **免费商品必买**，不提供开关——它是白拿的，关掉没有意义；
2. **打折商品 / 金币商品各有一个总开关**：关掉就整类不买，不必把名单里的勾一个个去掉；
3. 总开关打开时，再按 `assets/interface.json` 的商品名单逐件勾选。名单顺序即优先级。

## 规则表

| 分区 | 买不买 | 判据 |
| --- | --- | --- |
| 免费（FREE 徽标 / 价格 0） | **必买** | 只要没售完 |
| 打折（20% / 50% OFF 徽标） | 看总开关 + 名单 | `buy_discount` 且名字在 `discount_names` 里 |
| 金币（正向确认图标且无蓝色冲突） | 看总开关 + 名单 | `buy_coin` 且名字在 `coin_names` 里 |
| 打工代币 | 仅打工市集 | `buy_work` 和 `pick_work_<商品名>` 须均为布尔真 |
| 原价（钻石结算） | **不买** | 没有开关：原价钻石不值得自动买 |

**池外的名字一律不买。** `pool` 是权威全名表，决定「认不认识这件商品」——池里没有的名字
（如 `金酒铃小福袋`）不算目标。用户能勾的每一件商品都必须在池里，`tools/check_interface.py`
就是查这一条。

**总开关关掉时名单仍然保留**（用户下次打开开关，勾选不会丢）——所以 `buy_*` 与名单是
正交的两件事，不合并成一个「空名单」。
"""

from __future__ import annotations

from dataclasses import dataclass

from .fragments import fragments, selected_names
from .infra.text import ZONE_COIN, ZONE_DISCOUNT, ZONE_ESSENCE, ZONE_FREE, ZONE_FULL_PRICE, ZONE_WORK
from .items import MarketItem
from .payment import PAID_CURRENCIES
from .work import offers

# `attach` 里的键名（扁平键，见 `agent/utils/params.py` 的约定）。
POOL_KEY = "pool"
BUY_DISCOUNT_KEY = "buy_discount"
BUY_COIN_KEY = "buy_coin"
DISCOUNT_PREFIX = "pick_discount_"
COIN_PREFIX = "pick_coin_"

# 分区的优先级：免费 > 打折 > 金币。数字越小越先买。
ZONE_ORDER = {ZONE_FREE: 0, ZONE_DISCOUNT: 1, ZONE_COIN: 2, ZONE_FULL_PRICE: 3}


@dataclass(frozen=True)
class BuyRules:
    """一次任务内的购买规则。"""

    pool: tuple[str, ...] = ()
    discount_names: tuple[str, ...] = ()
    coin_names: tuple[str, ...] = ()
    buy_discount: bool = True
    buy_coin: bool = True
    work_market: bool = False
    buy_work: bool = False
    work_names: tuple[str, ...] = ()
    essence_market: bool = False
    fragment_names: tuple[str, ...] = ()

    @property
    def market(self) -> str:
        if self.essence_market:
            return "EssenceMarket"
        return "WorkMarket" if self.work_market else "DailyMarket"

    @property
    def has_paid_targets(self) -> bool:
        if self.essence_market:
            return bool(self.fragment_names)
        if self.work_market:
            return self.buy_work and bool(self.work_names)
        return bool(self.buy_discount and self.discount_names or self.buy_coin and self.coin_names)

    def wants(self, item: MarketItem) -> bool:
        """这一格要不要买（不含「现在能不能买」——那由 `item.sold_out` 管）。"""
        if not item.buyable_now:
            return False
        if item.zone == ZONE_FREE:
            return self.permits_free(item.price)
        return self.payment_matches(item) and self.permits_paid(item.zone, item.name)

    def permits_free(self, price: int | None) -> bool:
        """每日市集的仅免费模式要求货架零价。常规模式可凭徽标开窗，提交时都须确认零价。"""
        if self.market != "DailyMarket":
            return False
        if price is None:
            return self.buy_discount or self.buy_coin
        return type(price) is int and price == 0

    def permits_paid(self, zone: str, name: str) -> bool:
        """选品时及开面板前均按当前市集、总开关和逐项授权判断。"""
        if self.essence_market:
            return zone == ZONE_ESSENCE and name in self.fragment_names
        if self.work_market:
            return self.buy_work and zone == ZONE_WORK and name in self.work_names
        if zone == ZONE_DISCOUNT:
            return self.buy_discount and name in self.discount_names
        if zone == ZONE_COIN:
            return self.buy_coin and name in self.coin_names
        return False

    @staticmethod
    def payment_matches(item: MarketItem) -> bool:
        return quote_matches(item.zone, item.name, item.currency, item.price)

    def unresolved(self, item: MarketItem) -> bool:
        """售罄格不阻止换货。可售但身份不明时保留货架，防止花券跳过目标。"""
        if item.sold_out:
            return False
        if self.essence_market:
            return not item.name or item.zone != ZONE_ESSENCE
        if item.zone == ZONE_FREE:
            return not self.wants(item)
        if not (item.name or item.raw_text):
            return True
        if item.zone == ZONE_FULL_PRICE:
            # 无折扣的虹石商品是明确不买的。缺币种时无法排除目标金币品。
            return not item.currency and self.buy_coin and item.name in self.coin_names
        return self.permits_paid(item.zone, item.name) and not self.payment_matches(item)

    def reason(self, item: MarketItem) -> str:
        """不买的原因（写日志用）。**已经要买时返回空串。**"""
        if item.sold_out:
            return "已售完"
        if item.price_deferred:
            return "名单外商品，略过报价"
        if self.essence_market:
            if item.zone != ZONE_ESSENCE or not self.payment_matches(item):
                return "未确认精华或有效单价"
            return "" if item.name in self.fragment_names else "未指定该碎片"
        if self.work_market:
            if not self.buy_work:
                return "打工市集仅预览"
            if item.zone != ZONE_WORK or not self.payment_matches(item):
                return "未确认打工代币或有效单价"
            return "" if item.name in self.work_names else "不在打工市集名单里"
        if item.zone == ZONE_FREE:
            return "" if self.wants(item) else "免费标记缺少零价确认"
        if item.zone in (ZONE_DISCOUNT, ZONE_COIN) and not self.payment_matches(item):
            return "未确认币种或有效单价"
        if item.zone == ZONE_DISCOUNT:
            if not self.buy_discount:
                return "「打折商品」总开关关着"
            if item.name in self.discount_names:
                return ""
            if not item.known:
                return "名字不在商品池里"
            return "不在打折名单里"
        if item.zone == ZONE_COIN:
            if not self.buy_coin:
                return "「金币商品」总开关关着"
            if item.name in self.coin_names:
                return ""
            if not item.known:
                return "名字不在商品池里"
            return "不在金币名单里"
        return "原价商品不买"

    def rank(self, item: MarketItem) -> tuple[int, int, int]:
        """排序键：先按分区，再按名单顺序，最后按屏内编号。"""
        order = ZONE_ORDER.get(item.zone, 9)
        if self.work_market and item.name in self.work_names:
            among = self.work_names.index(item.name)
        elif item.zone == ZONE_DISCOUNT and item.name in self.discount_names:
            among = self.discount_names.index(item.name)
        elif item.zone == ZONE_COIN and item.name in self.coin_names:
            among = self.coin_names.index(item.name)
        else:
            # 免费商品不在名单里：排在同类名单项之前（它是白拿的，优先拿）
            among = -1
        return order, among, item.index

    def pick(self, items: list[MarketItem]) -> MarketItem | None:
        """从这一屏里挑下一件该买的（优先级：免费 > 打折 > 金币，同类按名单顺序）。"""
        candidates = [item for item in items if self.wants(item)]
        if not candidates:
            return None
        return min(candidates, key=self.rank)

    def plan(self, items: list[MarketItem]) -> list[MarketItem]:
        """这一屏里全部该买的，按购买顺序排列（日志与「还有几件要买」用）。"""
        return sorted((item for item in items if self.wants(item)), key=self.rank)


def quote_matches(zone: str, name: str, currency: str, price: int | None) -> bool:
    """货架选品和打开面板之前使用同一份报价规则。打工商品还须匹配包装规格。"""
    expected = PAID_CURRENCIES.get(zone)
    return bool(expected and expected == currency and type(price) is int and price > 0
                and (zone != ZONE_WORK or (name, price) in offers()))


def rules_from_attach(attach: dict, *, as_bool) -> BuyRules:
    """从载体节点的 `attach` 合并出一份规则。

    `attach` 是**浅合并一层**，所以每个 PI 的 checkbox case 只能往**自己的键**里写一个
    布尔值（`pick_discount_<商品名>`），名单在这里按 `pool` 的顺序合并出来——
    池的顺序就是用户看到的优先级顺序，改名或换序只动数据。

    `as_bool` 由调用方注入（`utils.params.as_bool`），本模块因此不依赖 agent 的其它层。
    """
    pool = [str(name) for name in attach.get(POOL_KEY, []) if str(name)]
    if attach.get("market") == "essence":
        return BuyRules(
            pool=tuple(f.name for f in fragments()), buy_discount=False, buy_coin=False,
            essence_market=True, fragment_names=selected_names(attach),
        )
    if attach.get("market") == "work":
        return BuyRules(
            pool=tuple(pool), buy_discount=False, buy_coin=False, work_market=True,
            buy_work=attach.get("buy_work") is True,
            work_names=tuple(name for name in pool if attach.get(f"pick_work_{name}") is True),
        )
    discount = [
        name for name in pool if as_bool(attach.get(f"{DISCOUNT_PREFIX}{name}"), default=False)
    ]
    coin = [name for name in pool if as_bool(attach.get(f"{COIN_PREFIX}{name}"), default=False)]
    return BuyRules(
        pool=tuple(pool),
        discount_names=tuple(discount),
        coin_names=tuple(coin),
        # 总开关缺省为**开**：老配置（只有名单、没有开关）升级上来时行为不变。
        buy_discount=as_bool(attach.get(BUY_DISCOUNT_KEY), default=True),
        buy_coin=as_bool(attach.get(BUY_COIN_KEY), default=True),
    )

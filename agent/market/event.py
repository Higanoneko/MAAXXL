"""活动市集的整行拼接、单向授权与回执。所有位置只在当前任务的货架中有效。"""
from __future__ import annotations

from dataclasses import dataclass, replace

from .event_vision import (
    COLUMNS, FORWARD, OTHER, PRODUCTS, PRODUCT_TIERS, REVERSE, SPECIAL, UNLIMITED, Offer, Page, SeekTop, correlation,
)


@dataclass(frozen=True)
class Policy:
    special: bool
    exchange: bool
    selected: tuple[str, ...]

    @classmethod
    def from_attach(cls, data):
        pool = tuple(data.get("pool", ()))
        if pool != PRODUCTS:
            raise ValueError("活动商品池和图鉴不一致")
        return cls(data.get("buy_special") is True, data.get("exchange_surplus") is True,
                   tuple(k for k in pool if data.get("pick_event_" + k) is True))


def special_indices(offers):
    """首两格之后连续的特殊币限购品。中途追加的商品和尾部古币不享受此授权。"""
    stop = 2
    for item in offers[2:]:
        if item.key != OTHER or not (item.sold or (item.slot == 0 and item.limited)):
            break
        stop += 1
    return range(2, stop)


def validate(offers):
    """允许中间增减商品和同名多档。首两格和末三格共同界定扫描范围。"""
    pair = {o.key: o for o in offers[:2]}
    if set(pair) != {FORWARD, REVERSE}:
        raise ValueError("活动代币报价不全")
    buy, reverse = pair[FORWARD], pair[REVERSE]
    if (buy.cost != 1 or buy.units <= 1 or reverse.units != 1 or reverse.cost <= 1
            or (buy.slot, reverse.slot) != (0, 1)):
        raise ValueError("双向报价或代币不匹配")
    if tuple(o.key for o in offers[-3:]) != UNLIMITED:
        raise ValueError("未确认底部的三种无限商品")
    for item in offers[2:]:
        if item.key != OTHER and item.key not in PRODUCTS:
            raise ValueError("活动货架中间出现异常报价")
        if item.sold:
            continue
        if item.slot not in (0, 1) or (not item.red and item.cost <= 0):
            raise ValueError(f"{item.key} 价格或币种异常")
        if item.key not in (OTHER, "回忆的古币") and item.slot != 1:
            raise ValueError(f"{item.key} 与资源币不符")


def pending_tier(offers, policy: Policy) -> tuple[str, tuple[int, ...]]:
    """只按已勾选商品的真实售罄状态解锁。红价、当轮买过和买到可购上限均不等于买完。"""
    if policy.special:
        remaining = tuple(i for i in special_indices(offers) if not offers[i].sold)
        if remaining:
            return SPECIAL, remaining
    for tier, keys in PRODUCT_TIERS:
        remaining = tuple(i for key in keys if key in policy.selected
                          for i, item in enumerate(offers) if item.key == key and not item.sold)
        if remaining:
            return tier, remaining
    return "", ()


def choose(offers, policy, done=frozenset()):
    """先锁定最高未完成档，再按组内清单顺序和同名货位顺序检查购买力。"""
    validate(offers)

    def available(index):
        item = offers[index]
        return index not in done and not item.sold and not item.red and item.cost > 0

    tier, wanted = pending_tier(offers, policy)
    if (policy.special and policy.exchange and tier != SPECIAL
            and any(i not in done and offers[i].slot == 1 for i in wanted)):
        # 仅为当前档兑换。中间夹有未确认的特殊币商品时保留余币。
        specials = special_indices(offers)
        forward = next(i for i in (0, 1) if offers[i].key == FORWARD)
        unresolved = any(o.key == OTHER and o.slot == 0 for o in offers[specials.stop:])
        if specials and not unresolved and available(forward):
            return forward
    return next((i for i in wanted if available(i)), None)


def same_art(a, b):
    # 留两像素容纳滚动落点和禁售蒙层造成的采样偏移。
    return correlation(a, b[2:-2, 2:-2]) >= 0.86


def _same(a, b):
    # 付款后其他格的价格颜色可能改变。红价读不出数字时仍可对齐，但不能付款。
    return ((a.key, a.slot, a.units) == (b.key, b.slot, b.units)
            and (a.key != OTHER or a.limited == b.limited)
            and (a.cost == b.cost or (a.red and not a.cost) or (b.red and not b.cost))
            and same_art(a.art, b.art))


def matching_offsets(known, page, *, extend=False):
    """同一排的五格都应吻合。清单建立时仅允许从尾部续接，不按滑动距离推定位次。"""
    for offset in range(0, len(known), COLUMNS):
        size = min(len(known) - offset, len(page.offers))
        if extend and (size < COLUMNS or offset + size < len(known)):
            continue
        if not extend and size < len(page.offers):
            continue
        if all(_same(a, b) for a, b in zip(known[offset:], page.offers)):
            yield offset


def same_wallet(before, after):
    return all(correlation(a, b) > 0.90 for a, b in zip(before.icons, after.icons))


@dataclass(frozen=True)
class Order:
    index: int
    page: Page
    item: Offer
    limit: int = 0

    @property
    def label(self):
        return SPECIAL if self.item.key == OTHER else self.item.key

    def check(self):
        if (self.item.key == REVERSE or self.item.slot not in (0, 1) or self.item.red
                or self.item.cost <= 0 or self.limit <= 0):
            raise ValueError("未授权的活动市集订单")
        if self.item.key == OTHER and (not self.item.limited or self.item.slot != 0):
            raise ValueError("没有该限定品的购买授权")
        if self.item.key == FORWARD and (self.item.slot != 0 or self.item.cost != 1 or self.item.units <= 1):
            raise ValueError("单向兑换报价不符")

    def balance_discrepancy(self, page):
        """余额只作辅助提示。主证据是领取弹窗、原货位图标和售罄或红价。"""
        deltas = [0, 0]
        deltas[self.item.slot] -= self.limit * self.item.cost
        if self.item.key == FORWARD:
            deltas[1] += self.item.units * self.limit
        return any(a is not None and b is not None and a + d != b
                   for a, b, d in zip(self.page.balances, page.balances, deltas))


@dataclass(frozen=True)
class Shopping:
    policy: Policy
    offers: tuple[Offer, ...] = ()
    page: Page | None = None
    complete: bool = False
    done: frozenset[int] = frozenset()
    order: Order | None = None
    # 本轮提交后只核对回执，绝不能从相同的面板取到第二次授权。
    submitted: bool = False
    seek: SeekTop | None = None
    positions: tuple[tuple[int, int, int], ...] = ()

    def finish_reason(self):
        tier, indices = pending_tier(self.offers, self.policy)
        if not indices:
            return "本期货架上没有未买完的勾选商品"
        names = "、".join(f"第{i+1}格" if tier == SPECIAL else self.offers[i].key for i in indices)
        if tier == PRODUCT_TIERS[-1][0]:
            return f"{tier}中的{names}仍在售，本轮没有可继续购买的商品"
        return f"价值锁生效，{tier}中的{names}尚未买完，保留余额，不进入下一档"

    def _receipt(self, page):
        order = self.order
        if not self.submitted or not order:
            raise ValueError("未收到活动市集提交记录")
        order.check()
        pos = order.item.cell.row * COLUMNS + order.item.cell.col
        if pos >= len(page.offers):
            raise ValueError("回执缺少原货位")
        after = page.offers[pos]
        if after.key != order.item.key or not same_art(order.item.art, after.art):
            raise ValueError("提交后商品位置或图标改变")
        if not after.sold and (not after.red or not _same(order.item, after)):
            raise ValueError("提交后原商品未售罄且未确认红价，停止购买")
        updated = list(self.offers)
        updated[order.index] = after
        if order.item.key == FORWARD:
            # 资源币增加，其他屏原有红价可能恢复。必须从首两格重新扫到末三格。
            if not page.top or after.sold:
                raise ValueError("未能复核兑换后的双向报价")
            updated = []
        return replace(self, offers=tuple(updated), complete=bool(updated), done=self.done | {order.index},
                       order=None, submitted=False, positions=())

    def inspect(self, page):
        if isinstance(page, SeekTop):
            if self.page or self.order:
                raise ValueError("活动代币报价丢失")
            if (self.seek and abs(self.seek.y - page.y) <= 2 and len(self.seek.row) == len(page.row)
                    and all(same_art(a, b) for a, b in zip(self.seek.row, page.row))):
                raise ValueError("货架未移动或无法确认首两格汇率")
            return replace(self, seek=page), "top"
        if self.page and not same_wallet(self.page, page):
            raise ValueError("活动代币图标改变")
        state = self._receipt(page) if self.order else self
        if not state.offers:
            if not page.top:
                raise ValueError("未确认首两格汇率")
            offset = 0
        else:
            matches = list(matching_offsets(state.offers, page, extend=not state.complete))
            if len(matches) != 1:
                raise ValueError("货架缺少唯一的重叠行，停止选购")
            offset = matches[0]
        # 每次读屏都更新可见格子的红价，不能继续使用付款前的购买力。
        refreshed = state.offers[:offset] + page.offers + state.offers[offset + len(page.offers):]
        if page.bottom and not state.complete:
            state = replace(state, positions=())
        state = replace(state, page=page, seek=None, offers=refreshed, complete=state.complete or page.bottom)
        route = "down"
        index = -1
        if state.complete:
            index = choose(state.offers, state.policy, state.done)
            if index is None:
                return state, "finish"
            if offset <= index < offset + len(page.offers):
                return replace(state, order=Order(index, page, page.offers[index - offset])), "open"
            if index < offset:
                route = "top"
        # 一笔付款可能令前一页的目标转红。切换到另一件后，允许经过刚才的中间页。
        position = (index, offset, page.offers[0].cell.y)
        if position in state.positions:
            raise ValueError("滚动未产生新的货架位置")
        return replace(state, positions=state.positions + (position,)), route

    def confirmed_target(self, page):
        """实际点击前重读当前页，不使用滑动前或识别前一帧的坐标。"""
        order = self.order
        if (not order or self.submitted or not isinstance(page, Page)
                or not same_wallet(order.page, page) or len(page.offers) != len(order.page.offers)
                or not all(_same(a, b) and a.red == b.red for a, b in zip(order.page.offers, page.offers))
                or choose(self.offers, self.policy, self.done) != order.index):
            return None
        cell = order.item.cell
        return page.offers[cell.row * COLUMNS + cell.col]

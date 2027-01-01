"""活动市集的框架边界。只报告本帧命中的控件，所有输入都在 Pipeline 中。"""
from __future__ import annotations

from dataclasses import replace

from maa.custom_action import CustomAction
from maa.custom_recognition import CustomRecognition

from utils.params import load_params
from utils.recognition import custom_detail, matcher
from utils.session import session_of
from utils.status import Status
from .panel import match_unique, read_titles
from .event import Policy, Shopping, special_indices
from .event_vision import FORWARD, PRODUCTS, SPECIAL, panel_matches, quantity, read_page
from .infra.page import panel_quantity_green


class EventMarketRoute(CustomAction):
    name = "EventMarket.Route"

    def run(self, context, argv):
        route = custom_detail(argv.reco_detail).get("route")
        if route == "finish" and session_of(argv.task_detail.task_id).hide_sold_toggled:
            route = "restore"
        target = load_params(argv.custom_action_param).get(route)
        return bool(target and context.override_next(argv.node_name, [target]))


class EventMarketView(CustomRecognition):
    name = "EventMarket.View"

    def analyze(self, context, argv):
        session = session_of(argv.task_detail.task_id)
        name, image = argv.node_name, argv.image
        status = Status(context, name)

        hit = matcher(context, image)
        try:
            state = session.event_market
            if name in ("EventMarketScan", "EventMarketOpen"):
                if not hit("EventMarketVisible"):
                    return None
                page = read_page(image, state.page.icons if state and state.page else None)
                if page is None:
                    return None
                if name == "EventMarketScan":
                    if state is None:
                        config = context.get_node_data("EventMarketPolicy") or {}
                        state = Shopping(Policy.from_attach(config.get("attach", {})))
                    updated, route = state.inspect(page)
                    if not state.offers and updated.offers:
                        forward = next(o for o in updated.offers[:2] if o.key == FORWARD)
                        status.note(f"首两格已交叉核对，1 枚特殊代币可换 {forward.units:,} 枚资源代币")
                    if updated.complete and not state.complete:
                        specials = special_indices(updated.offers)
                        status.note("活动市集完整清单 " + "、".join(
                            (SPECIAL if i in specials else o.key) +
                            ("（已拥有或售罄）" if o.sold else "（红价）" if o.red else f" × {o.cost:,}")
                            for i, o in enumerate(updated.offers)))
                    if updated.done != state.done:
                        status.note(f"已核对 {state.order.label} × {state.order.limit} 的回执及原货位")
                        if state.order.balance_discrepancy(page):
                            status.warn("顶栏余额与预计值不一致，已按原货位售罄或红价状态核对")
                    if route == "finish":
                        status.result(f"已核对 {len(updated.done)} 笔订单，{updated.finish_reason()}")
                    session.event_market = updated
                    return self.AnalyzeResult(box=(0, 410, 720, 716), detail={"route": route})
                offer = state and state.confirmed_target(page)
                if not offer:
                    return None
                order = replace(state.order, item=offer, page=page)
                session.event_market = replace(state, order=order)
                return self.AnalyzeResult(box=offer.cell.rel((30, 30, 62, 50)),
                                          detail={"item": order.label, "price": offer.cost, "index": order.index})
            if name not in ("EventMarketMax", "EventMarketPay") or not state or not state.order or state.submitted:
                return None
            order = state.order
            button = hit("DailyMarketBuyButton")
            amounts = quantity(image) if button else None
            if not amounts:
                return None
            count, cap = amounts
            if name == "EventMarketMax":
                if order.limit or count != 1 or cap <= 1 or not hit("MarketQuantityActive"):
                    return None
            elif (count != cap or cap != (order.limit or 1) or panel_quantity_green(image) < 3700
                    or not button.box or hit("MarketQuantityActive")):
                # 没点最大键时只允许天然的 1/1。数量没有变化时绝不能用原单价下单。
                return None
            if not panel_matches(image, order.page, order.item, count):
                return None
            # 自选包与惊喜包的同档图标相同。已收录商品的完整五语标题也须与勾选项一致。
            if order.item.key in PRODUCTS:
                titles = read_titles(context, image)
                if not match_unique(titles, order.item.key):
                    return None
            checked = replace(order, limit=cap)
            checked.check()
            if name == "EventMarketMax":
                session.event_market = replace(state, order=checked)
                return self.AnalyzeResult(box=(570, 701, 24, 22), detail={"limit": cap})
            session.event_market = replace(state, order=checked, submitted=True)
            total = count * order.item.cost
            status.note(f"核对通过，提交 {order.label} × {count}，合计 {total:,}")
            return self.AnalyzeResult(box=tuple(button.box), detail={
                "item": order.label, "quantity": count, "total": total,
                "exchange": order.item.key == FORWARD,
            })
        except ValueError as exc:
            status.warn(str(exc))
            return None

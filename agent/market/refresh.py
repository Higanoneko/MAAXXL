"""刷新框决策与 Maa 交互。进页、查看券数、取消、唯一一次确认、回到列表均在 Pipeline。"""
from __future__ import annotations

from maa.custom_action import CustomAction

from utils.capture import fresh_frames
from utils.params import as_bool, node_field
from utils.routing import select_route
from utils.session import session_of
from utils.status import Status
from .cycle import Cycle, Phase, Reserves
from .rules import rules_from_attach
from .wallet import tickets


def _fields(context, name):
    return node_field(context.get_node_data(name) or {}, "attach") or {}


def _start(context, node, session, status):
    if session.market_cycle is not None:
        return False
    limits = Reserves.from_node(node, _fields(context, node))
    fields = _fields(context, limits.market + "Config")
    rules = rules_from_attach(fields, as_bool=as_bool)
    if not rules.has_paid_targets or as_bool(fields.get("preview_only")) or rules.market != limits.market:
        status.warn("选购名单为空、预览或配置不符，未使用刷新券")
        return False
    session.market_cycle = Cycle(limits)
    unit = "精华" if rules.essence_market else "虹石"
    status.note(f"连续刷取保留 {limits.tickets} 张券和 {limits.money:,} {unit}，不付费刷新")
    return True


def _review(context, node, cycle, status):
    image = next(fresh_frames(context), None)
    count = tickets(image, cycle.limits.kind) if image is not None else None
    cycle.check_tickets(count)
    target = "MarketRefreshCancel"
    if cycle.phase is Phase.SUBMIT:
        status.note(f"已核对 {count} 张券，本轮只用 1 张")
        target = "MarketRefreshCommit"
    elif cycle.phase is Phase.STOP:
        status.note(cycle.reason)
    else:
        status.note(f"已核对剩余 {count} 张券，取消查看并返回货架")
    return select_route(context, node, target)


class MarketRefreshAction(CustomAction):
    name = "Market.Refresh"

    def run(self, context, argv):
        node = argv.node_name
        session = session_of(argv.task_detail.task_id)
        status = Status(context, node)
        try:
            if node in ("DailyMarketRefresh", "EssenceMarketRefresh"):
                return _start(context, node, session, status)
            cycle = session.market_cycle
            if not cycle:
                return False
            if node == "MarketRefreshStopped":
                cycle.stop("刷新需要虹石，已取消")
                return True
            if node == "MarketRefreshReview":
                return _review(context, node, cycle, status)
            if node == "MarketRefreshAdvance" and cycle.phase is Phase.SUBMIT:
                cycle.returned()
                session.catalog = None
                session.pending_item = ""
                session.pending_slot = (0, 0)
                # 保留本次任务对“隐藏已售完商品”的还原责任。
                return True
        except (KeyError, TypeError, ValueError, RuntimeError) as exc:
            status.warn(f"市集刷新已停止，未再次提交。{exc}")
        return False

"""市集付费提交前的同帧复核。"""

from maa.custom_recognition import CustomRecognition

from market.actions import confirmed_payment
from market.wallet import tickets
from utils.session import session_of


class MarketPaymentGuard(CustomRecognition):
    name = "Market.PaymentGuard"

    def analyze(self, context, argv):
        result = confirmed_payment(context, argv)
        if result is None:
            return None
        box, order = result
        return CustomRecognition.AnalyzeResult(
            box=box, detail={"item": order.name, "currency": order.currency,
                             "quantity": order.quantity, "total": order.quantity * order.unit_price},
        )


class MarketTicketGuard(CustomRecognition):
    name = "Market.TicketGuard"

    def analyze(self, context, argv):
        cycle = session_of(argv.task_detail.task_id).market_cycle
        if argv.node_name != "MarketRefreshCommit" or not cycle:
            return None
        count = tickets(argv.image, cycle.limits.kind)
        if not cycle.can_submit(count):
            return None
        return CustomRecognition.AnalyzeResult(
            box=(403, 707, 112, 31), detail={"ticket": cycle.limits.kind, "count": count}
        )

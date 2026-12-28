"""市集付费提交前的同帧复核。"""

from maa.custom_recognition import CustomRecognition

from market.actions import confirmed_payment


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

"""每日市集选品的 Custom 识别（**薄壳**）。

真正的流程在 `market/daily.py`：这里只做两件事——把框架的 `AnalyzeArg` 递进去、把
`PickOutcome` 转成框架的 `AnalyzeResult`。这样「识别逻辑」不必认识 `CustomRecognition`，
可以直接用一张图 + 一份固件在测试里跑。

Pipeline 里的 `recognition: Custom` 用 `custom_recognition` 字段引用注册名 `DailyMarket.Pick`。
"""

from __future__ import annotations

from maa.context import Context
from maa.custom_recognition import CustomRecognition

from market.daily import analyze


class DailyMarketPick(CustomRecognition):
    name = "DailyMarket.Pick"

    """选一件该买的商品；没有可买的时候返回「收工」。"""

    def analyze(self, context: Context, argv: CustomRecognition.AnalyzeArg):
        outcome = analyze(context, argv, argv.node_name)
        if outcome is None:
            return None
        return CustomRecognition.AnalyzeResult(box=outcome.box, detail=outcome.detail())

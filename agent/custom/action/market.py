"""市集 Custom 动作的**注册薄壳**。

实现全在 `agent/market/actions.py`（用户 2026-09-20 定的分法：Python 放 `agent/market` 下，
`agent/custom` 只留注册用的壳）。这里只把类再导出一次，让 `custom.action` 的登记表有一处
集中的引用点。
"""

from __future__ import annotations

from market.refresh import MarketRefreshAction
from market.actions import (
    DailyMarketHideSoldFixMark,
    DailyMarketMarkFailed,
    DailyMarketMaxVerify,
    DailyMarketPanelGuard,
    DailyMarketPickAction,
    DailyMarketRewardClose,
)

__all__ = [
    "MarketRefreshAction",
    "DailyMarketHideSoldFixMark",
    "DailyMarketMarkFailed",
    "DailyMarketMaxVerify",
    "DailyMarketPanelGuard",
    "DailyMarketPickAction",
    "DailyMarketRewardClose",
]

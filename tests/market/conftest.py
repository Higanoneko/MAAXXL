"""只有使用模拟控制器的每日市集测试才替换会话和采样等待。"""

import pytest


@pytest.fixture
def daily_market_session(monkeypatch):
    from market.actions import DailyMarketMaxVerify
    from utils import session

    monkeypatch.setattr(session, "_SESSIONS", {})
    monkeypatch.setattr(DailyMarketMaxVerify, "STEP_WAIT", 0)

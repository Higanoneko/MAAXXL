"""不依赖私人截图的登录奖励契约。实际 OCR 和点击顺序另由本机回放验证。"""

import csv
import json
import re

import pytest

from tools.paths import ROOT

NODES = json.loads((ROOT / "assets/resource/base/pipeline/startup.json").read_text(encoding="utf-8"))


def matches(node, text):
    recognition = NODES[node]["recognition"]
    assert recognition["type"] == "OCR"
    return any(re.search(pattern, text) for pattern in recognition["param"]["expected"])


def test_only_two_text_anchors_authorize_event_login():
    page = NODES["EventLoginPage"]["recognition"]
    assert page["type"] == "And"
    assert page["param"]["all_of"] == ["EventLoginHeader", "EventLoginDays"]
    assert NODES["EventLoginReward"]["recognition"]["param"]["all_of"] == ["EventLoginPage"]
    assert NODES["EventLoginDays"]["recognition"] == {
        "type": "Or", "param": {"any_of": ["EventLoginDaysBase", "EventLoginDaysKorean"]},
    }
    assert matches("EventLoginHeader", "EVENT")
    assert matches("EventLoginHeader", "Event")
    for text in ("", "EVENTS", "EVENT SHOP", "PRE-EVENT", "REVENT"):
        assert not matches("EventLoginHeader", text)


@pytest.mark.parametrize("count", [1, 9, 12, 103])
def test_days_use_the_game_localizations_including_ocr_without_spaces(count):
    with (ROOT / "tests/fixtures/i18n/event-login.csv").open(encoding="utf-8", newline="") as source:
        row, = csv.DictReader(source)
    assert row["section"] == "common" and row["id"] == "300"
    for lang in ("zh_CN", "zh_TW", "en_US", "ja_JP", "ko_KR"):
        key = "EventLoginDaysKorean" if lang == "ko_KR" else "EventLoginDaysBase"
        label = row[lang].format(count)
        assert matches(key, label)
        assert matches(key, label.replace(" ", ""))


@pytest.mark.parametrize("line", [
    "", "剩余 天", "第12天", "剩余 2 小时", "活动挑战剩余 3 天", "兑换期限剩余 3 天",
    "12 days ago", "EVENT", "이벤트 3일 남음", "残り3日間",
])
def test_days_reject_lookalikes(line):
    assert not any(matches(node, line) for node in ("EventLoginDaysBase", "EventLoginDaysKorean"))


def test_event_pages_and_receipts_can_alternate_without_relaxing_daily_sign_in():
    for origin in ("Startup", "TapToStart", "StartupSslRetry", "ProxyConfirm", "DailyLoginReward",
                   "DailyLoginRewardClose", "RewardPopupClose_Daily", "RewardPopupClose_Event",
                   "EventLoginReward", "RecommendationBack", "RecommendationCheckbox"):
        assert NODES[origin]["next"].count("EventLoginReward") == 1
    assert NODES["EventLoginReward"]["next"][0] == "RewardPopupClose_Event"
    assert NODES["RewardPopupClose_Event"]["recognition"]["param"]["all_of"] == ["RewardPopupVisible_Template"]
    for name in ("EventLoginReward", "RewardPopupClose_Event"):
        node = NODES[name]
        assert node["max_hit"] > 1 and node.get("repeat", 1) == 1
        assert node["action"] == {"type": "Click", "param": {"target": [360, 1200]}}
        assert "Main" in node["next"]
    for name in ("DailyLoginReward", "DailyLoginRewardClose", "RewardPopupClose_Daily"):
        assert NODES[name]["max_hit"] == 1

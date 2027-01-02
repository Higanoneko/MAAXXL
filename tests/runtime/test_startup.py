"""启动分支在真实 MaaFramework 中跑，输入只切换已存截图。"""

import json
import subprocess
import sys

import pytest
from tests import ROOT

pytestmark = pytest.mark.evidence


@pytest.fixture(scope="module")
def report():
    result = subprocess.run(
        [sys.executable, "-m", "tools.measure.startup"],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=175,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_timeout_requires_new_title_even_when_old_home_flashes(report):
    traces = report["timeout_recovery"]
    assert traces["matches"] == {"live": True, "message_hidden": False, "button_hidden": False,
                                  "old_home": False, "title": False}
    for key in ("startup", "navigation"):
        trace = traces[key]
        assert trace["succeeded"] and trace["flashes"] == 2
        assert trace["nodes"][1:4] == ["StartupTimedOut", "TapToStart", "Main"]
        assert sum(i[0] == "click" for i in trace["inputs"]) == 2
    assert traces["navigation"]["nodes"][-1] == "AtHomepage_Template"
    assert traces["team_back"]["succeeded"] and traces["team_back"]["nodes"].count("NavReturn") == 2
    assert [e[0] for e in traces["team_back"]["inputs"]] == ["start", "click", "click"]
    assert all(e[1] < 85 and e[2] > 1170 for e in traces["team_back"]["inputs"][1:])


def test_ssl_overlay_never_reuses_title_click(report):
    rows, cases = report["measurements"], report["paths"]
    assert rows["title"]["TapToStart"]["hit"]
    assert not rows["early"]["TapToStart"]["hit"]
    assert all(rows["ssl"][node]["hit"] for node in ("StartupTapText", "StartupResourceVersion"))
    assert not rows["ssl"]["TapToStart"]["hit"]
    assert rows["ssl"]["StartupSslRetry"]["hit"]
    assert not any(cases["unknown_checks"].values())
    for frame in ("title", "early", "blocked", "proxy"):
        assert not rows[frame]["StartupSslRetry"]["hit"]
    recovered = cases["ssl_recover"]
    assert recovered["succeeded"] and recovered["nodes"] == [
        "Startup", "TapToStart", "StartupSslRetry", "TapToStart", "Main",
    ]
    exhausted = cases["ssl_stuck"]
    assert exhausted["failed"] and exhausted["nodes"] == [
        "Startup", "StartupSslRetry", "StartupSslRetry", "StartupSslVisible", "StartupFailed",
    ]
    assert len(exhausted["inputs"]) == 3
    for command, x, y in exhausted["inputs"][1:]:
        assert command == "click" and 345 <= x <= 375 and 751 <= y <= 771


def test_cold_start_replays_the_real_day_eight_sequence(report):
    case = report["paths"]["cold_day8"]
    record = ROOT / "DevDocs/evidence/refresh-20261227/01-cold-start.json"
    assert case["nodes"] == json.loads(record.read_text(encoding="utf-8-sig"))["nodes"]
    assert case["succeeded"] and case["nodes"][-1] == "Main"
    assert [op[0] for op in case["inputs"]] == ["start", "click", "click", "click", "click", "click", "key"]
    assert case["inputs"][-1] == ["key", 4]


def test_warm_start_recovers_daily_pages_and_rechecks_the_home(report):
    case = report["paths"]["warm_quests"]
    assert case["succeeded"] and case["nodes"] == [
        "Startup", "StartupResumeDaily", "CheckHomepage_Template", "NavReturn", "AtHomepage_Template", "Main",
    ]
    assert [i[0] for i in case["inputs"]] == ["start", "click"]
    popup = report["paths"]["interrupted_popup"]
    assert popup["succeeded"] and popup["nodes"] == [
        "Startup", "RewardPopupClose_Template", "DailyLoginRewardClose", "Main",
    ]


def test_proxy_button_requires_matching_message(report):
    rows = report["measurements"]
    for name in ("blocked", "proxy"):
        assert rows[name]["StartupProxyButton"]["hit"]
    assert rows["proxy"]["ProxyConfirm"]["box"] == rows["proxy"]["StartupProxyButton"]["box"]
    assert not rows["blocked"]["ProxyConfirm"]["hit"]
    assert not rows["connecting"]["ProxyConfirm"]["hit"]
    assert rows["blocked"]["RegionLoginUnavailable"]["hit"]
    assert not rows["proxy"]["RegionLoginUnavailable"]["hit"]
    assert rows["proxy"]["StartupProxyButton"]["box"] == [383, 700, 153, 46]
    assert not rows["connecting"]["StartupProxyButton"]["hit"]
    masked = report["paths"]["masked_button"]
    assert masked["nodes"] == ["Startup", "ProxyConfirm", "Main"]
    assert masked["inputs"][-1] == ["click", 459, 723]


def test_retry_can_recover_or_stop_on_a_different_error(report):
    retry, blocked = (report["paths"][key] for key in ("retry", "blocked"))
    assert retry["nodes"] == ["Startup", "ProxyConfirm", "Main"]
    assert retry["succeeded"]
    assert blocked["nodes"] == [
        "Startup", "ProxyConfirm", "RegionLoginUnavailable", "StartupRegionBlocked", "StartupFailed",
    ]
    assert [op[0] for op in blocked["inputs"]] == ["start", "click"]
    assert blocked["failed"] and not blocked["succeeded"]


def test_region_limit_is_an_actual_failure_without_confirmation(report):
    case = report["paths"]["direct_block"]
    assert case["nodes"] == ["Startup", "RegionLoginUnavailable", "StartupRegionBlocked", "StartupFailed"]
    assert case["inputs"] == [["start", "com.nightfun.xxlwoofia"]]
    assert case["failed"] and not case["succeeded"]


def test_retry_limit_handles_the_fourth_popup_without_clicking(report):
    case = report["paths"]["exhausted"]
    assert case["nodes"] == [
        "Startup", "ProxyConfirm", "ProxyConfirm", "ProxyConfirm",
        "ProxyFailure", "StartupProxyFailed", "StartupFailed",
    ]
    assert case["inputs"][0] == ["start", "com.nightfun.xxlwoofia"]
    assert case["failed"] and not case["succeeded"]
    assert len(case["inputs"]) == 4
    x, y, w, h = report["measurements"]["proxy"]["StartupProxyButton"]["box"]
    for op, px, py in case["inputs"][1:]:
        assert op == "click" and x <= px <= x + w and y <= py <= y + h


def test_recommendation_distinguishes_both_states_and_rejects_distractors(report):
    rows = report["measurements"]
    for name, row in rows.items():
        assert row["StartupRecommendationVisible"]["hit"] == (name in {"empty", "checked"})
        assert row["RecommendationCheckbox"]["hit"] == (name == "empty")
        assert row["RecommendationBack"]["hit"] == (name == "checked")
    assert rows["mall"]["StartupRecommendationTick"]["hit"]  # 绿底也会满足单独颜色判据


def test_recommendation_rechecks_state_before_back(report):
    cases = report["paths"]
    assert cases["unchecked"]["nodes"] == [
        "Startup", "RecommendationCheckbox", "RecommendationBack", "Main",
    ]
    assert cases["checked"]["nodes"] == ["Startup", "RecommendationBack", "Main"]
    assert cases["dismissed"]["nodes"] == ["Startup", "RecommendationCheckbox", "Main"]
    assert cases["checked"]["inputs"][1:] == [["key", 4]]
    assert [op[0] for op in cases["dismissed"]["inputs"]] == ["start", "click"]
    assert cases["unchecked"]["inputs"][2:] == [["key", 4]]
    x, y, w, h = report["measurements"]["empty"]["RecommendationCheckbox"]["box"]
    assert cases["unchecked"]["inputs"][1] == ["click", x + w // 2, y + h // 2]
    assert all(cases[name]["succeeded"] for name in ("unchecked", "checked", "dismissed"))


def test_login_reuses_public_recognition_with_local_continuations(report):
    pipeline = ROOT / "assets/resource/base/pipeline/startup.json"
    nodes = json.loads(pipeline.read_text(encoding="utf-8"))
    assert nodes["Main"]["recognition"]["param"]["all_of"] == ["AtHomepage_Template"]
    for name in ("Daily", "Event"):
        node = nodes[f"RewardPopupClose_{name}"]
        assert node["recognition"]["param"]["all_of"] == ["RewardPopupVisible_Template"]
        assert "EventLoginReward" in node["next"]
        if name == "Daily":
            assert node["next"][0] == "DailyLoginRewardClose"
        for sample, row in report["measurements"].items():
            assert row[f"RewardPopupClose_{name}"]["hit"] == (sample == "reward")


def test_signin_needs_the_active_tile_and_already_signed_only_dismisses(report):
    rows = report["measurements"]
    assert rows["signin"]["SignInChecked"]["hit"] and rows["signed"]["SignInChecked"]["hit"]
    for name, row in rows.items():
        assert row["DailyLoginReward"]["hit"] == (name == "signin"), name
        assert row["DailyLoginRewardClose"]["hit"] == (name == "signed"), name
    cases = report["paths"]
    assert cases["signin"]["nodes"] == [
        "Startup", "DailyLoginReward", "RewardPopupClose_Daily", "DailyLoginRewardClose", "Main",
    ]
    assert cases["already_signed"]["nodes"] == ["Startup", "DailyLoginRewardClose", "Main"]
    assert cases["signin"]["succeeded"] and cases["already_signed"]["succeeded"]
    _, x, y = cases["signin"]["inputs"][1]
    assert 290 <= x <= 430 and 655 <= y <= 805
    assert cases["already_signed"]["inputs"][1:] == [["click", 360, 1134]]
    assert cases["stale_signin"]["failed"] and len(cases["stale_signin"]["inputs"]) == 2


def test_overlapping_cycle_text_never_consumes_the_one_signin_click(report):
    rows, case = report["cycle"]["measurements"], report["cycle"]["replay"]
    assert rows["transition"]["old"]["hit"] and not rows["transition"]["new"]["hit"]
    for key, sample in rows.items():
        assert sample["SignInPage"]
        if key == "transition" or key.startswith("claimed"):
            assert not sample["DailyLoginReward"]
        else:
            x, y, w, h = sample["DailyLoginReward"]
            if key.startswith("pulse") or key in ("day1", "claim1"):
                assert 140 <= x + w // 2 <= 269 and 493 <= y + h // 2 <= 634
                assert not sample["DailyLoginRewardClose"]
    assert case["succeeded"] and case["animated"] == 2
    assert case["nodes"] == ["Startup", "TapToStart", "DailyLoginReward", "RewardPopupClose_Daily",
                             "DailyLoginRewardClose", "Main"]
    assert len(case["inputs"]) == 5
    op, x, y = case["inputs"][2]
    assert op == "click" and 140 <= x <= 269 and 493 <= y <= 634


def test_only_lit_first_day_can_trigger_a_retry_after_rollover(report):
    rows = report["cycle"]["measurements"]
    assert {"timeout", "retry1", "retry2"} <= rows.keys()
    for key, row in rows.items():
        assert row["last_tile"]["hit"] == (key not in {"transition", "claimed8"}), key
        first = key.startswith("pulse") or key in {"day1", "claim1", "timeout", "retry1", "retry2"}
        assert row["first_day"]["hit"] == first, key
        assert bool(row["DailyLoginRewardRetry"]) == first, key
        if first:
            x, y, w, h = row["DailyLoginRewardRetry"]
            assert 140 <= x + w // 2 <= 269 and 493 <= y + h // 2 <= 634


def test_first_home_frame_after_login_is_not_enough_to_skip_the_offer(report):
    case = report["cycle"]["delayed"]
    assert case["succeeded"] and case["interim"] == 1 and case["sliding"] == 2
    assert not any(case["arrows"]["moving"].values())
    assert all(case["arrows"]["settled"].values())
    assert case["nodes"] == ["Startup", "TapToStart", "DailyLoginReward", "RewardPopupClose_Daily",
                             "DailyLoginRewardClose", "RecommendationCheckbox", "RecommendationBack", "Main"]
    assert len(case["inputs"]) == 7 and case["inputs"][-1] == ["key", 4]
    _, x, y = case["inputs"][-2]
    assert 280 <= x <= 327 and 1190 <= y <= 1235


def test_event_login_requires_both_text_anchors_on_all_historical_skins(report):
    positive = {"event", "event_after", "event_winter", "event_timeout", "event_retry"}
    for name, row in report["measurements"].items():
        assert row["EventLoginPage"]["hit"] == row["EventLoginReward"]["hit"] == (name in positive), name
        if name in positive:
            assert row["EventLoginHeader"]["hit"] and row["EventLoginDays"]["hit"]


def test_event_login_handles_the_reported_timeout_and_consecutive_events(report):
    cases = report["paths"]
    assert cases["event_timeout"]["nodes"] == ["Startup", "TapToStart", "EventLoginReward", "Main"]
    assert cases["event_popup"]["nodes"] == [
        "Startup", "EventLoginReward", "RewardPopupClose_Event", "EventLoginReward", "Main",
    ]
    chain = cases["event_chain"]
    assert chain["nodes"] == [
        "Startup", "EventLoginReward", "EventLoginReward", "RewardPopupClose_Event",
        "EventLoginReward", "RewardPopupClose_Event", "Main",
    ]
    assert chain["inputs"][1:] == [["click", 360, 1200]] * 5
    assert cases["event_daily"]["nodes"] == [
        "Startup", "EventLoginReward", "DailyLoginReward", "RewardPopupClose_Daily",
        "DailyLoginRewardClose", "EventLoginReward", "RecommendationCheckbox", "RecommendationBack", "Main",
    ]
    assert cases["daily_event"]["nodes"] == [
        "Startup", "DailyLoginReward", "RewardPopupClose_Daily", "EventLoginReward", "Main",
    ]
    for key in ("event_timeout", "event_popup", "event_chain", "event_daily", "daily_event"):
        assert cases[key]["succeeded"], key


def test_event_overlay_has_a_finite_exit_if_the_screen_never_leaves(report):
    case = report["paths"]["event_stalled"]
    assert case["failed"] and "Main" not in case["nodes"]
    assert case["inputs"][1:] == [["click", 360, 1200]] * 8

"""确认页面稳态覆盖与失败策略。原生变帧回放需要本机忽略的实拍。"""

import json
import subprocess
import sys

import pytest

from tools.measure.stable_regions import contrasts, home, pages, strict_waits, unchanged_controls
from tools.paths import ROOT
from tools.pipeline_nodes import load_pipeline


PIPELINE = ROOT / "assets/resource/base/pipeline"
NODES = load_pipeline(PIPELINE)


def test_only_wait_on_identified_pages_with_fresh_successors():
    waits = strict_waits()
    assert waits.keys() == pages().keys()
    for name, params in waits.items():
        node = NODES[name]
        assert node["recognition"]["type"] == "And" and not node.get("inverse"), name
        assert node["next"] and not any(node.get(field) for field in (
            "pre_wait_freezes", "post_wait_freezes", "pre_delay", "post_delay")), name
        assert 1500 <= params["time"] <= 3000 and params["time"] < params["timeout"] <= 6500
        assert 0 < params["rate_limit"] <= 200 and params["method"] == 5 and params["threshold"] == 0.95
        x, y, w, h = params["target"]
        assert 0 <= x < x+w <= 720 and 0 <= y < y+h <= 1280 and w*h < 720*1280/3
    for name in ("DailyLoginReward", "EventLoginReward", "BattleThreeStars",
                 "GachaReveal", "SessionRound1", "SessionRound2", "SessionRound3",
                 "GuildPoolAdd", "GuildEscapeAdd", "DispatchPickMember", "DispatchSubmit"):
        node = NODES[name]
        assert name not in waits and not node.get("pre_wait_freezes"), name
    assert NODES["Main"]["post_wait_freezes"] == NODES["AtHomepage_Template"]["post_wait_freezes"]
    assert NODES["NavSslRetry"]["max_hit"] == 2
    assert NODES["PassUpperClaim"]["next"] == NODES["PassLowerClaim"]["next"] == ["PassReceipt"]


def test_no_second_long_wait_after_each_increment_or_new_member():
    for prefix in ("GuildPool", "GuildEscape"):
        assert NODES[prefix + "Loaded"]["next"] == [prefix + "Review"]
        assert NODES[prefix + "Add"]["next"] == [prefix + "Review"]
        assert NODES[prefix + "Loaded"]["on_error"] == [prefix + "Cancel"]
    assert NODES["MarketPanelReady"]["next"] == ["[Anchor]MarketReview", "[Anchor]EventMarketDirectPay"]
    for name in ("MarketPanelReady", "MarketPanelVerify", "MarketMaxClick"):
        assert NODES[name]["on_error"] == ["MarketPanelCancel", "[Anchor]MarketFailure"]
    assert not strict_waits().keys() & {"DispatchScan", "DispatchPickRead", "BatchAdjust"}


@pytest.mark.evidence
def test_regions_distinguish_transition_before_reading_business_controls():
    scores = home()
    assert scores["MainPage_Template"]["detail"] < 0.95 < scores["NavDrink"]["detail"]
    assert all(row["resets"] for row in contrasts())
    assert all(row["stable"] for row in unchanged_controls())


@pytest.mark.evidence
@pytest.mark.parametrize("server", [False, True])
def test_changed_price_wrong_title_and_timeout_never_reuse_earlier_click(tmp_path, server):
    out = tmp_path / "replay.json"
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "tools.measure.stable_decisions", "--out", str(out),
         *(["--server"] if server else [])],
        cwd=ROOT, encoding="utf8", capture_output=True, timeout=180, errors="replace",
    )
    assert result.returncode == 0, result.stdout[-1600:] + result.stderr[-1500:]
    report = json.loads(out.read_text(encoding="utf8"))
    assert report["server"] is server and len(report["cases"]) == 21
    assert {row["entry"] for row in report["cases"] if row["repeat"]} == {
        "GachaInspect", "DailyMarketPick", "SessionXPGotOne"
    }
    for mode in ("Daily", "XP"):
        settled = [row for row in report["cases"] if row["entry"] == f"Session{mode}GotOne"]
        assert all(row["names"].count("SessionAfterVoucher") == 1 for row in settled)
        assert {row["names"][-1] for row in settled if row["succeeded"]} == {
            f"Session{mode}Gem", f"Session{mode}Play"
        }

"""用真实 MaaFramework 对市集入口、复选框和弹窗做离线识别，不执行点击。"""

import pytest
import json
import subprocess
import sys
from pathlib import Path
from tests import ROOT

pytestmark = pytest.mark.evidence


EVIDENCE = ROOT / "DevDocs/evidence/navigation-20261226"


def test_market_navigation_rechecks_page_before_touching_checkbox():
    home = {"DailyMarketOpenMarket"}
    checked = {"DailyMarketPageReady", "DailyMarketHideSoldFix", "DailyMarketRestoreConfirmed"}
    unchecked = {
        "DailyMarketPageReady", "DailyMarketUnchecked", "DailyMarketHideSoldRestore",
        "DailyMarketFailureCleanup",
    }
    expected = {
        "03-free-panel.png": {
            "DailyMarketFreePrice", "MarketPanelCancel", "MarketCancelUnconfirmed",
        },
        "27-event-result.png": set(),
        "28-market-preview.png": home,
        "29-free-purchase.png": home,
        "30-post-free.png": home,
        "31-free-sold.png": unchecked,
        "32-checked.png": checked,
        "33-restore.png": home,
        "34-home.png": home,
        "35-reopened.png": checked,
        "36-user-setting.png": unchecked,
        "37-standalone-home.png": home,
        "reward-market.png": {"MarketRewardClose"},
    }
    nodes = sorted(set.union(*expected.values()))
    # 独立进程隔离 MaaFW 全局日志设置。只读识别，不执行节点动作。
    process = subprocess.run(
        [sys.executable, "tools/probe_pipeline.py", *nodes, "--image",
         *(EVIDENCE / name for name in expected)],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=60,
    )
    assert process.returncode == 0, process.stderr
    results = [json.loads(line) for line in process.stdout.splitlines()]
    assert len(results) == len(nodes) * len(expected)
    hits = {name: set() for name in expected}
    for result in results:
        if result["hit"]:
            hits[Path(result["image"]).name].add(result["node"])
    # 两张弹窗底下仍看得见复选框，组合节点必须同时验证未遮挡的每日市集。
    assert hits == expected


def test_work_market_and_active_amount_controls_use_separate_anchors():
    work = EVIDENCE.parent / "work-market-20261226"
    frames = {
        work / "historical-work.png": {"WorkMarketPageReady"},
        work / "historical-work-1of5.png": {"MarketQuantityActive", "MarketPurchaseDialog"},
        work / "historical-work-5of5.png": {"MarketPurchaseDialog"},
        EVIDENCE / "02-market.png": {"DailyMarketPageReady", "WorkMarketSelectTab"},
        EVIDENCE / "03-free-panel.png": {"MarketPurchaseDialog"},
        EVIDENCE.parent / "essence-market-5col-a.png": set(),
        EVIDENCE / "31-free-sold.png": {"DailyMarketPageReady", "WorkMarketSelectTab"},
    }
    names = sorted(set.union(*frames.values()))
    result = subprocess.run(
        [sys.executable, "tools/probe_pipeline.py", *names, "--image", *frames],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=60,
    )
    assert result.returncode == 0, result.stderr
    records = [json.loads(line) for line in result.stdout.splitlines()]
    assert len(records) == len(frames) * len(names)
    hits = {path: set() for path in frames}
    for item in records:
        if item["hit"]:
            hits[Path(item["image"])].add(item["node"])
    assert hits == frames

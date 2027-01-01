"""私有实拍回放，测试进程不连接 ADB，缺本机证据时跳过。"""
import json
import subprocess
import sys

import pytest
from tests import ROOT

pytestmark = pytest.mark.evidence


E = ROOT / "DevDocs/evidence/market-20261230"


@pytest.mark.parametrize("case,count", [("first", 6), ("daily", 1), ("shard", 1), ("repeat", 1), ("safety", 6)])
def test_recorded_market_tasks(case, count, monkeypatch):
    monkeypatch.setenv("MAAXXL_LOG_LEVEL", "DEBUG")
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "tools.measure.market_replay", "--case", case],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=240 * count,
    )
    assert result.returncode == 0, (result.stdout + result.stderr)[-4500:]
    cases = [json.loads(line) for line in result.stdout.splitlines() if line.startswith('{"label":')]
    assert len(cases) == count and all(x["unused"] == 0 for x in cases)
    for row in cases:
        nodes = row["nodes"]
        assert nodes.count("MarketRefreshCommit") <= (2 if case == "repeat" else 1)
        if row["entry"] == "EssenceMarket":
            assert "MarketRefreshPrompt" not in nodes
        if row["label"].endswith("-late-conversion"):
            assert row["inputs"][2] == [360, 864]
            assert nodes.count("EssenceMarketPageReady") == 2
            assert "EssenceMarketBuyClick" not in nodes and "MarketRefreshCommit" not in nodes
        if row["label"] == "real-shuffle-orders":
            recorded = json.loads((E / "20-one-shuffle.json").read_text(encoding="utf-8-sig"))["nodes"]
            renamed = {"EssenceMarket" + stage: "Market" + stage
                       for stage in ("PanelReady", "PanelVerify", "MaxClick", "RewardClose")}
            assert nodes == [renamed.get(name, name) for name in recorded]
            assert "哈尼耶的碎片" in result.stdout and "代号XY的碎片" in result.stdout


def test_measured_fragment_and_wallet_frames():
    from tools.measure.market_cycles import build, verify_shards, verify_wallet
    build()
    data = verify_wallet()
    assert data["worst_error"] < 0.125 and data["min_margin"] > 0.05
    assert len(data["negatives"]) == 16
    assert sum(bool(x["id"]) for x in verify_shards()) == 63

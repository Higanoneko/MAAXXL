"""在独立进程验证离线 CLI，避免 MaaFW 全局日志选项影响其他测试。"""

import pytest
import json
import subprocess
import sys
from tests import ROOT


EVIDENCE = ROOT / "DevDocs/evidence/daily-market"


def run_probe(*args):
    return subprocess.run(
        [sys.executable, "tools/probe_pipeline.py", *args],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=60,
    )


@pytest.mark.evidence
def test_template_probe_keeps_both_hits_and_rejected_candidates():
    result = run_probe(
        "DailyMarketCheckedBox", "AtHomepage_Template", "--image",
        EVIDENCE / "checkbox-checked.png", EVIDENCE / "checkbox-unchecked.png",
    )
    assert result.returncode == 0, result.stderr
    checked, home1, unchecked, home2 = map(json.loads, result.stdout.splitlines())
    assert checked["hit"] and not unchecked["hit"]
    assert checked["detail"]["best"]["box"] == [38, 305, 36, 36]
    threshold = checked["recognition"]["param"]["threshold"][0]
    assert unchecked["detail"]["all"][0]["score"] < threshold
    assert not home1["hit"] and not home2["hit"]


def test_custom_recognition_is_refused_before_any_callback():
    result = run_probe("DailyMarketPick", "--image", EVIDENCE / "checkbox-checked.png")
    assert result.returncode == 2
    assert "DailyMarketPick" in result.stderr and "Custom" in result.stderr
    assert not result.stdout


@pytest.mark.evidence
def test_only_icons_beside_a_lock_match_including_the_last_lock_after_expansion():
    samples = EVIDENCE.parent / "routines-20261228"
    closed, expanded = samples / "48-gym-list.png", samples / "49-gym-expanded.png"
    result = run_probe("BattleGymFightLocked", "BattleGymYogaLocked", "--image", closed, expanded)
    assert result.returncode == 0, result.stderr
    rows = list(map(json.loads, result.stdout.splitlines()))
    assert [r["hit"] for r in rows] == [False, True, False, True]
    for row, top in zip((rows[1], rows[3]), (536, 696), strict=True):
        parts = {part["name"]: part for part in row["detail"]}
        assert parts["MaterialIcon"]["box"] == [99, top, 50, 51]
        locks = parts["BattleMaterialPadlock"]["detail"]["filtered"]
        assert len(locks) == 4
        assert [241, top + 6, 29, 35] in [item["box"] for item in locks]


def test_an_independent_roi_cannot_use_history_from_other_probes():
    result = run_probe("BattleGymYogaLocked", "ExpeditionSameStars", "--image", EVIDENCE / "checkbox-checked.png")
    assert result.returncode == 2 and "ExpeditionSameStars" in result.stderr
    assert not result.stdout

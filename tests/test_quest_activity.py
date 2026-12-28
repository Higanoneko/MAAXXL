"""判定达标看进度与末档。即使还有任务没完成，达标后也不要启动消耗流程。"""

import json
import subprocess
import sys
from pathlib import Path

import jsonc
import pytest

from quests.activity import MESSAGES, Activity, assess
from tools.device import activity_summary

ROOT = Path(__file__).resolve().parents[1]
STORY = ROOT / "DevDocs/evidence/story-daily-20261227"
PIPELINE = ROOT / "assets/resource/base/pipeline/rewards/audit.json"
LOCKED = dict(green=False, locked=True, checked=False, glowing=False)
CLAIMABLE = dict(green=True, locked=False, checked=False, glowing=True)
CLAIMED = dict(green=True, locked=False, checked=True, glowing=False)


@pytest.mark.parametrize("period,limit", [("Daily", 100), ("Weekly", 1000)])
def test_goal_is_independent_of_claim_status_and_unfinished_rows(period, limit):
    for value, status, flags in [(0, "locked", LOCKED), (limit - 5, "locked", LOCKED),
                                 (limit, "claimable", CLAIMABLE), (limit + 50, "claimed", CLAIMED)]:
        result = assess(period, str(value), str(limit), **flags)
        assert result == Activity(value, limit, status)
        assert result.completed is (value >= limit)
        for locale in MESSAGES:
            line = result.summary(period, locale.upper().replace("_", "-"))
            assert f"{value}/{limit}" in line and MESSAGES[locale][1][status] in line
    for wrong in ("", "0", "0001", "1/2", "10000", "-1", "1.0", "l00", "０"):
        assert assess(period, wrong, str(limit), **CLAIMED) is None
    assert not assess(period, str(limit), "10", **CLAIMED)
    assert not assess(period, str(limit-1), str(limit), **CLAIMABLE)
    for flags in (LOCKED, {**CLAIMABLE, "checked": True}, {**CLAIMED, "locked": True},
                  {**CLAIMED, "checked": False}, {**CLAIMED, "green": False}):
        assert not assess(period, str(limit), str(limit), **flags)


def test_quick_check_is_the_default_and_reaches_no_mission_scans():
    pi = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
    assert all(task["entry"] != "QuestAudit" for task in pi["task"])
    assert "进度检查范围" not in pi["option"]
    nodes = json.loads(PIPELINE.read_text(encoding="utf-8"))
    for period, target in (("Daily", "QuestAuditWeeklySwitch"), ("Weekly", "CheckHomepage_Template")):
        key = f"QuestAudit{period}"
        assert nodes[key + "Switch"]["next"] == [key + "Activity"]
        assert nodes[key + "Summary"]["next"] == [target]
        assert key+"Scan" in nodes


def test_live_quick_check_returns_home_without_scanning():
    report = json.loads((STORY / "52-activity.json").read_text(encoding="utf-8-sig"))
    assert report["status"] == "succeeded" and report["nodes"][-1] == "AtHomepage_Template"
    assert not any(action.endswith(("Scan", "Down", "Up")) for action in report["nodes"])
    assert report["activity"] == {
        "Daily": Activity(150, 100, "claimed").report(),
        "Weekly": Activity(1150, 1000, "claimed").report(),
    }


def test_final_chest_in_the_reward_flow_does_not_invent_a_numeric_value():
    from types import SimpleNamespace

    def node(name):
        result = SimpleNamespace(hit=True, algorithm="And")
        return SimpleNamespace(name=name, completed=True, recognition=result)

    assert not activity_summary([node("QuestDailyDone"), node("QuestActivityUnverified")])
    assert activity_summary([node("QuestDailyFinalClaimed"), node("QuestWeeklyFinalLocked")]) == {
        "Daily": {"completed": True, "chest": "claimed", "goal": 100},
        "Weekly": {"completed": False, "chest": "locked", "goal": 1000},
    }


def test_activity_on_live_screens_with_five_languages(tmp_path):
    out = tmp_path / "measurement.jsonl"
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", "tools.measure.quest_audit",
                             "--activity", "--jsonl", str(out)], cwd=ROOT, timeout=140,
                            capture_output=True, encoding="utf-8", errors="replace")
    assert result.returncode == 0, result.stderr[-1000:]
    samples = [json.loads(line)["activity"] for line in out.read_text(encoding="utf-8").splitlines()]
    expected = [(0, "locked"), (75, "locked"), (75, "locked"), (75, "locked"),
                (105, "claimable"), (105, "claimed"), (950, "locked"), (1000, "claimable"), (1000, "claimed")]
    expected += [(120, "claimed"), (1150, "claimed")] * 5 + [(150, "claimed")]
    assert [(r["current"], r["chest"]) for r in samples] == expected

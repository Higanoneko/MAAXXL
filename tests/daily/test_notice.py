"""主页通知只提供识别结果，不触发领取。"""

import json
import subprocess
import sys

import pytest
from tests import ROOT


ENTRIES = {"Market", "Energy", "Mail", "Quest"}


@pytest.fixture(scope="module")
def report():
    result = subprocess.run(
        [sys.executable, "-m", "tools.measure.notice"],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_notice_is_recognition_only():
    path = ROOT / "tools/measure/data/notice.json"
    nodes = json.loads(path.read_text(encoding="utf-8"))
    for node in nodes.values():
        assert not {"action", "next", "on_error"} & node.keys()
    for entry in ENTRIES:
        icon = f"{entry}NoticeIcon_Template"
        match = nodes[icon]["recognition"]["param"]
        assert match["template"] == ["have_notice.png"] and match["green_mask"]
        guard = nodes[f"Home{entry}Notice_Template"]["recognition"]
        assert guard["type"] == "And"
        assert guard["param"] == {"all_of": ["AtHomepage_Template", icon], "box_index": 1}


@pytest.mark.evidence
def test_home_notice_is_local_to_each_entry(report):
    for name in (
        "01-start", "05-back-home", "15-post-battle-home",
        "18-quest-back", "19-collapsed", "20-expanded", "startup-after-normal-replay",
    ):
        frame = report[name]
        assert frame["home"], name
        expected = {"Energy", "Quest"} if name == "startup-after-normal-replay" else {"Energy", "Market"}
        assert {entry for entry in ENTRIES if frame[entry]["hit"]} == expected, name
    # 展开时好友有红标，邮件无。收起后不能把侧栏下的背景当成信箱通知。
    assert report["01-start"]["friend_reference"] > 0.8
    assert not report["01-start"]["Mail"]["local"]
    assert not report["19-collapsed"]["Mail"]["local"]
    # 同一账户实购后，只有市集红标消失。
    for name in ("29-free-purchase", "30-post-free", "33-restore"):
        assert report[name]["home"]
        assert not report[name]["Market"]["hit"]
        assert report[name]["Energy"]["hit"]


@pytest.mark.evidence
def test_energy_and_weekly_notice_disappear_after_claim(report):
    assert report["02-now"]["Energy"]["hit"]
    for name in ("09-energy-home", "53-energy", "65-energy-recheck"):
        assert report[name]["home"] and not report[name]["Energy"]["hit"]
    assert report["76-trial-20"]["Quest"]["hit"]
    assert not report["79-weekly-active"]["home"]
    assert report["84-weekly-back"]["home"] and not report["84-weekly-back"]["Quest"]["hit"]


@pytest.mark.evidence
def test_non_home_frames_suppress_matching_local_icons(report):
    assert report["16-tasks"]["Energy"]["local"]
    assert report["11-prepare"]["Market"]["local"]
    for name in ("16-tasks", "11-prepare", "02-market", "17-tasks-ready", "reward-signin"):
        assert not report[name]["home"]
    for name, frame in report.items():
        if not frame["home"]:
            assert not any(frame[entry]["hit"] for entry in ENTRIES), name

"""免费项目只看本次游戏画面。这些约束可在没有私人截图的 CI 检查。"""

import json

import jsonc
import pytest

from tests import ROOT
from tools.replay.guards import reviewed_waits


ASSETS = ROOT / "assets"
PIPELINE = ASSETS / "resource/base/pipeline"
PI = jsonc.loads((ASSETS / "interface.json").read_text(encoding="utf8"))
TASKS = {task["entry"]: task for task in PI["task"]}
NODES = {
    name: node
    for filename in ("energy_sausage", "free_gacha")
    for name, node in json.loads((PIPELINE / f"rewards/{filename}.json").read_text(encoding="utf8")).items()
    if not name.startswith("$")
}


def test_free_tasks_only_offer_the_energy_method():
    assert not TASKS["CheckHomepage_Gacha"].get("option")
    assert TASKS["CheckHomepage_Energy"]["option"] == ["体力领取方式"]
    assert "重新检查已记录项目" not in PI["option"]
    for preset in PI["preset"]:
        for step in preset["task"]:
            if step["name"] == "每日免费单抽":
                assert not step.get("option")
            if step["name"] == "领取体力":
                assert step.get("option", {}).get("体力领取方式", PI["option"]["体力领取方式"]["default_case"]) == "掷骰 20～180"
    methods = PI["option"]["体力领取方式"]
    assert methods["default_case"] == "掷骰 20～180"
    assert {case["name"] for case in methods["cases"]} == {"掷骰 20～180", "固定 50"}
    for case in methods["cases"]:
        dice = case["name"] == "掷骰 20～180"
        assert case["pipeline_override"] == {
            "RollSausageEnergy": {"enabled": dice},
            "ClickGetEnergy": {"enabled": not dice},
        }


@pytest.mark.parametrize("entry", ["CheckHomepage_Energy", "CheckHomepage_Gacha"])
def test_entry_has_no_clock_profile_or_receipt_store(entry):
    assert NODES[entry]["next"][0] == "[JumpBack]TaskStartHome"
    pending, visited = [entry], set()
    while pending:
        name = pending.pop()
        if name in visited:
            continue
        visited.add(name)
        assert not name.startswith(("DailyOnce", "Once", "SausageBonus"))
        node = NODES[name]
        if name in ("SausageInspect", "GachaInspect"):
            assert node["action"] == reviewed_waits()[name]
        else:
            assert node.get("action", {}).get("type") in (None, "Click")
        assert node.get("recognition", {}).get("type") != "Custom"
        for target in node.get("next", []):
            if target not in ("[JumpBack]TaskStartHome", "[JumpBack]BackToHomepage_Template",
                              "CheckHomepage_Template", "AtHomepage_Template"):
                pending.append(target)
    assert ("ClickFreeGacha" in visited) == entry.endswith("_Gacha")
    assert ("RollSausageEnergy" in visited) == entry.endswith("_Energy")


@pytest.mark.parametrize("button", ["RollSausageEnergy", "ClickGetEnergy"])
def test_energy_claim_requires_a_new_receipt_before_each_loop(button):
    assert NODES[button]["next"] == ["SausageRewardClose", "SausageResultReturn", "SausageClosed"]
    assert "max_hit" not in NODES[button] and "on_error" not in NODES[button]
    assert NODES["SausageResultReturn"]["next"] == ["SausageClosed", "SausageInspect"]
    assert NODES["SausageClosed"]["next"] == ["CheckHomepage_Template"]
    assert NODES["SausageInspect"]["next"] == ["SausageClosed", "ClickGetEnergy", "RollSausageEnergy"]
    receipt = NODES["SausageRewardClose"]
    common = json.loads((PIPELINE / "infra/rewardpopup.json").read_text(encoding="utf8"))["RewardPopupClose_Template"]
    for field in ("recognition", "action", "post_wait_freezes"):
        assert receipt[field] == common[field]
    assert receipt["next"] == ["SausageResultReturn", "SausageClosed", "SausageInspect"]


def test_paid_state_only_reports_skip_before_draw():
    assert NODES["GachaInspect"]["next"] == ["GachaTicketOnly", "ClickFreeGacha"]
    ticket = NODES["GachaTicketOnly"]
    assert ticket["recognition"]["param"]["all_of"] == ["GachaRegularSingle", "GachaTicketPrice"]
    notice = ticket["focus"]["Node.Action.Starting"]
    words = json.loads((ASSETS / "i18n/zh_cn.json").read_text(encoding="utf8"))
    assert "今日已抽取" in words[notice["content"].removeprefix("$")]
    assert set(notice["display"]) == {"log", "toast"}
    confirmed = NODES["GachaDrawConfirmed"]
    assert "focus" not in confirmed
    assert confirmed["recognition"]["param"]["all_of"] == ["GachaTicketOnly"]
    assert NODES["CloseGachaResult"]["next"] == ["GachaDrawConfirmed"]
    assert confirmed["next"] == ticket["next"] == ["CheckHomepage_Template"]
    assert NODES["ClickFreeGacha"]["max_hit"] == 1

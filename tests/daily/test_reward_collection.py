"""合并领奖和早领任务体力。原生回放与不依赖私有截图的规则检查分开。"""

from copy import deepcopy
import subprocess
import sys

import pytest

from tests import ROOT
from tools.pipeline_nodes import load_pipeline, read_json
from tools.replay.guards import check_actions
from tools.replay.policy import BLOCKED_NODES
from tools.replay.reports import reward_summary
from tools.reward_review import PHASES, review_claims

PI = read_json(ROOT / "assets/interface.json")
NODES = load_pipeline(ROOT / "assets/resource/base/pipeline")


def test_public_tasks_and_routines():
    review_claims(PI)
    entries = {t["entry"]: t for t in PI["task"]}
    assert set(PHASES).isdisjoint(entries)
    for entry in ("QuestDailyEnergy", "QuestRewards"):
        assert entries[entry]["group"] == ["quests"] and not entries[entry]["default_check"]
        check_actions(NODES, [entry])
    for plan in PI["preset"]:
        rewards = [t["name"] for t in plan["task"] if t["name"] in ("领取每日任务体力", "领取奖励")]
        if plan["name"] in ("日常", "日常Lite"):
            assert rewards == ["领取每日任务体力", "领取奖励"]
            assert [t["name"] for t in plan["task"][-2:]] == ["领取奖励", "关闭游戏"]
        else:
            assert not rewards
    for file in PI["languages"].values():
        labels = read_json(ROOT / "assets" / file)
        assert "20" in labels["task.QuestDailyEnergy.description"]
        for name in ("QuestEnergyAlready", "QuestEnergyReceived", "QuestEnergyBelow"):
            assert labels["focus." + name]
        assert not any("task." + name + ".label" in labels for name in PHASES)


def test_regular_rewards_skip_all_early_energy_branches_without_unbound_anchors():
    regular = NODES["QuestRegularRewards"]["anchor"]
    early = NODES["QuestDailyEnergy"]["anchor"]
    for reader in ("QuestDailyInspect", "QuestDailyDone", "QuestDailyChest20Confirmed"):
        key = NODES[reader]["next"][0].removeprefix("[Anchor]")
        assert early[key].startswith("QuestEnergy")
        assert NODES[regular[key]]["enabled"] is False


@pytest.mark.parametrize("node,key,change", [
    ("QuestRewards", "next", ["[JumpBack]TaskStartHome", "QuestDaily"]),
    ("QuestRegularRewards", "anchor", {"QuestStayOnTabs": "QuestEvent"}),
    ("QuestRegularRewards", "anchor", {"QuestStayOnTabs": "QuestTabComplete"}),
    ("QuestSkipEnergy", "enabled", True),
    ("QuestWeekly", "max_hit", 2),
    ("QuestEnergyInspect", "next", ["QuestDailyChest100"]),
    ("QuestEnergyBelow", "recognition", {"type": "DirectHit"}),
    ("QuestEnergyAlready", "recognition", {"type": "DirectHit"}),
    ("QuestDailyChest20Confirmed", "next", ["QuestDailyDone"]),
    ("QuestDailyChest20Reward", "next", ["QuestEnergyReceived"]),
    ("QuestDailyEnergy", "anchor", {"QuestCheckFirst": "WorkAuto"}),
    ("QuestTabComplete", "next", ["QuestOpenRegular"]),
    ("QuestMilestonesClaim", "max_hit", 2),
    ("QuestCloseReward", "max_hit", 4),
    ("QuestEventDone", "next", ["CheckHomepage_Template"]),
    ("QuestEventSecondClaim", "anchor", {"QuestAfterClaim": "QuestEventDone"}),
    ("QuestEventSecondSwitch", "next", ["QuestEventSecondClaim"]),
    ("QuestDailyDone", "next", ["[Anchor]PassReturn"]),
    ("QuestEventCard", "recognition", {"type": "DirectHit"}),
    ("MonthPass", "max_hit", 2),
    ("PassUpperActive", "recognition", {}),
    ("PassLowerGold", "recognition", {}),
    ("PassUpperLabelBase", "recognition", {}),
    ("PassLowerLabelKorean", "recognition", {}),
    ("PassUpperAlert", "recognition", {}),
    ("PassLowerAfter", "recognition", {}),
    ("PassUpperTick", "recognition", {}),
    ("PassLowerGray", "recognition", {}),
    ("PassUpperClaim", "anchor", {"PassReturn": "PassLowerAfter"}),
    ("PassLowerClaim", "next", ["PassPage"]),
    ("PassReceipt", "next", ["PassPage"]),
    ("PassNoAlerts", "inverse", False),
    ("PassExit", "next", ["PassReceipt"]),
])
def test_review_rejects_unsafe_paths(node, key, change):
    nodes = {**NODES, node: {**NODES[node], key: change}}
    with pytest.raises(ValueError):
        check_actions(nodes, ["QuestRewards"])


@pytest.mark.parametrize("name", PHASES)
def test_no_duplicate_entry(name):
    pi = deepcopy(PI)
    pi["task"].append({"entry": name})
    with pytest.raises(ValueError, match="不能公开"):
        review_claims(pi)


def test_receipts_belong_to_the_page_and_card_that_submitted():
    trace = ["QuestRewards", "QuestDaily", "QuestDailyClaim", "QuestDailyDone",
             "QuestWeekly", "QuestWeeklyClaim", "QuestCloseReward", "QuestWeeklyDone",
             "QuestMilestones", "QuestMilestonesDone", "MonthPass", "PassUpperClaim",
             "PassLowerClaim", "PassReceipt", "PassUpperAfter", "PassLowerAfter", "PassBothDone",
             "QuestEvent", "QuestEventClaim", "QuestCloseReward", "FlowTransitionFailed"]
    assert reward_summary("QuestRewards", trace)["confirmed"] == ["每周任务", "下方月卡"]
    assert not reward_summary("QuestRewards", ["MonthPass", "PassBothDone"])["confirmed"]
    assert not reward_summary("QuestDailyEnergy", [
        "QuestDailyChest20", "QuestDailyChest20Confirmed", "QuestEnergyReceived"])["confirmed"]


def test_event_periods_cannot_borrow_each_others_receipts():
    first = ["QuestEvent", "QuestEventClaim", "QuestEventDone", "QuestEventSecondSwitch"]
    second = ["QuestEventSecondClaim", "QuestCloseReward", "QuestEventSecondDone"]
    assert reward_summary("QuestRewards", first + second)["confirmed"] == ["活动任务下期"]
    first.insert(2, "QuestCloseReward")
    assert reward_summary("QuestRewards", first + second[:-1])["confirmed"] == ["活动任务"]


@pytest.mark.evidence
def test_native_collection():
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", __name__],
                            cwd=ROOT, capture_output=True, encoding="utf8", errors="replace", timeout=200)
    assert not result.returncode, result.stdout + result.stderr


def native():
    sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "agent")]
    from tests.native_agent import bind_static_inspections
    from probe_pipeline import load_bundle, DEFAULT_RESOURCE, read_frame, Tasker
    from tools.replay.rewards import energy_frames, five_claims, four_claims, rewards
    from tools.node_reports import month_pass_summary, skip_notices

    Tasker.set_stdout_level(0)
    Tasker.set_log_dir(str(ROOT / "debug/reward-collection-replay"))
    resource = load_bundle(DEFAULT_RESOURCE)
    ctrl, tasker = bind_static_inspections(resource, [energy_frames("claimed", read_frame)[0]], NODES)
    changes = {n: {"timeout": 2200, "rate_limit": 75, "post_wait_freezes": 0, "pre_wait_freezes": 0}
               for n in resource.node_list if n.startswith(("Quest", "Pass", "Month", "Nav", "CheckHome", "TaskStartHome"))}
    changes["FlowRetryFirst"] = {"enabled": False}

    def run(entry, frames, success=True):
        ctrl.inputs.clear()
        ctrl.frames = iter(frames)
        ctrl.frame = next(ctrl.frames)
        detail = tasker.post_task(entry, changes).wait().get()
        names = [n.name for n in detail.nodes]
        trace = (names, ctrl.inputs)
        assert detail.status.succeeded == success, trace
        assert len(ctrl.inputs) == len(frames) - 1, trace
        assert names.count("QuestOpenRegular") == names.count("TaskStartHome") == 1, trace
        assert not BLOCKED_NODES.intersection(names)
        assert all(not n.startswith(("Work", "Session", "Dispatch", "Battle")) for n in names)
        if success:
            assert names[-1] == "AtHomepage_Template", trace
        return names, detail.nodes

    for mode, target in (("claim", "QuestEnergyReceived"), ("claimed", "QuestEnergyAlready"),
                         ("below", "QuestEnergyBelow"), ("available", "QuestEnergyReceived")):
        names, nodes = run("QuestDailyEnergy", energy_frames(mode, read_frame))
        assert len(skip_notices(resource, nodes)) == names.count(target) == 1
        assert set(PHASES).intersection(names) == {"QuestDaily"}
        assert names.count("QuestDailyClaim") == names.count("QuestCloseReward") == int(mode == "claim")
        paid = target == "QuestEnergyReceived"
        assert names.count("QuestDailyChest20Confirmed") == int(paid)
        assert [p[1:] for p in ctrl.inputs if p[2] == 330] == ([[235, 330]] if paid else [])
        assert not any(n.startswith(("QuestDailyChest40", "QuestDailyChest60", "QuestDailyChest80",
                                     "QuestDailyChest100")) for n in names)

    # 点击后画面不变且收据未出现，只可观察，不能再点一次或报成功。
    start, active, *_ = energy_frames("available", read_frame)
    names, _ = run("QuestDailyEnergy", [start, active, active], False)
    assert names.count("QuestDailyChest20") == 1 and "QuestEnergyReceived" not in names
    assert not reward_summary("QuestDailyEnergy", names)["confirmed"]

    for mode, claims in (("all", 4), ("repeat", 0), ("claim", 3), ("final", 1)):
        frames = four_claims(read_frame) if mode == "all" else list(map(read_frame, rewards(mode)))
        names, nodes = run("QuestRewards", frames)
        assert tuple(n for n in names if n in PHASES) == PHASES
        assert names.count("QuestTabComplete") == 2 and names.count("QuestCloseReward") == claims
        assert names.count("QuestMilestonesClaim") == int(mode == "all")
        assert names.count("QuestEventClaim") == int(claims > 1)
        assert not any(name.startswith("QuestEnergy") or name == "QuestSkipEnergy" for name in names)
        cards = ["upper", "lower"] if claims > 1 else []
        assert month_pass_summary(nodes) == dict.fromkeys(("clicked", "receipts", "verified"), cards)
        assert names.count("PassReceipt") == len(cards)
        if not claims:
            assert not reward_summary("QuestRewards", names)["confirmed"]

    names, _ = run("QuestRewards", five_claims(read_frame))
    assert names.count("QuestCloseReward") == 5
    assert names.count("QuestEventClaim") == names.count("QuestEventSecondClaim") == 1
    assert reward_summary("QuestRewards", names)["confirmed"][-2:] == ["活动任务", "活动任务下期"]

    frames = list(map(read_frame, rewards("claim")))
    # 上方月卡点击后缺收据，后续购买或下卡点击都不允许。
    first = next(i for i, p in enumerate(rewards("claim")) if p.name == "03-month.png")
    names, nodes = run("QuestRewards", [*frames[:first + 1], frames[first]], False)
    assert month_pass_summary(nodes) == {"clicked": ["upper"], "receipts": [], "verified": []}
    assert "PassLowerClaim" not in names and "QuestEventGo" not in names
    assert reward_summary("QuestRewards", names)["confirmed"] == ["每日任务", "日活跃度 60 档宝箱", "每周任务"]


if __name__ == "__main__":
    native()

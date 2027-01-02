"""免费预设的 PI 解析、动作检查与离线命令回放。测试绝不启动真实设备进程。"""

import json
import subprocess
from unittest.mock import Mock

import pytest

from tools import replay_preset as replay
from tools.replay.guards import DAILY_MARKET_ANCHORS
from tools.replay.policy import SESSION_GATES
from tools.reward_review import review_claims
from tools.pipeline_nodes import load_pipeline


@pytest.fixture(autouse=True)
def runner(monkeypatch):
    runner = Mock(side_effect=AssertionError("禁止运行真实 device.py"))
    monkeypatch.setattr(replay.subprocess, "run", runner)
    return runner


@pytest.fixture
def pi(monkeypatch):
    original = replay.read_json
    path = replay.ASSETS / "interface.json"
    data = original(path)
    data["preset"] = replay.replay_presets()
    monkeypatch.setattr(replay, "replay_presets", lambda: data["preset"])
    monkeypatch.setattr(replay, "read_json", lambda p: data if p == path else original(p))
    return data


def preset_task(pi, preset, name):
    tasks = next(p["task"] for p in pi["preset"] if p["name"] == preset)
    return next(task for task in tasks if task["name"] == name)


def protected(override, work=False):
    attach = override["DailyMarketConfig"]["attach"]
    assert attach["buy_coin"] is False
    assert attach["buy_discount"] is False
    assert override["DailyMarketBuyClick"]["enabled"] is False
    assert override["WorkMarketBuyClick"]["enabled"] is False
    assert override["WorkMarketConfig"]["attach"]["buy_work"] is False
    for key in SESSION_GATES | {"SessionDailyPlay", "SessionXPPlay", "SessionXP"}:
        assert override[key] == {"enabled": False}
    assert override["WorkAutoMatch"] == override["WorkAutoConfirm"] == {"enabled": False}
    if work:
        assert override["WorkAuto"] == {"attach": {"quick": False}}
        assert override["WorkDispatch"] == {"attach": {"limit": "half"}}
        assert override["WorkQuotaStart"] == {"enabled": True}
        assert "DispatchSubmit" not in override
    else:
        assert override["WorkAuto"] == override["WorkDispatch"] == override["DispatchSubmit"] == {"enabled": False}


@pytest.mark.parametrize("panel,index", [("BattleRefillDrinkPanel", 4), ("BattleRefillGemPanel", 0)])
def test_energy_refill_cannot_redirect_to_confirmation(monkeypatch, panel, index):
    original = replay.read_json

    def altered(path):
        data = original(path)
        if panel in data:
            data[panel]["recognition"]["param"]["box_index"] = index
        return data

    monkeypatch.setattr(replay, "read_json", altered)
    with pytest.raises(ValueError, match="左侧取消"):
        replay.load_plan("免费日常")


@pytest.mark.parametrize("tamper", ["box", "template", "anchor", "guard"])
def test_free_plan_rejects_unsafe_gem_cancel(monkeypatch, tamper):
    original = replay.read_json

    def altered(path):
        data = original(path)
        if tamper == "box" and "GemDialogCancel" in data:
            data["GemDialogCancel"]["recognition"]["param"]["box_index"] = 0
        if tamper == "template" and "DialogCancelAnywhere" in data:
            data["DialogCancelAnywhere"]["recognition"]["param"]["template"] = ["market/anchors/refresh_yes.png"]
        if tamper == "anchor" and "WorkRefreshGem" in data:
            data["WorkRefreshGem"]["anchor"]["GemDialogReturn"] = "DispatchSubmit"
        if tamper == "guard" and "DispatchScan" in data:
            data["DispatchScan"]["attach"]["guard"] = "DispatchSubmit"
        return data

    monkeypatch.setattr(replay, "read_json", altered)
    with pytest.raises(ValueError, match="虹石|打工"):
        replay.load_plan("扩展日常")


@pytest.mark.parametrize("preset,count", [("免费日常", 7), ("市集仅领免费", 1), ("扩展日常", 9)])
def test_default_is_offline(preset, count, capsys, runner, tmp_path):
    path = tmp_path / "no-report.json"
    assert replay.main([preset, "--address", "offline", "--report", str(path)]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert not plan["execute"]
    assert len(plan["steps"]) == count
    for step in plan["steps"]:
        protected(step["override"], step["entry"] == "WorkAuto")
    market = next(s for s in plan["steps"] if s["entry"] == "DailyMarket")
    assert market["override"]["DailyMarketConfig"]["attach"]["pick_coin_特卖型录"] is True
    assert not path.exists()
    runner.assert_not_called()


def test_resolve_option_defaults_explicit_and_disabled(pi):
    preset_task(pi, "免费日常", "启动与登录")["enabled"] = False
    pi["option"]["体力领取方式"]["default_case"] = "固定 50"
    preset_task(pi, "免费日常", replay.MARKET)["option"].update({"打折商品": [], "金币商品": ["心得兑换券"]})
    plan = replay.load_plan("免费日常")
    assert plan[0]["entry"] == "CheckHomepage_Mail"
    assert plan[1]["override"]["RollSausageEnergy"]["enabled"] is True
    assert plan[3]["override"]["DailyMarketConfig"]["attach"] == {
        "buy_coin": False, "buy_discount": False, "pick_coin_心得兑换券": True,
    }
    del preset_task(pi, "免费日常", "领取体力")["option"][replay.ENERGY]
    step = replay.load_plan("免费日常")[1]
    assert step["override"]["RollSausageEnergy"]["enabled"] is False
    assert step["override"]["ClickGetEnergy"]["enabled"] is True


def test_extended_keeps_the_default_and_original_steps(pi):
    assert [p["name"] for p in pi["preset"]] == [
        "免费日常", "市集仅领免费", "扩展日常",
    ]
    regular, shop, extended = (p["task"] for p in pi["preset"][:3])
    assert [s for s in extended if s["name"] not in replay.EXTRA_ENTRIES] == regular
    assert preset_task(pi, "扩展日常", replay.MARKET) == shop[0]
    assert shop[0]["option"] == {"购买打折商品": "No", "购买金币商品": "No"}
    assert preset_task(pi, "扩展日常", "日常培欲")["option"] == {"培欲处理": "只领取"}
    assert [step["entry"] for step in replay.load_plan("扩展日常")] == [
        "Startup", "CheckHomepage_Mail", "CheckHomepage_Energy", "CheckHomepage_Gacha", "DailyMarket", "GuildDailyRewards",
        "WorkAuto", "SessionDaily", "QuestRewards",
    ]


@pytest.mark.parametrize("name", ["日常", "日常Lite", "推图", "特殊功能"])
def test_client_queues_are_never_executable_by_the_free_runner(name, runner):
    with pytest.raises(ValueError, match="免费预设"):
        replay.load_plan(name)
    runner.assert_not_called()


def test_disable_dispatch_and_spending_per_step():
    pipeline = replay.ASSETS / "resource/base/pipeline"
    nodes = load_pipeline(pipeline)
    nodes.setdefault("WorkDispatch", {"enabled": True})
    nodes.setdefault("DispatchSubmit", {"enabled": True})
    steps = replay.build_plan(replay.read_json(replay.ASSETS / "interface.json"), "扩展日常", nodes)
    for step in steps:
        protected(step["override"], step["entry"] == "WorkAuto")


@pytest.mark.parametrize("change", [
    lambda pi: preset_task(pi, "扩展日常", "自动打工").update(name="打工市集"),
    lambda pi: preset_task(pi, "扩展日常", replay.MARKET)["option"].update(购买打折商品="Yes"),
    lambda pi: preset_task(pi, "扩展日常", replay.MARKET)["option"].pop("购买金币商品"),
    lambda pi: next(t for t in pi["task"] if t["name"] == "自动打工").update(entry="WorkDispatch"),
    lambda pi: preset_task(pi, "扩展日常", "自动打工").update(option={"计算最优打工方案": "No"}),
])
def test_extended_refuses_paid_or_dispatch_before_execution(change, pi, runner):
    change(pi)
    with pytest.raises(SystemExit):
        replay.main(["扩展日常", "--execute", "--address", "offline"])
    runner.assert_not_called()


@pytest.mark.parametrize("node, change", [
    ("DailyLoginRewardRetry", lambda n: n.update(max_hit=2)),
    ("DailyLoginRewardRetry", lambda n: n.update(recognition={"type": "DirectHit"})),
    ("DailyLoginRewardReview", lambda n: n["next"].reverse()),
    ("TapToStart", lambda n: n["next"].append("DailyLoginRewardRetry")),
    ("WorkAutoClaim", lambda n: n["recognition"]["param"].update(box_index=0)),
    ("WorkGoldFill", lambda n: n["recognition"]["param"].update(roi=[190, 1188, 153, 46])),
    ("WorkAutoClaim", lambda n: n.update(max_hit=2)),
    ("WorkQuotaPage", lambda n: n.update(post_delay=3000)),
    ("WorkQuotaPage", lambda n: n["action"]["param"]["custom_action_param"].update(time=1)),
    ("WorkQuotaPage", lambda n: n["action"]["param"]["custom_action_param"].update(target=[0, 0, 720, 1280])),
    ("WorkQuotaMall", lambda n: n.update(on_error=["DispatchScan"])),
    ("WorkQuotaRecover", lambda n: n.update(next=["WorkDispatch"])),
    ("WorkQuotaRecover", lambda n: n.update(action={"type": "Click"})),
    ("WorkAuto", lambda n: n.update(next=["WorkMarket"])),
    ("WorkAutoAfterReceipt", lambda n: n.update(next=["CheckHomepage_Template"])),
    ("WorkAutoOpen", lambda n: n["recognition"]["param"].update(box_index=0)),
    ("WorkDispatch", lambda n: n.update(next=["WorkAutoOpen"])),
    ("WorkDispatch", lambda n: n.update(max_hit=2)),
    ("WorkDispatch", lambda n: n.update(recognition={"type": "DirectHit"})),
    ("DispatchPickRead", lambda n: n.update(on_error=["DispatchPickConfirm", "FlowRetryFirst"])),
    ("DispatchPickRead", lambda n: n.update(on_error=["DispatchPickStale", "DispatchSubmit"])),
    ("DispatchPickStale", lambda n: n.update(recognition={"type": "DirectHit"})),
    ("DispatchPickStale", lambda n: n.update(action={"type": "Click"})),
    ("DispatchPickStale", lambda n: n.update(next=["DispatchPickConfirm"])),
    ("DispatchPickStale", lambda n: n.update(on_error=["DispatchSubmit"])),
    ("DispatchPickMore", lambda n: n.update(on_error=["FlowRetryFirst"])),
    ("DispatchPickMore", lambda n: n.update(next=["DispatchPickStale"])),
    ("WorkClaimDone", lambda n: n["recognition"]["param"]["all_of"].pop()),
    ("GuildClaim", lambda n: n.update(on_error=["DailyMarketBuyClick"])),
    ("GuildPoolAdd", lambda n: n.update(max_hit=5)),
    ("GuildPoolSubmit", lambda n: n.update(max_hit=2)),
    ("GuildEscapeSubmit", lambda n: n.update(anchor={"QuestAfterClaim": "GuildPoolReceipt"})),
    ("GuildPoolButton", lambda n: n["recognition"]["param"].update(roi=[378, 607, 115, 42])),
    ("GuildOwnGold", lambda n: n["recognition"]["param"].update(roi=[378, 607, 115, 42])),
    ("GuildWishComplete", lambda n: n.update(recognition={"type": "DirectHit"})),
    ("GuildEscapeReady", lambda n: n.update(recognition={"type": "DirectHit"})),
    ("GuildOpenEscape", lambda n: n["recognition"]["param"]["all_of"].remove("GuildPreparing")),
    ("GuildClaim", lambda n: n.update(anchor={"QuestAfterClaim": "WorkMarket"})),
    ("WorkAutoClaim", lambda n: n.update(next=["QuestCloseReward", "WorkClaimDone"])),
    ("QuestWeeklyClaim", lambda n: n.pop("anchor")),
    ("QuestCloseReward", lambda n: n.update(next=["[Anchor]Other"])),
    ("QuestCloseReward", lambda n: n.update(recognition={"type": "DirectHit"})),
    ("QuestDailyDone", lambda n: n.update(next=["[Anchor]QuestAfterClaim"])),
    ("QuestWeeklyDone", lambda n: n.update(next=["QuestCloseReward"])),
    ("GuildClaimFill", lambda n: n["recognition"]["param"].update(count=1)),
    ("QuestEventTicket", lambda n: n["recognition"]["param"].update(box_index=0)),
    ("QuestEventCard", lambda n: n["action"]["param"].update(target_offset=[0, 0, 0, 0])),
])
def test_extended_rejects_unreviewed_targets(node, change, monkeypatch):
    original = replay.read_json

    def altered(path):
        data = original(path)
        if node in data:
            change(data[node])
        return data

    monkeypatch.setattr(replay, "read_json", altered)
    with pytest.raises(ValueError):
        replay.load_plan("扩展日常")


@pytest.mark.parametrize("args", [
    ["免费日常", "--execute"], ["市集仅领免费", "--execute", "--address", " "],
    ["战斗", "--execute", "--address", "offline"], ["免费日常", "--exec", "--address", "offline"],
])
def test_requires_explicit_execution_and_address(args, runner):
    with pytest.raises(SystemExit):
        replay.main(args)
    runner.assert_not_called()


@pytest.mark.parametrize("change", [
    lambda pi: pi["preset"][0]["task"][-1].update(name="普通主线推图"),
    lambda pi: preset_task(pi, "免费日常", "日常培欲")["option"].update(培欲处理="第一间抽一次"),
    lambda pi: preset_task(pi, "免费日常", "日常培欲").pop("option"),
    lambda pi: pi["option"]["培欲处理"]["cases"][2]["pipeline_override"]["SessionPlanBegin"].update(enabled=False),
    lambda pi: preset_task(pi, "免费日常", replay.MARKET)["option"].update(购买金币商品="Yes"),
    lambda pi: preset_task(pi, "免费日常", replay.MARKET)["option"].pop("购买打折商品"),
    lambda pi: preset_task(pi, "免费日常", replay.MARKET)["option"].update(金币商品="特卖型录"),
    lambda pi: preset_task(pi, "免费日常", replay.MARKET)["option"].update(未知配置=True),
    lambda pi: pi["task"][0].update(entry="BattleTrial"),
    lambda pi: pi["task"][0].update(pipeline_override={"BattleTrial": {"enabled": True}}),
    lambda pi: pi["option"]["体力领取方式"]["cases"][0]["pipeline_override"].update(
        RollSausageEnergy={"action": {"type": "Click"}}),
    lambda pi: pi["option"]["体力领取方式"]["cases"][0]["pipeline_override"]["ClickGetEnergy"].update(enabled=True),
    lambda pi: pi["option"]["购买金币商品"]["cases"][1]["pipeline_override"]["DailyMarketConfig"]
        ["attach"].update(buy_coin=0),
    lambda pi: pi["option"]["金币商品"]["cases"][0]["pipeline_override"].update(
        DailyMarketBuyClick={"enabled": True}),
])
def test_unsafe_plan_fails_before_first_command(change, pi, runner, tmp_path):
    change(pi)
    path = tmp_path / "not-started.json"
    with pytest.raises(SystemExit):
        replay.main(["免费日常", "--execute", "--address", "offline", "--report", str(path)])
    assert not path.exists()
    runner.assert_not_called()


@pytest.mark.parametrize("change", [
    lambda data: data["DailyMarketConfig"]["attach"].update(market="work", buy_work=True),
    lambda data: data["DailyMarketPick"]["attach"].update(buy_coin=True),
    lambda data: data["DailyMarketPick"]["action"]["param"]["custom_action_param"].update(free_node="Other"),
    lambda data: data["DailyMarketSwipe"]["action"].update(type="Click"),
    lambda data: data["DailyMarketBuyFreeClick"].update(recognition={"type": "DirectHit"}),
    lambda data: data["DailyMarket"].update(next=["BattleTrial"]),  # 已移到回放样本，生产资源内不存在
    lambda data: data["DailyMarket"].update(next=["BattleTrialClimb"]),  # 存在但不属于免费市集
    lambda data: data.pop("DailyMarketBuyClick"),
])
def test_changed_pipeline_action_or_guard_is_blocked(change, monkeypatch):
    original = replay.read_json

    def altered(path):
        data = original(path)
        if "DailyMarket" in data:
            change(data)
        return data

    monkeypatch.setattr(replay, "read_json", altered)
    with pytest.raises(ValueError):
        replay.load_plan("市集仅领免费")


@pytest.mark.parametrize("name,change", [
    ("TaskStartHome", {"next": ["QueueHome"]}),
    ("QueueHome", {"recognition": {"type": "DirectHit"}}),
    ("QueueHomeBlocked", {"recognition": {"type": "DirectHit"}}),
    ("QueuePageStart", {"next": ["DailyMarketBuyClick"]}),
    ("QueuePageEnd", {"action": {"type": "Click"}}),
    ("NavGuildSignClose", {"max_hit": 2}),
    ("GuildSignConfirm", {"recognition": {"type": "DirectHit"}}),
    ("SausageInspect", {"recognition": {"type": "DirectHit"}}),
    ("SausageChoices", {"recognition": {"type": "DirectHit"}}),
    ("SausageResultReady", {"recognition": {"type": "DirectHit"}}),
    ("SausageRewardClose", {"recognition": {"type": "DirectHit"}}),
    ("SausageRewardClose", {"next": ["RollSausageEnergy"]}),
    ("RollSausageEnergy", {"next": ["SausageInspect"]}),
    ("ClickGetEnergy", {"next": ["RollSausageEnergy"]}),
    ("SausageResultReturn", {"next": ["ClickGetEnergy"]}),
])
def test_bonus_and_popup_must_keep_reviewed_guards(name, change, monkeypatch):
    original = replay.read_json

    def altered(path):
        data = original(path)
        if name in data:
            data[name].update(change)
        return data

    monkeypatch.setattr(replay, "read_json", altered)
    with pytest.raises(ValueError):
        replay.load_plan("免费日常")


def test_bonus_report_separates_the_two_receipts():
    first = ["RollSausageEnergy", "SausageRewardClose", "SausageResultReturn", "SausageInspect"]
    extra = ["RollSausageEnergy", "SausageResultReturn"]
    report = replay.reward_summary("CheckHomepage_Energy", [*first, *extra, "SausageClosed"])
    assert report["confirmed"] == ["掷骰体力", "额外掷骰体力"]
    partial = replay.reward_summary("CheckHomepage_Energy", [*first, extra[0], "SausageClosed"])
    assert partial["confirmed"] == ["掷骰体力"]
    partial = replay.reward_summary("CheckHomepage_Energy", [first[0], *extra, "SausageClosed"])
    assert partial["confirmed"] == ["掷骰体力"]


def result(entry, *, code=0, **changes):
    end = "Main" if entry == "Startup" else "AtHomepage_Template"
    data = {"entry": entry, "address": "offline", "nodes": [entry, end], "status": "succeeded", **changes}
    return subprocess.CompletedProcess([], code, "[INFO] 市集日志\n" + json.dumps(data) + "\n", "")


def test_device_report_is_independent_of_driver_log_order():
    run = result("Startup")
    assert replay.device_report(run.stdout + "connect not same day\n")["nodes"] == ["Startup", "Main"]
    assert replay.device_report('{"log":"startup"}\n' + run.stdout + "driver exit\n")["entry"] == "Startup"
    for mixed in ("not JSON", run.stdout * 2, run.stdout + '{"address":', run.stdout + '{"entry":"other"}'):
        with pytest.raises(ValueError):
            replay.device_report(mixed)


def test_each_subprocess_has_guards_and_fresh_options(runner, tmp_path):
    path = tmp_path / "run.json"
    runner.side_effect = [result(entry) for entry in replay.ENTRIES.values()]
    assert replay.main(["免费日常", "--execute", "--address", "offline", "--report", str(path)]) == 0
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["status"] == "succeeded"
    assert len(report["steps"]) == runner.call_count == 7
    for call, entry in zip(runner.call_args_list, replay.ENTRIES.values()):
        cmd = call.args[0]
        assert "--frames" not in cmd and "--save" not in cmd
        assert cmd[4:9] == ["--address", "offline", "run", entry, "--override"]
        assert cmd[3].endswith("device.py")
        override = json.loads(cmd[9])
        protected(override)
        assert ("RollSausageEnergy" in override) == (entry == "CheckHomepage_Energy")
        assert not any(n.startswith("Once") or n == "DailyOnce" for n in override)


def test_frames_are_opt_in_per_step_and_never_overwrite(runner, tmp_path):
    path = tmp_path / "report.json"
    frames = tmp_path / "states"
    args = ["市集仅领免费", "--address", "offline", "--report", str(path), "--frames", str(frames)]
    assert replay.main(args) == 0 and not frames.exists()
    runner.assert_not_called()
    runner.side_effect = [result("DailyMarket", frames=["002-AtHomepage_Template.png"])]
    assert replay.main(args + ["--execute"]) == 0
    command = runner.call_args.args[0]
    protected(json.loads(command[9]))
    folder = frames / "01-DailyMarket"
    assert command[10:] == ["--frames", str(folder), "--save", str(folder.with_suffix(".png"))]
    step = json.loads(path.read_text(encoding="utf-8"))["steps"][0]
    assert step["frame_dir"] == folder.name and step["frames"] == ["002-AtHomepage_Template.png"]
    with pytest.raises(SystemExit):
        replay.main(args + ["--execute", "--report", str(tmp_path / "other.json")])
    assert runner.call_count == 1 and not (tmp_path / "other.json").exists()


def test_extended_commands_and_abort_after_unexpected_work_trace(runner, tmp_path):
    entries = [s["entry"] for s in replay.load_plan("扩展日常")]
    commands = [result(entry) for entry in entries]
    work = entries.index("WorkAuto")
    commands[work] = result("WorkAuto", nodes=["WorkAuto", "WorkAutoMatch", "AtHomepage_Template"])
    runner.side_effect = commands
    report = tmp_path / "partial.json"
    assert replay.main(["扩展日常", "--execute", "--address", "offline", "--report", str(report)]) == 1
    assert runner.call_count == work + 1
    assert runner.call_args.args[0][-2:] == ["--timeout", "900"]
    assert runner.call_args.kwargs["timeout"] == 960
    assert all(call.kwargs["timeout"] == 420 for call in runner.call_args_list[:-1])
    for call in runner.call_args_list:
        protected(json.loads(call.args[0][9]), call.args[0][7] == "WorkAuto")
    assert json.loads(report.read_text("utf-8"))["steps"][-1]["status"] == "failed"


@pytest.mark.parametrize("failure", [
    result("CheckHomepage_Mail", code=1), result("CheckHomepage_Mail", status="timeout"),
    result("CheckHomepage_Mail", address="other"), result("CheckHomepage_Mail", nodes=[]),
    result("CheckHomepage_Mail", nodes=["CheckHomepage_Mail", "SessionDailyPlay", "AtHomepage_Template"]),
    result("CheckHomepage_Mail", nodes=["CheckHomepage_Mail", "DailyMarketBuyClick", "AtHomepage_Template"]),
    result("DailyMarket"), subprocess.CompletedProcess([], 0, "not JSON", ""),
    subprocess.TimeoutExpired([], 420),
])
def test_stop_on_first_failure_with_partial_report(failure, runner, tmp_path):
    path = tmp_path / "partial.json"
    runner.side_effect = [result("Startup"), failure]
    assert replay.main(["免费日常", "--execute", "--address", "offline", "--report", str(path)]) == 1
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["status"] == "failed"
    assert [s["status"] for s in report["steps"]] == ["succeeded", "failed"]
    assert runner.call_count == 2


def test_timeout_with_empty_task_detail_preserves_stop_state(runner, tmp_path):
    path = tmp_path / "timeout.json"
    runner.side_effect = [result("Startup", status="timeout", code=1, nodes=[], stop_confirmed=False)]
    assert replay.main(["免费日常", "--execute", "--address", "offline", "--report", str(path)]) == 1
    step = json.loads(path.read_text(encoding="utf-8"))["steps"][0]
    assert step["device_status"] == "timeout"
    assert step["stop_confirmed"] is False
    assert runner.call_count == 1


@pytest.mark.parametrize("failure", [
    result("CheckHomepage_Mail", status="failed", code=1,
           nodes=["CheckHomepage_Mail", "CheckMail", "", "FlowRetryFirst", "", "FlowRetrySecond",
                  "", "FlowTransitionFailed"]),
    result("CheckHomepage_Mail", status="timeout", stop_confirmed=True, code=1, nodes=["CheckHomepage_Mail"]),
])
def test_exhausted_transition_is_reported_and_next_tasks_run(runner, tmp_path, failure):
    path = tmp_path / "skipped.json"
    steps = [result(k) for k in replay.ENTRIES.values()]
    steps[1] = failure
    runner.side_effect = steps
    assert replay.main(["免费日常", "--execute", "--address", "offline", "--report", str(path)]) == 1
    report = json.loads(path.read_text("utf-8"))
    assert report["status"] == "partial" and report["skipped"] == ["CheckHomepage_Mail"]
    assert report["steps"][1]["status"] == "skipped"
    assert report["steps"][-1]["status"] == "succeeded"
    assert runner.call_count == len(steps)


def test_existing_report_is_preserved_before_execution(runner, tmp_path):
    path = tmp_path / "existing.json"
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit):
        replay.main(["免费日常", "--execute", "--address", "offline", "--report", str(path)])
    runner.assert_not_called()
    assert path.read_text(encoding="utf-8") == "{}"


@pytest.mark.evidence
def test_report_distinguishes_rewards_from_gray_buttons_and_existing_states():
    root = replay.ROOT / "DevDocs/evidence/refresh-20261227"
    morning = json.loads((root / "02-morning.json").read_text(encoding="utf-8"))
    results = {s["entry"]: replay.reward_summary(s["entry"], s["nodes"]) for s in morning["steps"]}
    assert results["CheckHomepage_Energy"]["confirmed"] == ["掷骰体力"]
    assert results["CheckHomepage_Gacha"]["confirmed"] == []
    assert results["QuestEvent"]["confirmed"] == []
    assert results["DailyMarket"]["confirmed"] == ["市集免费商品"]
    assert replay.reward_summary("DailyMarket", ["DailyMarketPick"])["observations"] == ["本次未点击免费购买"]
    assert replay.reward_summary("DailyMarket", ["DailyMarketBuyFreeClick"])["observations"] == [
        "已点击免费购买，未确认奖励弹窗"]
    assert results["QuestDaily"]["confirmed"] == ["每日任务", "日活跃度 60 档宝箱"]
    assert results["QuestWeekly"]["confirmed"] == []
    assert "活跃度末档已领" in results["QuestWeekly"]["observations"]
    after = json.loads((root / "22-quest-after-work.json").read_text(encoding="utf-8-sig"))
    assert replay.reward_summary("QuestDaily", after["nodes"])["confirmed"] == ["每日任务", "日活跃度 100 档宝箱"]
    assert not replay.reward_summary("QuestDaily", ["QuestCloseReward", "QuestDailyClaim",
                                                   "QuestDailyDone", "AtHomepage_Template"])["confirmed"]


@pytest.mark.parametrize("preset", ["免费日常", "扩展日常"])
def test_independent_tasks_read_only_the_game(pi, preset):
    plan = replay.load_plan(preset)
    energy, gacha = [s for s in plan if s["entry"] in {"CheckHomepage_Gacha", "CheckHomepage_Energy"}]
    assert energy["override"]["RollSausageEnergy"] == {"enabled": True}
    assert energy["override"]["ClickGetEnergy"] == {"enabled": False}
    assert not gacha["options"]
    assert all("DailyOnce" not in s["override"] for s in plan)
    preset_task(pi, preset, "每日免费单抽")["option"] = {"重新检查已记录项目": "Yes"}
    with pytest.raises(ValueError):
        replay.load_plan(preset)


def test_no_extra_presets_or_combined_entries(pi):
    review_claims(pi)
    pi["task"].append({"name":"obsolete", "entry":"DailyOnce"})
    with pytest.raises(ValueError, match="不能公开"):
        review_claims(pi)
    with pytest.raises(ValueError, match="免费预设"):
        replay.load_plan("快速日常")


@pytest.mark.parametrize("preset", ["免费日常", "扩展日常"])
@pytest.mark.parametrize("node,attr,value", [
    ("CheckHomepage_Energy", "next", ["OnceOpen"]), ("GachaInspect", "next", ["ClickFreeGacha"]),
    ("GachaTicketOnly", "next", ["ClickFreeGacha"]), ("GachaTicketOnly", "recognition", {}),
    ("GachaDrawConfirmed", "next", ["ClickFreeGacha"]), ("GachaRegularSingle", "recognition", {}),
    ("CloseGachaResult", "next", ["GachaTicketOnly"]), ("GachaReveal", "max_hit", 4),
    ("GachaReveal", "repeat", 3), ("GachaReveal", "next", ["GachaReveal", "CloseGachaResult"]),
    ("GachaReveal", "next", ["ClickFreeGacha"]), ("ClickFreeGacha", "max_hit", 2),
    ("GachaReveal", "action", {"type": "Click", "param": {"target": [359, 1057]}}),
])
def test_daily_rewards_cannot_bypass_action_guards(monkeypatch, preset, node, attr, value):
    original = replay.read_json

    def altered(path):
        data = original(path)
        if node in data:
            data[node][attr] = value
        return data

    monkeypatch.setattr(replay, "read_json", altered)
    with pytest.raises(ValueError):
        replay.load_plan(preset)


def test_daily_summary_distinguishes_skipping_from_receiving():
    entry = "CheckHomepage_Gacha"
    skipped = replay.reward_summary(entry, ["IntoGacha", "GachaInspect", "GachaTicketOnly"])
    assert not skipped["confirmed"] and skipped["observations"] == ["今日已抽取，单抽需券，本次跳过"]
    drew = ["ClickFreeGacha", "CloseGachaResult", "GachaDrawConfirmed"]
    earned = replay.reward_summary(entry, drew)
    assert earned["confirmed"] == ["常驻免费单抽"] and not earned["observations"]
    assert not replay.reward_summary(entry, drew[:2])["confirmed"]
    assert not replay.reward_summary(entry, drew[1:])["confirmed"]
    assert not replay.reward_summary(entry, ["IntoGacha", "GachaInspect"])["observations"]


@pytest.mark.parametrize("preset", ["免费日常", "扩展日常"])
def test_shared_daily_quest_only_claims_and_cannot_inherit_paid_workflows(pi, preset):
    step, = [item for item in replay.load_plan(preset) if item["entry"] == "QuestRewards"]
    assert step["options"] == {}
    patch = step["override"]
    for key in ("WorkDispatch", "DispatchSubmit", "SessionDailyPlay", "SessionPlanBegin"):
        assert patch[key] == {"enabled": False}
    item = preset_task(pi, preset, "领取奖励")
    item["option"] = {"日活补足方式": "仅派遣 1 项"}
    with pytest.raises(ValueError):
        replay.load_plan(preset)
    item["option"].clear()
    replay.load_plan(preset)
    pi["option"]["日活补足方式"] = {}
    with pytest.raises(ValueError, match="只领奖"):
        review_claims(pi)


def test_work_single_visit_accepts_navigation_before_open_and_requires_a_receipt_per_submit(runner):
    before = ["WorkAuto", "TaskStartHome", "CheckHomepage_Template", "NavReturn", "AtHomepage_Template",
              "WorkAutoOpen", "WorkAutoInspect"]
    claim = ["WorkAutoClaim", "QuestCloseReward", "WorkAutoAfterReceipt"]
    end = ["DispatchFinish", "CheckHomepage_Template", "NavReturn", "AtHomepage_Template"]
    captured = ["WorkDispatch", "DispatchScan", "DispatchSubmit", "DispatchScan"]
    step = {"entry": "WorkAuto", "override": {}}

    for middle in (["WorkBoardCleared"], [*claim, "WorkBoardCleared"], ["WorkDispatch", "DispatchScan"],
                   [*claim, *captured], captured, [*captured, "DispatchSubmit", "DispatchScan"]):
        runner.side_effect = [result("WorkAuto", nodes=before + middle + end)]
        assert replay.run_step(step, "offline")["status"] == "succeeded"

    for middle in (claim, [], ["WorkAutoClaim", *captured], ["WorkDispatch"], ["WorkDispatch", "DispatchScan",
                   "DispatchSubmit"], ["WorkBoardCleared", *captured], [*claim, "NavReturn", *captured],
                   ["DispatchSubmit", *captured], ["WorkDispatch", "DispatchSubmit", "DispatchScan"],
                   [*captured, "WorkAutoOpen"], [*captured, "WorkDispatch"], [*claim, *claim, *captured],
                   ["DispatchScan", *captured], ["WorkAutoClaim", "DispatchOpenRow", *claim[1:], *captured],
                   ["WorkBoardCleared", "DispatchForm"], [*captured, "DispatchShortfall"]):
        runner.side_effect = [result("WorkAuto", nodes=before + middle + end)]
        assert replay.run_step(step, "offline")["status"] == "failed"


def test_work_recording_uses_the_observed_decisions(tmp_path):
    from tools.measure.work_visit import replay_frames

    trace = [
        "WorkAuto", "TaskStartHome", "CheckHomepage_Template", "AtHomepage_Template",
        "WorkAutoOpen", "WorkAutoInspect", "WorkAutoClaim", "QuestCloseReward", "WorkAutoAfterReceipt",
        "WorkDispatch", "DispatchScan", "DispatchDown", "DispatchScan", "DispatchOpenRow",
        "DispatchEmpty", "DispatchForm", "DispatchFilled", "DispatchLeaveTeam",
        "DispatchScan", "DispatchOpenRow", "DispatchEmpty", "DispatchForm", "DispatchFilled",
        "DispatchSubmit", "DispatchScan", "DispatchFinish", "CheckHomepage_Template",
        "NavReturn", "AtHomepage_Template",
    ]
    report = tmp_path / "visit.json"
    folder = tmp_path / "visit-frames"
    folder.mkdir()
    frames = [f"{i:03d}-{name}.png" for i, name in enumerate(trace, 1)]
    record = dict(entry="WorkAuto", status="succeeded", nodes=trace, frames=frames)
    report.write_text(json.dumps(record), encoding="utf-8")
    for name in frames:
        (folder / name).touch()
    observed, images = replay_frames(report)
    assert observed == trace
    assert [image.name for image in images] == [
        frames[i-1] for i in [5, 7, 8, 11, 13, 15, 17, 19, 21, 23, 25, 29]
    ]
    # 即使同一按钮的点击帧存在，不能用它填补编队判据的缺失。
    frames.remove("023-DispatchFilled.png")
    report.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="未收录"):
        replay_frames(report)
    record["frame_warning"] = "missing"
    report.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="缺帧"):
        replay_frames(report)


@pytest.mark.parametrize(("after_click", "receipt", "notice"), [
    ([], False, "未确认奖励弹窗"),
    (["QuestCloseReward"], False, "未确认收尾"),
    (["QuestCloseReward", "WorkAutoAfterReceipt"], False, "未确认收尾"),
    (["QuestCloseReward", "WorkAutoAfterReceipt", "WorkDispatch", "DispatchScan", "DispatchSubmit"],
     True, "未确认最终在岗数量"),
    (["QuestCloseReward", "WorkAutoAfterReceipt", "WorkDispatch", "DispatchScan", "DispatchShortfall"],
     True, "未达到目标"),
])
def test_skip_work_keeps_claim_receipt_and_advances_once(runner, tmp_path, after_click, receipt, notice):
    path = tmp_path / "partial-work.json"
    entries = [step["entry"] for step in replay.load_plan("扩展日常")]
    index = entries.index("WorkAuto")
    steps = [result(name) for name in entries]
    trace = ["WorkAuto", "TaskStartHome", "CheckHomepage_Template", "AtHomepage_Template", "WorkAutoOpen",
             "WorkAutoInspect", "WorkAutoClaim", *after_click]
    if trace[-1] != "DispatchShortfall":
        trace.extend(["", "FlowRetryFirst", "", "FlowRetrySecond", "", "FlowTransitionFailed"])
    steps[index] = result("WorkAuto", code=1, status="failed", nodes=trace)
    runner.side_effect = steps
    assert replay.main(["扩展日常", "--execute", "--address", "offline", "--report", str(path)]) == 1
    report = json.loads(path.read_text("utf-8"))
    assert report["status"] == "partial" and report["skipped"] == ["WorkAuto"]
    work = report["steps"][index]
    assert work["status"] == "skipped" and work["rewards"]["confirmed"] == (["打工产出"] if receipt else [])
    assert any(notice in note for note in work["rewards"]["observations"])
    assert report["steps"][-1]["status"] == "succeeded"
    assert [call.args[0][7] for call in runner.call_args_list] == entries


def test_work_accepts_safe_entrance_retries_but_never_repeats_receipts(runner):
    before = ["WorkAuto", "TaskStartHome", "CheckHomepage_Template", "AtHomepage_Template", "WorkAutoOpen"]
    claim = ["WorkAutoInspect", "WorkAutoClaim"]
    after = ["QuestCloseReward", "WorkAutoAfterReceipt", "WorkBoardCleared", "DispatchFinish",
             "CheckHomepage_Template", "NavReturn", "AtHomepage_Template"]

    def outcome(between, pending=()):
        runner.side_effect = [result("WorkAuto", nodes=before + between + claim + list(pending) + after)]
        return replay.run_step({"entry": "WorkAuto", "override": {}}, "offline")["status"]

    retry = ["", "FlowRetryFirst", "FlowReenterFirst"]
    assert outcome(retry) == "succeeded"
    assert replay.reward_summary("WorkAuto", before + retry + claim + after)["confirmed"] == ["打工产出"]
    assert outcome(retry + ["", "FlowRetrySecond", "FlowReenterSecond"]) == "succeeded"
    assert outcome(["", "FlowRetryFirst"], ["", "FlowRetryFirst"]) == "succeeded"
    for abnormal in (retry * 2, ["FlowReenterFirst"], ["FlowRetrySecond"], ["NavReturn"], ["WorkAutoClaim"]):
        assert outcome(abnormal) == "failed"
    assert outcome([], retry) == "failed"


@pytest.mark.parametrize("node,patch", [
    ("CheckHomepage_Mail", {"next": ["GetMailReward"]}),
    ("CheckHomepage_Mail", {"on_error": ["GetMailReward"]}),
    ("DailyMarketUnchecked", {"next": ["DailyMarketBuyFreeClick"]}),
    ("IntoGacha", {"next": ["ClickFreeGacha"]}),
    ("GachaInspect", {"enabled": False}),
    ("CheckMail", {"next": ["GetMailReward"]}),
    ("MailInspect", {"post_wait_freezes": 100}),
    ("IntoSausageEnergy", {"next": ["RollSausageEnergy"]}),
    ("DailyMarketPick", {"next": ["MarketPanelVerify"]}),
    ("MarketPanelReady", {"action": {"type": "DoNothing"}}),
    ("DailyMarketPick", {"anchor": {**DAILY_MARKET_ANCHORS, "EventMarketDirectPay": "EventMarketPay"}}),
    ("MarketPanelVerify", {"on_error": ["[Anchor]MarketShelf"]}),
    ("MarketCancelUnconfirmed", {"next": ["[Anchor]MarketAfterCancel"]}),
    ("MarketRewardClose", {"next": ["DailyMarketBuyFreeClick"]}),
    ("PassTab", {"next": ["PassLowerClaim"]}),
    ("QuestDailyInspect", {"on_error": ["QuestDailyClaim"]}),
    ("GuildOpenPool", {"next": ["GuildPoolReview"]}),
    ("GuildEscapeLoaded", {"on_error": ["GuildEscapeSubmit"]}),
])
def test_reject_redirect_or_disabled_wait(monkeypatch, node, patch):
    original = replay.read_json

    def altered(path):
        data = original(path)
        if node in data:
            data[node].update(patch)
        return data

    monkeypatch.setattr(replay, "read_json", altered)
    with pytest.raises(ValueError, match="稳态|捐赠面板"):
        replay.load_plan("扩展日常")


def test_event_login_counts_only_the_receipt_immediately_after_each_page():
    summary = replay.reward_summary("Startup", [
        "Startup", "EventLoginReward", "RewardPopupClose_Event", "EventLoginReward",
        "DailyLoginReward", "RewardPopupClose_Daily", "DailyLoginRewardClose",
        "EventLoginReward", "RewardPopupClose_Event", "Main",
    ])
    assert summary["confirmed"].count("限时登录奖励") == 2
    assert summary["confirmed"].count("每日签到") == 1
    assert not replay.reward_summary("Startup", ["Startup", "EventLoginReward", "Main"])["confirmed"]

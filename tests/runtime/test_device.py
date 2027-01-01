"""开发 CLI 的设备选择、失败退出与回放报告。全程使用内存对象，不枚举真实设备。"""

from __future__ import annotations

import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock, call

import numpy as np
import pytest

from tools import device, node_reports


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("单元测试不允许连接或发现设备")

    monkeypatch.setattr(device.Toolkit, "find_adb_devices", unexpected)
    monkeypatch.setattr(device, "connect", unexpected)


def command(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["device.py", *args])
    return device.main()


def test_multiple_matches_require_address_and_do_not_fall_back_to_first(monkeypatch):
    first = SimpleNamespace(name="XXL 1", address="addr1")
    second = SimpleNamespace(name="xxl 2", address="addr2")
    other = SimpleNamespace(name="Other", address="other")
    monkeypatch.setattr(device.Toolkit, "find_adb_devices", lambda: [first, second, other])
    with pytest.raises(SystemExit, match=r"--address.*addr1.*addr2"):
        device.pick_device(name_filter="XXL")
    with pytest.raises(SystemExit, match="未找到地址"):
        device.pick_device("missing", name_filter="XXL")
    with pytest.raises(SystemExit, match="没有名字"):
        device.pick_device(name_filter="missing")
    assert device.pick_device(name_filter="XXL 2") is second
    assert device.pick_device("other", name_filter="XXL") is other
    monkeypatch.setattr(device.Toolkit, "find_adb_devices", lambda: [])
    with pytest.raises(SystemExit, match="未发现"):
        device.pick_device()


@pytest.fixture
def controller(monkeypatch):
    controller = Mock()
    capture = controller.post_screencap.return_value.wait.return_value
    capture.succeeded = True
    capture.get.return_value = np.zeros((1280, 720, 3), dtype=np.uint8)
    monkeypatch.setattr(device, "connect", lambda *args: (controller, "offline"))
    return controller


def test_failed_screenshot_never_reads_cached_frame(monkeypatch, controller):
    capture = controller.post_screencap.return_value.wait.return_value
    capture.succeeded = False
    with pytest.raises(SystemExit, match="缓存帧"):
        command(monkeypatch, "click", "360", "690")
    capture.get.assert_not_called()
    controller.post_click.assert_not_called()


@pytest.mark.parametrize("frame", [None, np.empty((0, 720, 3))])
def test_empty_screenshot_is_rejected(controller, frame):
    controller.post_screencap.return_value.wait.return_value.get.return_value = frame
    with pytest.raises(SystemExit, match="空帧"):
        device.capture(controller)


@pytest.mark.parametrize("args, method, values", [
    (("click", "12", "33"), "post_click", (12, 33)),
    (("swipe", "12", "33", "40", "50", "--duration", "400"), "post_swipe", (12, 33, 40, 50, 400)),
    (("key", "4"), "post_click_key", (4,)),
])
def test_inputs_require_baseline_and_propagate_failure(monkeypatch, controller, capsys, args, method, values):
    action = getattr(controller, method)
    capture = controller.post_screencap.return_value.wait.return_value
    valid = capture.get.return_value
    capture.get.return_value = np.zeros((720, 1280, 3), dtype=np.uint8)
    with pytest.raises(SystemExit, match="横屏"):
        command(monkeypatch, *args)
    action.assert_not_called()
    capture.get.return_value = valid
    for success in (False, True):
        action.return_value.wait.return_value.succeeded = success
        assert command(monkeypatch, *args) == (0 if success else 1)
        assert json.loads(capsys.readouterr().out)["succeeded"] is success
        action.assert_called_with(*values)
    assert action.call_count == 2


def node(name, *, click=False, success=True):
    return SimpleNamespace(
        name=name, completed=bool(name),
        recognition=SimpleNamespace(hit=True, algorithm="And"),
        action=SimpleNamespace(action="Click" if click else "DoNothing", success=success),
    )


def test_session_counts_results_separately_from_cards_and_submissions():
    names = ["SessionXPVoucher", "SessionXPGotOne", "SessionXPPlay",
             "SessionRound1", "SessionRound2", "SessionRound3", "SessionCloseGame", "SessionXPVoucher"]
    log = [node(k, click=True) for k in names] + [node("SessionXPComplete")]
    assert node_reports.session_summary("SessionXP", log) == {
        "exchange_clicks": 2, "exchanges_confirmed": 1, "game_results": 1, "middle_cards": 3,
        "idle_results": 0, "direct_confirmations": 0, "stop_reason": "full",
    }
    direct = node_reports.session_summary("SessionDaily", [
        node("SessionAccelerate", click=True), node("SessionCloseGame", click=True),
        node("SessionClaimResult", click=True, success=False),
    ])
    assert direct["middle_cards"] == direct["idle_results"] == 0
    assert direct["direct_confirmations"] == direct["game_results"] == 1
    final = node_reports.session_summary("SessionXP", [
        node("SessionRound3", click=True), node("SessionDirectUnlock"), node("SessionXPComplete"),
    ])
    assert final["game_results"] == 1 and final["stop_reason"] == "full"
    assert not node_reports.session_summary("SessionXP", [node("SessionXPComplete")])["game_results"]
    assert node_reports.session_summary("DailyMarket", log) is None


def test_month_pass_requires_matching_receipt_and_same_slot_after():
    assert node_reports.month_pass_summary([node("PassBothDone")]) == {
        "clicked": [], "receipts": [], "verified": []}
    log = [node("PassUpperClaim", click=True), node("PassReceipt", click=True),
           node("PassReceipt", click=True), node("PassLowerAfter")]
    assert node_reports.month_pass_summary(log) == {
        "clicked": ["upper"], "receipts": ["upper"], "verified": []}
    log += [node("PassUpperAfter"), node("PassLowerClaim", click=True),
            node("PassReceipt", click=True, success=False), node("PassLowerAfter")]
    assert node_reports.month_pass_summary(log) == {
        "clicked": ["upper", "lower"], "receipts": ["upper"], "verified": ["upper"]}
    log += [node("PassReceipt", click=True), node("PassLowerAfter")]
    assert node_reports.month_pass_summary(log)["verified"] == ["upper", "lower"]


def test_room_report_distinguishes_visits_choices_and_commits():
    def target(name, number):
        result = node("SessionPlan" + name, click=True)
        result.recognition.best_result = SimpleNamespace(detail={"room": number})
        return result
    log = [node("SessionPlanList"), node("SessionRosterScan"), target("Release", 2),
           node("SessionPlanConfirmRelease", click=True), node("SessionPlanSubmit", click=True),
           target("Probe", 1), node("SessionPlanFull"), target("Probe", 2)]
    s = node_reports.session_summary("SessionDaily", log + [node("SessionPlanDraw")])
    assert s["probed_rooms"] == [1, 2] and s["chosen_room"] == 2
    assert s["release_requests"] == [2] and s["roster_pages"] == 1
    assert s["config_confirmations"] == s["release_confirmations"] == 1
    assert node_reports.session_summary("SessionDaily", log + [target("Use", 1)])["chosen_room"] == 1
    s = node_reports.session_summary("SessionXP", log + [node("SessionPlanAllFull")])
    assert s["chosen_room"] is None and s["stop_reason"] == "full"


def test_retries_report_last_business_node_and_confirmed_reentries():
    log = [node("SessionRound3", click=True), node(""), node("FlowRetryFirst"),
           node("FlowReenterFirst", click=True), node(""), node("FlowRetrySecond")]
    report = node_reports.transition_summary("SessionXP", log)
    assert report == {"retry_after": ["SessionRound3"] * 2, "repeat_clicks": 1, "failed_after": None}
    log.extend([node("FlowReenterSecond", click=True, success=False), node("FlowTransitionFailed")])
    assert node_reports.transition_summary("SessionXP", log) == {**report, "failed_after": "SessionRound3"}
    assert node_reports.transition_summary("SessionXP", [node("SessionXPComplete")]) is None


@pytest.mark.parametrize("locked", sorted(node_reports.MATERIAL_LOCKS))
def test_locked_material_is_reported_only_on_a_completed_match(locked):
    entry = "BattleGymPreview" if locked.startswith("BattleGym") else "BattleWorkshopPreview"
    resource = SimpleNamespace(get_node_data=lambda name: {"focus": {"Node.Action.Starting": {"content": name}}})
    seen = node(locked)
    assert node_reports.battle_summary(entry, [seen]) == {
        "start_clicks": 0, "three_star_results": 0, "no_visible_target": False, "skip_reason": "material_locked",
    }
    assert node_reports.skip_notices(resource, [seen, seen]) == [locked]
    broken = node(locked)
    broken.completed = False
    assert not node_reports.skip_notices(resource, [broken])
    assert "skip_reason" not in node_reports.battle_summary(entry, [broken])
    broken.completed = True
    broken.recognition.hit = False
    assert not node_reports.skip_notices(resource, [broken])
    broken.recognition.hit = True
    broken.recognition.algorithm = "DirectHit"
    assert not node_reports.skip_notices(resource, [broken])
    assert "skip_reason" not in node_reports.battle_summary(entry, [broken])


def test_paid_gacha_notice_does_not_fire_when_closing_the_result():
    resource = SimpleNamespace(get_node_data=lambda name: {"focus": {"Node.Action.Starting": {"content": "今日已抽取"}}})
    assert node_reports.skip_notices(resource, [node("GachaTicketOnly")]) == ["今日已抽取"]
    assert not node_reports.skip_notices(resource, [node("CloseGachaResult"), node("GachaDrawConfirmed")])


def test_cli_renders_chinese_notice_for_localized_focus_only_on_confirmed_skip():
    resource = SimpleNamespace(get_node_data=lambda _: {
        "focus": {"Node.Action.Starting": {"content": "$focus.GachaTicketOnly"}}})
    messages = node_reports.skip_notices(resource, [node("GachaTicketOnly"), node("GachaTicketOnly")])
    assert messages == ["今日已抽取。常驻单抽需要用券，已跳过。"]
    assert node_reports.skip_notices(resource, [node("GachaDrawConfirmed")]) == []


def test_sweep_results_are_not_three_star_or_normal_battle_counts():
    log = [node("SweepOpen", click=True), node("SweepConfirm"), node("SweepComplete", click=True)]
    assert node_reports.sweep_summary(log) is None
    log += [node("SweepConfirm", click=True), node("MaterialSweepComplete", click=True),
            node("SweepComplete", click=True), node("SweepComplete", click=True),
            node("SweepConfirm", click=True, success=False), node("SweepConfirm", click=True)]
    assert node_reports.sweep_summary(log) == {"confirm_clicks": 2, "results": 1}
    assert node_reports.battle_summary("SweepFarmSelected", log) == {
        "start_clicks": 0, "three_star_results": 0, "no_visible_target": False,
    }
    assert node_reports.battle_summary("BattleGymPreview", [node("BattleMaterialLow")])["skip_reason"] == (
        "insufficient_material_resources"
    )
    assert node_reports.battle_summary("SweepFarmSelected", [node("BattleEnergyLow")])["skip_reason"] == (
        "insufficient_energy"
    )


@pytest.mark.parametrize("confirm,receipt,count", [
    ("SweepConfirm", "SweepComplete", 12),
    ("EventFarmConfirm", "EventFarmComplete", 7),
    ("EventFarmLastPass", "EventFarmComplete", 2),
    ("StoryHardConfirm", "MaterialSweepComplete", 3),
    ("MaterialWorkshopConfirm", "MaterialSweepComplete", 2),
    ("MaterialGymConfirm", "MaterialSweepComplete", 3),
])
def test_batch_report_counts_each_verified_receipt_only_once(confirm, receipt, count):
    initial = node("BatchSelect")
    initial.recognition.best_result = SimpleNamespace(
        detail={"selected": 1, "target": count, "route": "BatchMax"})
    ready = node("BatchAdjust")
    ready.recognition.best_result = SimpleNamespace(
        detail=json.dumps({"selected": count, "target": count, "route": "BatchReady"}))
    preview = [initial, ready, node("BatchReady")]
    submit = node(confirm, click=True)
    result = node(receipt, click=True)
    assert node_reports.sweep_summary([*preview, node("SweepCancel", click=True)]) is None
    assert node_reports.sweep_summary([*preview, node(confirm, click=True, success=False)]) is None
    pending = {"confirm_clicks": 1, "results": 0, "batches": [count],
               "submitted_runs": count, "completed_runs": 0}
    assert node_reports.sweep_summary([*preview, submit, node(receipt, click=True, success=False)]) == pending
    assert node_reports.sweep_summary([*preview, submit, node(receipt + "Again", click=True)]) == pending
    assert node_reports.sweep_summary([*preview, submit, result, node(receipt + "Again", click=True), result]) == {
        **pending, "results": 1, "completed_runs": count,
    }
    assert node_reports.sweep_summary([initial, submit, result]) == {"confirm_clicks": 1, "results": 1}


@pytest.mark.parametrize("place", ["Row", "Start"])
@pytest.mark.parametrize("suffix,reason", [
    ("BothLow", "insufficient_energy_and_attempts"),
    ("NoAttempts", "attempts_exhausted"),
    ("NoEnergy", "insufficient_energy"),
])
def test_red_costs_report_the_verified_cause_once(place, suffix, reason):
    stop = node("BattleMaterial" + place + suffix)
    nodes = [node("BattleMaterialLow"), stop]
    report = node_reports.battle_summary("BattleGymPreview", nodes)
    assert report["skip_reason"] == reason and report["start_clicks"] == 0
    data = json.loads((device.PROJECT_ROOT / "assets/resource/base/pipeline/battle/shortage.json").read_text("utf8"))
    resource = SimpleNamespace(get_node_data=data.get)
    messages = node_reports.skip_notices(resource, [stop, stop])
    assert len(messages) == 1
    assert ("挑战次数" in messages[0]) == (suffix != "NoEnergy")
    assert ("体力" in messages[0]) == (suffix != "NoAttempts")
    stop.completed = False
    assert node_reports.skip_notices(resource, [stop]) == []


@pytest.mark.evidence
def test_recorded_routes_count_starts_and_first_confirmation_only():
    path = device.PROJECT_ROOT / "DevDocs/evidence/navigation-20261226/runs.json"
    recorded = json.loads(path.read_text(encoding="utf-8"))
    for key, clicks, skipped in (
        ("27-event-result", 1, False),
        ("38-main-story", 0, True),
        ("39-event-run", 1, False),
        ("40-event-story", 0, True),
        ("42-two-stages", 2, False),
    ):
        record = recorded[key]
        nodes = [node(name, click=name.startswith(("StartBattle", "BattleSingleStart"))) for name in record["nodes"]]
        summary = node_reports.battle_summary(record["entry"], nodes)
        assert summary["start_clicks"] == summary["three_star_results"] == clicks
        assert summary["no_visible_target"] is skipped
        assert summary.get("skip_reason") == ("no_visible_new" if skipped else None)
    assert node_reports.battle_summary("DailyMarket", []) is None


@pytest.mark.parametrize(("name", "reason"), [
    ("TrialClimbUnavailable", "trial_region_unavailable"),
    ("TrialClimbNoTarget", "no_visible_new"),
    ("BattleTrialForestPreview", "partial_team_preview"),
])
def test_trial_skip_requires_visible_confirmation(name, reason):
    resource = SimpleNamespace(get_node_data=lambda key: {"focus": {"Node.Action.Starting": {"content": f"$focus.{key}"}}})
    seen = node(name)
    assert node_reports.battle_summary("BattleTrialClimb", [seen]) == {
        "start_clicks": 0, "three_star_results": 0, "no_visible_target": name == "TrialClimbNoTarget",
        "skip_reason": reason,
    }
    message, = node_reports.skip_notices(resource, [seen, seen])
    assert message and not message.startswith("$")
    seen.recognition.hit = False
    assert not node_reports.skip_notices(resource, [seen])
    assert "skip_reason" not in node_reports.battle_summary("BattleTrialClimb", [seen])


def test_trial_result_requires_its_own_three_stars():
    nodes = [node("BattleTrialClimbStart", click=True), node("BattleTrialStars"),
             node("BattleTrialClimbStart", click=True), node("BattleSingleFinish")]
    assert node_reports.battle_summary("BattleTrialClimb", nodes) == {
        "start_clicks": 2, "three_star_results": 1, "no_visible_target": False,
    }
    nodes.append(node("BattleZeroStars"))
    assert node_reports.battle_summary("BattleTrialClimb", nodes) == {
        "start_clicks": 2, "three_star_results": 1, "no_visible_target": False,
        "skip_reason": "defeat", "last_stars": 0,
    }
    assert node_reports.battle_summary("BattleInspectResult", [node("BattleThreeStars")])["last_stars"] == 3
    for name, stars in node_reports.BATTLE_STOPS.items():
        summary = node_reports.battle_summary("BattleTrialResult", [node(name)])
        assert summary["last_stars"] == stars and not summary["three_star_results"]
        assert summary["skip_reason"] == ("below_three_stars" if stars else "defeat")


def test_only_successful_clicks_and_matched_result_nodes_count():
    missed = node("BattleMaterialThreeStars")
    missed.recognition.hit = False
    overridden = node("BattleMaterialThreeStars")
    overridden.recognition.algorithm = "DirectHit"
    nodes = [
        node("BattleSingleFinish"), node("BattleGymStart", click=True, success=False),
        node("BattleGymStart"), node("BattleGymStart", click=True), missed, overridden,
        node("BattleMainThreeStars"), node("BattleMaterialThreeStars"), node("BattleMaterialThreeStars"),
        node("BattleGymStart", click=True),
    ]
    assert node_reports.battle_summary("BattleGymPreview", nodes) == {
        "start_clicks": 2, "three_star_results": 1, "no_visible_target": False,
    }
    skipped = node_reports.battle_summary("BattleTrial", [node("BattleTrialCompleted")])
    assert skipped["skip_reason"] == "already_three_stars"
    assert skipped["three_star_results"] == 0


@pytest.fixture
def runtime(monkeypatch, controller):
    tasker = Mock()
    job = tasker.post_task.return_value
    job.done = job.succeeded = True
    job.status.cancelled = False
    job.get.return_value = SimpleNamespace(nodes=[node("BattleWorkshopStart", click=True)])
    monkeypatch.setattr(device, "make_tasker", lambda *args: (controller, tasker, "offline", []))
    # 只替换被测模块的时钟，让轮询和停止等待均不占用真实时间。
    clock = SimpleNamespace(now=0.0)
    clock.monotonic = lambda: clock.now
    clock.sleep = lambda dt: setattr(clock, "now", clock.now + dt)
    monkeypatch.setattr(device, "time", clock)
    return tasker, job


def test_frames_preserve_node_numbers_without_sending_inputs(monkeypatch, runtime, controller, tmp_path, capsys):
    _, job = runtime
    directory = tmp_path / "frames"
    mode = Mock(return_value=True)
    limit = Mock(return_value=True)
    monkeypatch.setattr(device.Tasker, "set_reco_image_raw", mode)
    monkeypatch.setattr(device.Tasker, "set_reco_image_cache_limit", limit)
    missed, empty, match = node("Miss"), node("NoFrame"), node("A/../B")
    missed.recognition.hit = False
    empty.recognition.raw_image = None
    empty.recognition.algorithm = "DirectHit"
    match.recognition.raw_image = np.array([[[3, 5, 7]]], dtype=np.uint8)
    job.get.return_value.nodes = [node(""), missed, empty, match]
    assert command(monkeypatch, "run", "Startup", "--frames", str(directory)) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["frames"] == ["004-A_.._B.png"]
    assert "frame_warning" not in report
    from PIL import Image
    with Image.open(directory / report["frames"][0]) as image:
        assert image.getpixel((0, 0)) == (7, 5, 3)
    assert mode.call_args_list == [call(True), call(False)]
    assert limit.call_args_list == [call(device.RecognitionFrames.CACHE_COUNT), call(4096)]
    controller.post_screencap.assert_not_called()
    controller.post_click.assert_not_called()
    with pytest.raises(FileExistsError):
        command(monkeypatch, "run", "Startup", "--frames", str(directory))


def test_frames_disabled_by_default_and_mode_restored_on_error(monkeypatch, tmp_path, runtime):
    tasker, _ = runtime
    mode = Mock(return_value=True)
    limit = Mock(return_value=True)
    monkeypatch.setattr(device.Tasker, "set_reco_image_raw", mode)
    monkeypatch.setattr(device.Tasker, "set_reco_image_cache_limit", limit)
    assert command(monkeypatch, "run", "Startup") == 0
    mode.assert_not_called()
    limit.assert_not_called()
    tasker.add_context_sink.assert_called_once()
    monitor = tasker.add_context_sink.call_args.args[0]
    assert type(monitor) is device.WaitEvents
    tasker.remove_context_sink.assert_called_once_with(tasker.add_context_sink.return_value)
    tasker.post_task.side_effect = RuntimeError("test")
    with pytest.raises(RuntimeError, match="test"):
        command(monkeypatch, "run", "Startup", "--frames", str(tmp_path / "frames"))
    assert mode.call_args_list == [call(True), call(False)]
    assert limit.call_args_list == [call(device.RecognitionFrames.CACHE_COUNT), call(4096)]


@pytest.mark.parametrize("completed", [False, True])
def test_run_status_and_partial_battle_report(monkeypatch, runtime, capsys, completed):
    tasker, job = runtime
    job.succeeded = completed
    if completed:
        job.get.return_value.nodes.extend([node("BattleMaterialResult"), node("BattleMaterialThreeStars")])
    code = command(monkeypatch, "run", "BattleWorkshopPreview")
    result = json.loads(capsys.readouterr().out)
    assert code == (0 if completed else 1)
    assert result["status"] == ("succeeded" if completed else "failed")
    assert result["battle"] == {
        "start_clicks": 1, "three_star_results": int(completed), "no_visible_target": False,
    }
    assert result["nodes"][0] == "BattleWorkshopStart"
    tasker.post_stop.assert_not_called()


@pytest.mark.parametrize("confirmed", [False, True])
def test_timeout_requests_stop_once_and_does_not_turn_into_success(monkeypatch, runtime, controller, capsys, confirmed):
    tasker, job = runtime
    job.done = False

    def request_stop():
        job.done = confirmed
        return SimpleNamespace(done=confirmed, succeeded=confirmed)

    tasker.post_stop.side_effect = request_stop
    save = Mock()
    monkeypatch.setattr(device, "save_image", save)
    code = command(monkeypatch, "run", "BattleWorkshopPreview", "--timeout", "1", "--save", "unused.png")
    result = json.loads(capsys.readouterr().out)
    tasker.post_stop.assert_called_once_with()
    job.wait.assert_not_called()
    assert code == 1 and result["status"] == "timeout" and result["stop_confirmed"] is confirmed
    if confirmed:
        assert result["battle"]["start_clicks"] == 1
        save.assert_called_once()
    else:
        assert result["elapsed"] >= 1 + device.STOP_GRACE_SECONDS
        assert "battle" not in result
        job.get.assert_not_called()
        controller.post_screencap.assert_not_called()
        save.assert_not_called()


def test_invalid_timeout_never_connects(monkeypatch):
    with pytest.raises(SystemExit) as error:
        command(monkeypatch, "run", "BattleTrial", "--timeout", "0")
    assert error.value.code == 2


def test_story_report_counts_only_successful_starts_after_potion_and_distinguishes_zero():
    entry = "CheckIsBattle_Auto_Event_Story"
    pending = [node("StoryPotionConfirm", click=True), node("StoryPotionConfirm", click=True, success=False),
               node("StoryPotionConfirm"), node("StoryPotionDismiss", click=True),
               node("StartBattle_Auto_Event_Story", click=True, success=False), node("StartBattle_Auto_Event_Story")]
    report = node_reports.battle_summary(entry, pending)
    assert report["potion_confirm_clicks"] == 1 and not report["potion_verified"]
    resumed = [*pending, node("StartBattle_Auto_Event_Story", click=True), node("StoryBattleSkipConfirm", click=True),
               node("BattleEventThreeStars"), node("AdventureEventZero")]
    report = node_reports.battle_summary(entry, resumed)
    assert report["potion_verified"] == report["story_skip_confirm_clicks"] == 1
    assert report["start_clicks"] == report["three_star_results"] == 1
    assert report["skip_reason"] == "event_normal_stages_complete" and not report["no_visible_target"]
    repeated = node_reports.battle_summary(entry, [*resumed[:-1], node("StartBattle_Auto_Event_Story", click=True)])
    assert repeated["start_clicks"] == 2 and repeated["potion_verified"] == 1


def test_frame_sink_failure_prevents_task_and_resets_options(monkeypatch, runtime, tmp_path):
    tasker, _ = runtime
    tasker.add_context_sink.return_value = None
    mode = Mock(return_value=True)
    limit = Mock(return_value=True)
    monkeypatch.setattr(device.Tasker, "set_reco_image_raw", mode)
    monkeypatch.setattr(device.Tasker, "set_reco_image_cache_limit", limit)
    with pytest.raises(SystemExit, match="注册识别帧监听失败"):
        command(monkeypatch, "run", "Startup", "--frames", str(tmp_path / "frames"))
    tasker.post_task.assert_not_called()
    assert mode.call_args_list == [call(True), call(False)]
    assert limit.call_args_list == [call(device.RecognitionFrames.CACHE_COUNT), call(4096)]


def test_failed_frame_write_never_repeats_action(monkeypatch, runtime, controller, tmp_path, capsys):
    tasker, job = runtime
    matched = node("StartBattle_Daily_Event_Battle", click=True)
    matched.recognition.raw_image = np.ones((2, 2, 3), dtype=np.uint8)
    job.get.return_value.nodes = [matched]
    monkeypatch.setattr(device, "save_image", Mock(side_effect=OSError("disk")))
    monkeypatch.setattr(device.Tasker, "set_reco_image_raw", Mock(return_value=True))
    monkeypatch.setattr(device.Tasker, "set_reco_image_cache_limit", Mock(return_value=True))
    assert command(monkeypatch, "run", matched.name, "--frames", str(tmp_path / "frames")) == 0
    report = json.loads(capsys.readouterr().out)
    assert "OSError" in report["frame_warning"] and report["frames"] == []
    assert report["battle"]["start_clicks"] == 1
    tasker.post_task.assert_called_once()
    tasker.remove_context_sink.assert_called_once()
    controller.post_click.assert_not_called()
    controller.post_screencap.assert_not_called()


def test_wait_report_links_nested_observations_without_duplicates(tmp_path):
    sink = device.RecognitionFrames(tmp_path)
    event = device.NotificationType
    action = SimpleNamespace(action_id=81, name="GachaInspect")
    wait = SimpleNamespace(name="", phase="custom", parent={"kind": "action", "id": 81},
                           roi=(235, 889, 116, 68), param={"time": 1800},
                           elapsed=1912, reco_ids=[6, 7, 8])
    sink.on_node_action(None, event.Starting, action)
    sink.on_node_wait_freezes(None, event.Starting, wait)
    sink.on_node_wait_freezes(None, event.Succeeded, wait)
    sink.on_node_action(None, event.Succeeded, action)
    assert not sink._actions
    wait.name, wait.phase, wait.parent = "NavReturn", "post", None
    sink.on_node_wait_freezes(None, event.Failed, wait)
    common = dict(roi=[235, 889, 116, 68], time_ms=1800, elapsed_ms=1912, samples=3)
    assert sink.waits == [dict(common, node="GachaInspect", phase="custom", ok=True),
                          dict(common, node="NavReturn", phase="post", ok=False)]


def test_wait_only_listener_is_released_without_turning_on_screenshot_cache(monkeypatch):
    cache = Mock(side_effect=AssertionError("计时不应打开原图缓存"))
    monkeypatch.setattr(device.Tasker, "set_reco_image_raw", cache)
    tasker = Mock()
    tasker.add_context_sink.return_value = 7
    with pytest.raises(RuntimeError, match="回放被中断"):
        with device.WaitEvents().monitor(tasker) as observed:
            observed.on_node_action(None, device.NotificationType.Starting,
                                    SimpleNamespace(action_id=18, name="MailInspect"))
            raise RuntimeError("回放被中断")
    tasker.remove_context_sink.assert_called_once_with(7)
    assert not observed._actions and not observed.waits
    cache.assert_not_called()

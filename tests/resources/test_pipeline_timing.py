"""回放时间按顶层节点分桶。等待属于所在步骤，不能把两列再相加。"""

from types import SimpleNamespace as Obj

from maa.event_sink import NotificationType as Event

from tools import device, node_reports
from tools.pipeline_timing import Interval, NodeTimes, task_phase


def test_battle_profile_accounts_for_every_interval_once_and_preserves_partial_results():
    names = ["BattleWorkshopPreview", "BattleWorkshopStart", "BattleMaterialResult",
             "BattleMaterialThreeStars", "FarmReserve", "BattleWorkshopReady", "FlowRetryFirst"]
    nodes = [Obj(node_id=i, name=name) for i, name in enumerate(names, 1)]
    profile = NodeTimes()
    profile.records = [Interval(i, names[max(i-2, 0)], i * 1_000_000, "completed") for i in range(1, 8)]
    profile.records.append(Interval(8, "FlowRetryFirst", 8_000_000, "timeout"))
    waits = [dict(node="Gate", phase="post", elapsed_ms=2, ok=True),
             dict(node="Gate", phase="post", elapsed_ms=4, ok=False)]
    result = profile.report(nodes, waits, "failed", battle=True,
                            starts=node_reports.BATTLE_STARTS, stops=node_reports.BATTLE_STOPS)
    assert result["status"] == "failed" and result["last_completed"] == "FlowRetryFirst"
    assert result["node_time_ms"] == sum(result["phases_ms"].values()) == 36
    assert result["phases_ms"] == dict(preparation=7, launch=2, battle_to_result=3,
                                        result=4, next_stage=5, recovery=15)
    assert result["wait_ms"] == 6 and result["failed_waits"] == 1
    assert result["repeated_waits"] == [dict(node="Gate", phase="post", count=2, ms=6)]
    assert [s["ms"] for s in result["slowest"]] == [8, 7, 6]
    assert result["slowest"][0]["source"] == "FlowRetryFirst" and not result["slowest"][0]["node"]


def test_subtasks_do_not_duplicate_parent_time_and_repeated_dialog_scans_are_separate():
    sink = device.WaitEvents()
    for event in (Event.Starting, Event.Succeeded):
        for parent in (0, 3):
            sink.on_node_pipeline_node(None, event, Obj(parent_task_id=parent, node_id=8+parent, name="A"))
        for ident in (11, 11, 12):
            detail = Obj(parent={"kind": "list", "id": ident}, task_id=2, name="GemDialog")
            sink.on_node_recognition(None, event, detail)
        sink.on_node_recognition_node(None, event, Obj(parent_task_id=2, name="GemDialog"))
    summary = sink.times.report([Obj(node_id=8, name="B")], [], "succeeded")
    assert summary["interval_count"] == 1 and summary["slowest"][0]["node"] == "B"
    assert summary["gem_checks"] == {"pipeline": 3, "nested": 1, "repeated_in_list": 1, "nested_after_guard": {}}


def test_nested_gem_check_must_match_task_list_and_calling_recognition():
    times = NodeTimes()
    parent = {"kind": "list", "id": 3}
    times.recognition(Obj(task_id=4, name="GemDialog", parent=parent))
    times.recognition(Obj(task_id=4, name="BatchSelect", reco_id=101, parent=parent))
    nested = Obj(parent_task_id=4, task_parent={"kind": "recognition", "id": 101})
    times.nested(nested)
    times.nested(Obj(parent_task_id=5, task_parent=nested.task_parent))
    times.nested(Obj(parent_task_id=4, task_parent={"kind": "recognition", "id": 102}))
    times.recognition(Obj(task_id=4, name="BatchSelect", reco_id=103, parent={"kind": "list", "id": 7}))
    times.nested(nested)
    assert times.gem_summary() == {"pipeline": 1, "nested": 4, "repeated_in_list": 0,
                                   "nested_after_guard": {"BatchSelect": 1}}


def test_cancelled_run_is_distinct_from_failure():
    job = Obj(done=True, succeeded=False, status=Obj(cancelled=True))
    assert device.wait_for_task(None, job, 1) == ("cancelled", None)


def test_daily_profile_separates_login_events_work_selection_and_payments():
    names = ["Startup", "TapToStart", "DailyLoginReward", "RewardPopupClose_Daily", "EventLoginReward",
             "RewardPopupClose_Event", "RecommendationBack", "Main"]
    nodes = [Obj(node_id=i, name=name) for i, name in enumerate(names, 1)]
    profile = NodeTimes(records=[Interval(n.node_id, "", 1_000_000, "completed") for n in nodes])
    report = profile.report(nodes, [], "succeeded")
    assert report["phases_ms"] == dict(login=2, login_daily=2, login_event=2, recommendation=1, navigation=1)
    for phase, name in {
        "work_list": "DispatchDown", "work_detail": "DispatchOpenRow", "work_picker": "DispatchPickMore",
        "work_submit": "DispatchSubmit", "work_quota": "WorkQuotaPage", "market_shelf": "WorkMarketPick",
        "market_refresh": "MarketRefreshCommit", "market_payment": "MarketPanelVerify",
        "gacha_animation": "GachaReveal", "energy_result": "SausageResultReturn", "passport": "PassPage",
        "room_plan": "SessionPlanProbe", "recovery": "GemDialogCancel", "pipeline": "UnknownNode",
    }.items():
        assert task_phase(name) == phase

"""只保留当轮打工列表。入口初始化和后继复核不依赖账号、OCR 或设备。"""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from custom.action.dispatch import DispatchRoute
from utils.game_day import server_day
from utils.session import finish_session, session_of


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "assets/resource/base/pipeline/daily"
NOW = datetime(2026, 12, 25, 21, tzinfo=timezone.utc)


def test_server_day_beijing_five_in_utc_and_local_time():
    assert server_day(NOW - timedelta(microseconds=1)) == "2026-12-25"
    assert server_day(NOW) == "2026-12-26"
    assert server_day(NOW.astimezone(timezone(timedelta(hours=8)))) == "2026-12-26"
    assert server_day(NOW + timedelta(hours=19)) == "2026-12-26"
    with pytest.raises(ValueError):
        server_day(NOW.replace(tzinfo=None))


def test_work_has_one_click_entry_and_no_profile_route():
    nodes = {k: n for file in ("daily_work", "work_auto", "work_dispatch")
             for k, n in json.loads((WORK / f"{file}.json").read_text(encoding="utf8")).items()
             if not k.startswith("$")}
    assert not {"WorkClaimRewards", "DispatchHome", "DispatchNickname", "DispatchIdentity"} & nodes.keys()
    assert all(n.get("recognition", {}).get("type") != "OCR" for n in nodes.values())
    assert nodes["WorkAutoOpen"]["recognition"]["param"]["all_of"] == ["AtHomepage_Template", "WorkHomePin"]
    assert nodes["WorkAutoAfterReceipt"]["next"] == ["WorkBoardCleared", "WorkDispatch"]
    assert nodes["WorkDispatch"]["recognition"]["param"]["all_of"] == ["WorkClaimDone"]
    assert nodes["WorkDispatch"]["max_hit"] == 1
    assert nodes["WorkDispatch"]["next"] == ["DispatchScan"]
    assert nodes["WorkDispatch"]["action"] == {"type": "Custom", "param": {"custom_action": "Work.Route"}}
    assert nodes["DispatchSubmit"]["next"] == nodes["WorkAutoSent"]["next"] == ["DispatchScan"]
    assert nodes["DispatchFinish"]["next"] == ["CheckHomepage_Template"]
    assert [key for key, node in nodes.items() if "CheckHomepage_Template" in node.get("next", ())] == ["DispatchFinish"]


@pytest.mark.parametrize(("limit", "quick"), [(1, False), (3, True), (5, False)])
def test_initialization_keeps_pending_receipts_and_isolates_tasks(limit, quick, monkeypatch):
    from utils.status import Status

    monkeypatch.setattr(Status, "_append", staticmethod(lambda _: None))
    data = {"WorkDispatch": {"attach": {"limit": limit}}, "WorkAuto": {"attach": {"quick": quick}}}
    # 回调只有两个选项，无控制器、昵称、图像或读盘接口。
    context = SimpleNamespace(get_node_data=data.__getitem__)
    action = DispatchRoute()

    def begin(task_id):
        args = SimpleNamespace(task_detail=SimpleNamespace(task_id=task_id), node_name="WorkDispatch")
        return action.run(context, args)

    try:
        assert begin(90001)
        state = session_of(90001).dispatch
        assert (state.limit, state.quick) == (limit, quick)
        assert not hasattr(state, "nickname") and not hasattr(state, "device")
        state.confirming = True
        assert not begin(90001)
        assert session_of(90001).dispatch is state and state.confirming
        assert begin(90002)
        other = session_of(90002).dispatch
        assert other is not state and not other.confirming and not other.board
        finish_session(90001)
        assert session_of(90001).dispatch is None and session_of(90002).dispatch is other
    finally:
        finish_session(90001)
        finish_session(90002)


@pytest.mark.parametrize("result,active,expected", [
    ("DispatchFinish", 5, "Active jobs 5/5 · Newly assigned 2"),
    ("DispatchShortfall", 4, "Active jobs 4/5 · Newly assigned 2. 1 more needed. No eligible jobs confirmed."),
])
def test_work_notice_uses_client_language_and_counts_only_confirmed_jobs(monkeypatch, result, active, expected):
    from work.dispatch import Dispatch

    monkeypatch.setenv("PI_CLIENT_LANGUAGE", "en-US")
    progress = Dispatch(5, lambda _: None)
    progress.board = tuple(SimpleNamespace(status="running") for _ in range(active))
    progress.sent = 2
    monkeypatch.setattr(Dispatch, "scan", lambda self, rows: result)
    patches = []
    context = SimpleNamespace(
        get_node_data=lambda _: {"attach": {"routes": [result]}},
        override_next=lambda _, nodes: nodes == [result],
        override_pipeline=lambda patch: patches.append(patch) is None,
    )
    task_id = 90003
    try:
        session_of(task_id).dispatch = progress
        args = SimpleNamespace(task_detail=SimpleNamespace(task_id=task_id), node_name="DispatchScan")
        assert DispatchRoute().run(context, args)
        assert patches == [{result: {"focus": {"Node.Action.Starting": {
            "content": expected, "display": ["log", "toast"],
        }}}}]
        assert (session_of(task_id).dispatch is None) == (result == "DispatchFinish")
    finally:
        finish_session(task_id)

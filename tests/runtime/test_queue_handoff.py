"""队列交接是一次只读复核。取消、超时、跨控制器或历史记录缺失时回到原路径。"""
from types import SimpleNamespace

import pytest

from tests import ROOT
from custom import lifecycle
from custom.lifecycle import HomeWait, NotificationType as Event, SessionExpiry
from custom.reco.queue import QueueHome, QueuePage
from utils import session


def task(num, **changes):
    fields = dict(task_id=num, entry="WorkAuto", hash="bundle", uuid="screen", reason="completed")
    return SimpleNamespace(**{**fields, **changes})


@pytest.fixture
def queue(monkeypatch):
    monkeypatch.setattr(session, "_SESSIONS", {})
    monkeypatch.setattr(lifecycle, "monotonic", lambda: 10.)
    monkeypatch.setattr("custom.reco.queue.monotonic", lambda: 10.1)
    detail = SimpleNamespace(name="Main", phase="post", parent={"kind": "node", "id": 8},
                             task_id=1, parent_task_id=0)
    HomeWait().on_node_wait_freezes(None, Event.Succeeded, detail)
    return SessionExpiry()


@pytest.mark.parametrize("change", ["hash", "uuid", "stale", "cancelled", "failed", "reason", "wait"])
def test_unproved_transition_does_not_skip_home(queue, monkeypatch, change):
    status = {"cancelled": Event.Cancelled, "failed": Event.Failed}.get(change, Event.Succeeded)
    if change == "wait":
        session.session_of(1).stable_home = None
    queue.on_tasker_task(None, status, task(1, reason="cancelled" if change == "reason" else "completed"))
    if change == "stale":
        monkeypatch.setattr(lifecycle, "monotonic", lambda: 11.)
    fields = {change: "other"} if change in ("hash", "uuid") else {}
    queue.on_tasker_task(None, Event.Starting, task(2, **fields))
    assert session.session_of(2).previous_home is None


@pytest.mark.parametrize("action", ["click", "swipe", "connect", "screencap"])
@pytest.mark.parametrize("when", ["before_end", "between", "after_start"])
def test_extra_controller_input_invalidates_handoff_but_keeps_business_state(queue, action, when):
    sink = lifecycle.QueueInput(queue)

    def input_at(stage):
        if stage == when:
            sink.on_controller_action(None, Event.Starting, SimpleNamespace(action=action))

    queue.on_tasker_task(None, Event.Starting, task(1))
    input_at("before_end")
    queue.on_tasker_task(None, Event.Succeeded, task(1))
    input_at("between")
    queue.on_tasker_task(None, Event.Starting, task(2))
    current = session.session_of(2)
    current.mark_failed("test")
    input_at("after_start")
    assert bool(current.previous_home) == (action == "screencap")
    assert current.is_failed("test")


@pytest.mark.parametrize("nodes,blocked,matched", [([8], False, True), ([8, 9], False, False),
                                                   ([], False, False), ([8], True, False)])
def test_home_rechecks_terminal_node_and_current_blockers_once(queue, nodes, blocked, matched):
    queue.on_tasker_task(None, Event.Succeeded, task(1))
    queue.on_tasker_task(None, Event.Starting, task(2))
    previous = SimpleNamespace(node_id_list=nodes, status=SimpleNamespace(succeeded=True))
    context = SimpleNamespace(get_task_job=lambda: SimpleNamespace(job_id=2),
                              tasker=SimpleNamespace(get_task_detail=lambda n: previous if n == 1 else None),
                              run_recognition=lambda name, frame: SimpleNamespace(hit=blocked))
    argv = SimpleNamespace(image=object(), roi=[0, 0, 720, 1280])
    assert bool(QueueHome().analyze(context, argv)) == matched
    assert QueueHome().analyze(context, argv) is None
    queue.on_tasker_task(None, Event.Starting, task(3))
    assert session.session_of(3).previous_home is None


@pytest.mark.parametrize("source,target,page", [
    ("DailyMarket", "WorkMarket", "DailyToWorkShelf"),
    ("WorkMarket", "EssenceMarket", "WorkToEssenceShelf"),
    ("BattleWorkshopPreview", "BattleGymPreview", "WorkshopToGymMenu"),
])
@pytest.mark.parametrize("case", ["ok", "empty", "gap", "wrong", "running", "started", "refresh",
                                  "changed", "blocked", "before", "cancel", "replaced", "expired"])
def test_link_requires_pending_job_and_page_checks(queue, monkeypatch, case, source, target, page):
    first = task(11, entry=source)
    queue.on_tasker_task(None, Event.Starting, first)
    queued = task(13 if case == "gap" else 12, entry="WorkAuto" if case == "wrong" else target,
                  status=SimpleNamespace(pending=case != "running"), node_id_list=[1] if case == "started" else [])
    if case == "refresh":
        session.session_of(11).market_cycle = object()
    current = 11
    visible = "WorkshopExit"
    context = SimpleNamespace(
        get_task_job=lambda: SimpleNamespace(job_id=current),
        tasker=SimpleNamespace(get_task_detail=lambda n: None if case == "empty" else queued),
        run_recognition=lambda name, image: SimpleNamespace(hit=(
            case == ("blocked" if current == 12 else "before") if name == "QueueHomeBlocked"
            else name == visible and not (current == 12 and case == "changed")
        )),
    )
    view = QueuePage()
    argv = SimpleNamespace(image=object(), roi=[0, 0, 720, 1280], node_name="WorkshopReturn")
    ready = case in {"ok", "changed", "blocked", "cancel", "replaced", "expired"}
    assert bool(view.analyze(context, argv)) == (ready and source == "BattleWorkshopPreview")
    # 离开工坊只核实能否返回，尚未到挑战菜单，不能交接。
    assert session.session_of(11).page_successor is None
    argv.node_name = "QueuePageEnd"
    assert view.analyze(context, argv) is None
    visible = page
    assert bool(view.analyze(context, argv)) == ready
    queue.on_tasker_task(None, Event.Cancelled if case == "cancel" else Event.Succeeded, first)
    current = 12
    queue.on_tasker_task(None, Event.Starting, task(12, entry="WorkAuto" if case == "replaced" else target))
    if case == "expired":
        monkeypatch.setattr("custom.reco.queue.monotonic", lambda: 12.)
    argv.node_name = "QueuePageStart"
    assert bool(view.analyze(context, argv)) == (case == "ok")
    assert view.analyze(context, argv) is None


@pytest.mark.evidence
@pytest.mark.parametrize("scene", ["home", "markets", "challenge"])
def test_desktop_queue(scene):
    import subprocess
    import sys

    root = ROOT
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", "tools.measure.handoff",
                             "--server", "--scene", scene], cwd=root, capture_output=True,
                            encoding="utf-8", errors="replace", timeout=180)
    assert result.returncode == 0, (result.stdout + result.stderr)[-1800:]

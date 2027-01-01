"""任务清理只跟踪任务终态，不受节点或其他 task_id 影响。"""

from types import SimpleNamespace

import pytest

from custom.lifecycle import NotificationType, SessionExpiry
from utils import session


@pytest.mark.parametrize("terminal", [
    NotificationType.Succeeded, NotificationType.Failed, NotificationType.Cancelled,
])
def test_task_end_releases_only_its_own_state(monkeypatch, terminal):
    monkeypatch.setattr(session, "_SESSIONS", {})
    original = session.session_of(101)
    original.material_tickets = 2
    original.pending_item = "sample"
    other = session.session_of(102)
    sink = SessionExpiry()
    for status in (NotificationType.Starting, NotificationType.Unknown):
        sink.on_tasker_task(None, status, SimpleNamespace(task_id=101))
        assert session.session_of(101) is original
    for _ in range(2):
        sink.on_tasker_task(None, terminal, SimpleNamespace(task_id=101))
    assert session._SESSIONS == {102: other}
    assert session.session_of(102) is other
    assert session.session_of(101) is not original
    assert session.session_of(101).material_tickets is None
    assert not session.session_of(101).pending_item

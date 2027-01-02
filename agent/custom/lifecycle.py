"""任务终态清理与相邻任务交接。事件回调只记录标识与时间，禁止在回调中发起 IPC 查询。"""

from time import monotonic

from maa.context import ContextEventSink
from maa.controller import ControllerEventSink
from maa.event_sink import NotificationType
from maa.tasker import TaskerEventSink

from utils.session import finish_session, session_of


class HomeWait(ContextEventSink):
    def on_node_pipeline_node(self, context, noti_type, detail):
        if noti_type == NotificationType.Starting and not detail.parent_task_id:
            session_of(detail.task_id).poll_start = (detail.node_id, monotonic())

    def on_node_next_list(self, context, noti_type, detail):
        # NextList.Starting 已取到截图，故从 PipelineNode.Starting 起算。
        # on_error 本身通常直接命中，不能拿它的耗时覆盖刚刚超时的业务轮询。
        if (detail.parent_task_id or detail.list_type == "on_error" or not detail.round
                or noti_type not in (NotificationType.Succeeded, NotificationType.Failed)):
            return
        state = session_of(detail.task_id)
        start = state.poll_start
        if start and start[0] == detail.node_id:
            state.poll_ms = round(1000 * (monotonic() - start[1]) / detail.round)

    def on_node_wait_freezes(self, context, noti_type, detail):
        parent = detail.parent or {}
        if (noti_type == NotificationType.Succeeded and detail.phase == "post"
                and detail.name in ("Main", "AtHomepage_Template")
                and parent.get("kind") == "node" and not detail.parent_task_id):
            session_of(detail.task_id).stable_home = parent["id"]


class SessionExpiry(TaskerEventSink):
    def __init__(self):
        self.previous = None
        self.current = None

    def invalidate(self):
        """控制器收到额外输入，撤销未用的交接依据。当前任务的业务记录仍然有效。"""
        self.previous = None
        state = self.current
        if state is not None:
            state.previous_home = state.previous_page = None
            state.stable_home = state.page_successor = None

    def on_tasker_task(self, tasker, noti_type, detail):
        if noti_type == NotificationType.Starting:
            previous, self.previous = self.previous, None
            self.current = state = session_of(detail.task_id)
            if getattr(detail, "entry", "") and detail.uuid and detail.hash:
                state.queue_entry = detail.entry
            if previous:
                last, node_id, successor, end = previous
                # 日常日志的相邻任务间隔为 2–5 ms。超过入口轮询周期就按独立任务处理。
                if (monotonic() - end <= .2 and last.uuid == detail.uuid and last.hash == detail.hash
                        and last.task_id != detail.task_id):
                    if successor and successor[:2] == (detail.task_id, detail.entry):
                        state.previous_page = (successor[2], end + 1.5)
                    elif node_id:
                        state.previous_home = (last.task_id, node_id, end + 1.5)
        elif noti_type in (NotificationType.Succeeded, NotificationType.Failed, NotificationType.Cancelled):
            state = finish_session(detail.task_id)
            self.current = None
            self.previous = None
            if (noti_type == NotificationType.Succeeded and state and (state.stable_home or state.page_successor)
                    and detail.reason == "completed" and detail.uuid and detail.hash):
                self.previous = (detail, state.stable_home, state.page_successor, monotonic())


class QueueInput(ControllerEventSink):
    """截图不改变页面。任务间出现点击、滑动、重连等控制器操作时重新导航。"""

    def __init__(self, lifecycle):
        self.lifecycle = lifecycle

    def on_controller_action(self, controller, noti_type, detail):
        if detail.action != "screencap":
            self.lifecycle.invalidate()


def register_lifecycle(add_tasker, add_context, add_controller):
    lifecycle = SessionExpiry()
    add_tasker(lifecycle)
    add_context(HomeWait())
    add_controller(QueueInput(lifecycle))

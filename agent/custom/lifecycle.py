"""Maa 任务终态清理。仅处理 Tasker.Task，节点、识别和子流程完成不会提前丢状态。"""

from maa.event_sink import NotificationType
from maa.tasker import TaskerEventSink

from utils.session import finish_session


class SessionExpiry(TaskerEventSink):
    def on_tasker_task(self, tasker, noti_type, detail):
        if noti_type in (NotificationType.Succeeded, NotificationType.Failed, NotificationType.Cancelled):
            finish_session(detail.task_id)

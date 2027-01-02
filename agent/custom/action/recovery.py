"""Maa 的 on_error 发生时把原候选转给有限次等待。所有按键与跳转仍由 Pipeline 执行。"""

from maa.custom_action import CustomAction

from utils.session import session_of
from utils.status import Status
from utils.transition import FAILURE, INTERNAL, RETRIES, locate, recovery_patch


class RecoverTransition(CustomAction):
    name = "Flow.Recover"

    def run(self, context, argv):
        log = Status(context, argv.node_name)
        task = argv.task_detail
        last = next((n.name for n in reversed(task.nodes) if n.name and n.name not in INTERNAL), task.entry)
        if argv.node_name == FAILURE:
            # 返回 False 使本任务有真实失败状态。避免 StopTask 把错误当成一次成功结束。
            log.warn(f"{task.entry} 在 {last} 后未能继续，已用尽重试次数，跳过当前任务")
            return False
        try:
            index = RETRIES.index(argv.node_name)
            transition = locate(task.entry, task.nodes, context.get_node_data)
            poll_ms = session_of(task.task_id).poll_ms
            patch = recovery_patch(transition, index, context.get_node_data, poll_ms=poll_ms)
            if not context.override_pipeline(patch):
                raise ValueError("无法写入原候选")
            log.note(f"{task.entry} 在 {last} 后未能继续，复核 {index + 1}/{len(RETRIES)}，"
                     f"等待点 {transition.source}，可复按 {transition.reenter or '无'}，"
                     f"每轮取图识别约 {poll_ms} 毫秒")
            return True
        except Exception as exc:
            log.warn(f"{task.entry} 在 {last} 后无法安全重试，{exc}")
            return False

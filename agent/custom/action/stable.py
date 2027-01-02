"""页面身份已确认后等待局部稳定。超时交由 Pipeline 的 on_error 分流。"""

from __future__ import annotations

from maa.custom_action import CustomAction
from maa.pipeline import JWaitFreezes

from utils.params import load_params
from utils.session import session_of
from utils.status import Status


def freeze_spec(options: dict) -> JWaitFreezes:
    """只接受可复核的局部区域和有限等待。定时、采样与比对仍交给框架。"""
    target = options.get("target")
    if not isinstance(target, list) or len(target) != 4 or any(type(n) is not int for n in target):
        raise ValueError("稳态检查缺少局部区域")
    x, y, w, h = target
    if not (0 <= x < x + w <= 720 and 0 <= y < y + h <= 1280):
        raise ValueError("稳态检查区域越界")
    spec = JWaitFreezes(**options)
    if (not 0 < spec.rate_limit < spec.time < spec.timeout or spec.method != 5
            or not 0 < spec.threshold <= 1 or any(spec.target_offset)):
        raise ValueError("稳态检查时间、阈值或偏移无效")
    return spec


class WaitStable(CustomAction):
    name = "Flow.WaitStable"

    def run(self, context, argv):
        # 普通 post_wait_freezes 超时也会尝试后继。权益等分支须显式消费布尔结果，
        # 成功后再由后继节点在新帧确认业务状态，绝不复用等待前的坐标。
        try:
            spec = freeze_spec(load_params(argv.custom_action_param))
            poll_ms = session_of(argv.task_detail.task_id).poll_ms
            spec.timeout = max(spec.timeout, min(12000, spec.time + 3 * poll_ms))
            stable = context.wait_freezes(wait_freezes_param=spec)
            if not stable and not context.tasker.stopping:
                Status(context, argv.node_name).note("局部画面未稳定，重新采样一次")
                stable = context.wait_freezes(wait_freezes_param=spec)
            if not stable:
                Status(context, argv.node_name).warn(
                    f"未确认画面连续稳定 {spec.time} 毫秒，停止当前步骤"
                )
            return stable
        except (TypeError, ValueError, RuntimeError) as exc:
            Status(context, argv.node_name).warn(f"无法确认局部画面稳定 {exc}")
            return False

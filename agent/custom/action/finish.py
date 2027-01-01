"""队尾动作边界。游戏由 Pipeline 的 StopApp 关闭，最后一步之后不再依赖设备截图。"""

import os

from maa.custom_action import CustomAction
from maa.pipeline import JCustomAction

from finish import emulator
from finish.plan import CHECK_GAME, client_action, game_running, read_plan
from utils.session import session_of
from utils.status import Status


def _shell(controller, command):
    job = controller.post_shell(command, 5000).wait()
    return job.get() if job.succeeded else None


def _running(controller) -> bool:
    return game_running(_shell(controller, CHECK_GAME))


def _close_client(context, name, log):
    action, params = client_action(name)
    log.result(f"正在请求 {name} 退出当前 MAAXXL 客户端")
    result = context.run_action_direct("Custom", JCustomAction(action, custom_action_param=params))
    if not result or not result.success:
        raise ValueError("客户端未接受退出请求，不尝试结束其他进程")


class FinishRoute(CustomAction):
    name = "End.Route"

    def run(self, context, argv):
        log = Status(context, argv.node_name)
        try:
            plan = read_plan(context.get_node_data("EndSession")["attach"])
            host = os.environ.get("PI_CLIENT_NAME", "")
            tasker = context.tasker
            if tasker.stopping:
                return False
            if argv.node_name == "EndSession":
                if plan.client:
                    client_action(host)
                if plan.emulator:
                    session_of(argv.task_detail.task_id).emulator = emulator.prepare(
                        tasker.controller.info, lambda cmd: _shell(tasker.controller, cmd))
                    if tasker.stopping:
                        return False
                running = plan.game and _running(tasker.controller)
                if plan.game and not running:
                    log.note("游戏已经关闭，无需重复操作")
                target = "EndStopGame" if running else "EndFinish"
                return context.override_next(argv.node_name, [target])
            if argv.node_name != "EndFinish":
                raise ValueError("未知的队尾步骤")
            if plan.game:
                if _running(tasker.controller):
                    raise ValueError("未确认游戏关闭，保留模拟器和客户端")
                log.note("已确认游戏关闭")
            if plan.emulator:
                target = session_of(argv.task_detail.task_id).emulator
                emulator.shutdown(target, tasker.controller.info, lambda: tasker.stopping)
                log.result(f"已确认当前 {target.label} 关闭")
            if tasker.stopping:
                return False
            if plan.client:
                _close_client(context, host, log)
            if not any((plan.game, plan.emulator, plan.client)):
                log.note("未选择关闭操作，已跳过")
            return True
        except Exception as exc:
            log.warn(f"停止队尾操作，不重复提交。{exc}")
            return False

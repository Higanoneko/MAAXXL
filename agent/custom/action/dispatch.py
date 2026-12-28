"""只做跨帧决策，点击和滑动由 Pipeline 执行。"""

import os

from maa.custom_action import CustomAction

from utils.session import session_of
from utils.status import Status
from work.dispatch import Dispatch


class DispatchRoute(CustomAction):
    name = "Work.Route"

    def run(self, context, argv):
        session = session_of(argv.task_detail.task_id)
        state = session.dispatch
        try:
            if argv.node_name == "WorkDispatch":
                # 只在列表确认领取完成后初始化一次。重入不得清空待核对的派遣回执。
                if state is not None:
                    Status(context, argv.node_name).warn("本次打工已经开始，拒绝重置派遣状态")
                    return False
                session.dispatch = Dispatch(
                    limit=context.get_node_data("WorkDispatch")["attach"]["limit"],
                    note=Status(None, "WorkDispatch").note,
                    quick=context.get_node_data("WorkAuto")["attach"]["quick"],
                )
                return True
            if state is None:
                return False
            if argv.node_name == "DispatchShortfall":
                Status(context, argv.node_name).warn(state.summary)
                session.dispatch = None
                return False
            if argv.node_name == "DispatchScan":
                target = state.scan(state.rows)
            elif argv.node_name in ("DispatchEmpty", "DispatchFilled"):
                target = state.review(state.team)
            else:
                return False
            # 只允许走该节点在资源里声明的路径。override_next 会改写运行态，
            # 因此候选路径从不变的 attach 读取。
            allowed = context.get_node_data(argv.node_name)["attach"]["routes"]
            if target not in allowed or not context.override_next(argv.node_name, [target]):
                raise ValueError(f"打工分支不可用 {target}")
            if target in ("DispatchFinish", "DispatchShortfall"):
                report = state.report(os.environ.get("PI_CLIENT_LANGUAGE", "zh_cn"),
                                      shortfall=target == "DispatchShortfall")
                message = {"content": report, "display": ["log", "toast"]}
                context.override_pipeline({target: {"focus": {"Node.Action.Starting": message}}})
                if target == "DispatchFinish":
                    session.dispatch = None
            return True
        except Exception as exc:
            session.dispatch = None
            Status(context, argv.node_name).warn(f"停止打工 {exc}")
            return False

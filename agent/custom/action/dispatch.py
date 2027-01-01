"""只做跨帧决策，点击和滑动由 Pipeline 执行。"""

import os

from maa.custom_action import CustomAction

from utils.routing import select_route
from utils.session import session_of
from utils.status import Status
from work.dispatch import Dispatch
from work.quota import resolve_limit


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
                setting = context.get_node_data("WorkDispatch")["attach"]["limit"]
                limit = "all" if setting == "all" else resolve_limit(setting, session.work_business)
                note = Status(None, "WorkDispatch").note
                if setting == "half":
                    status = "生效" if session.work_business else "未生效"
                    note(f"商务护照{status}，每天 {limit * 2} 项，分两班，每班 {limit} 项")
                session.dispatch = Dispatch(
                    limit=limit, note=note, shifts=setting == "half",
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
                if state.limit == "all" and state.board and not state.sent and target == "DispatchOpenRow":
                    # 全打工的逐项回退以本轮全表长度作为提交保护，不继承固定 6 项。
                    if not context.override_pipeline({"DispatchSubmit": {"max_hit": len(state.board)}}):
                        raise ValueError("无法设置本轮打工的提交保护")
            elif argv.node_name == "DispatchPickRead" and state.picker:
                target = state.picker.route
            elif argv.node_name in ("DispatchEmpty", "DispatchFilled"):
                target = state.review(state.team)
            else:
                return False
            if not select_route(context, argv.node_name, target):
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

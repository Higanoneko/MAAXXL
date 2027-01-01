"""把计算后的批次目标交回 Pipeline。这里不发送设备输入。"""
from maa.custom_action import CustomAction

from battle.sweep import MATERIAL, TRACK_Y, slider_x
from utils.routing import selected_next
from utils.session import session_of
from utils.status import Status


class SweepRoute(CustomAction):
    name = "Battle.SweepRoute"

    def run(self, context, argv):
        state = session_of(argv.task_detail.task_id)
        plan = state.sweep
        try:
            if not plan:
                raise ValueError("速通调整路径无效")
            choices = selected_next(context.get_node_data(argv.node_name)["attach"], plan.route)
            patch = {}
            if plan.ready:
                # 已占一次 FarmReserve。让本批的额外场数同样占用速通、逐场共享的剩余名额。
                if plan.next_limit < context.get_node_data("FarmReserve")["max_hit"]:
                    patch["FarmReserve"] = {"max_hit": plan.next_limit}
            elif plan.route == "BatchSlide":
                def point(n):
                    return [slider_x(n, plan.panel.maximum), TRACK_Y, 1, 1]
                patch["BatchSlide"] = {"action": {"param": {
                    "begin": point(plan.panel.count), "end": point(plan.target),
                }}}
            if patch and not context.override_pipeline(patch):
                raise ValueError("速通场数设置失败")
            if not context.override_next(argv.node_name, choices):
                raise ValueError("速通分流失败")
            if plan.ready and plan.panel.origin in MATERIAL:
                # 成功提交并看到结果之前，Pipeline 不允许返回准备页重试。
                state.sweep_extra += plan.target - 1
            return True
        except Exception as exc:
            state.sweep = None
            Status(context, argv.node_name).warn(f"停止速通 {exc}")
            return False

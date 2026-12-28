"""只在流程声明的边之间选路。所有输入、提交后等待与复核保留在 Pipeline。"""

from maa.custom_action import CustomAction

from rooms.plan import Plan
from utils.session import session_of
from utils.status import Status


class RoomsRoute(CustomAction):
    name = "Rooms.Route"

    def run(self, context, argv):
        name = argv.node_name
        task = session_of(argv.task_detail.task_id)
        log = Status(context, name)
        try:
            if name == "SessionPlanBegin":
                if argv.task_detail.entry != "SessionDaily":
                    raise ValueError("不允许从其他任务自动配置培欲室")
                task.rooms = Plan(context.get_node_data(name)["attach"]["room"], True)
                task.room_view = None
                return True

            plan = task.rooms
            if not plan:
                return False
            if name == "SessionPlanFull":
                plan.accelerated.add(plan.target)
                log.note(f"第 {plan.target} 间已显示加速培欲")
                return True
            if name == "SessionPlanList":
                target = plan.on_list(task.room_view)
                log.note(f"舱室 {[(r.status, r.level) for r in plan.rooms]}，下一步 {target}，目标 {plan.target}")
            elif name == "SessionRosterScan":
                target = plan.on_roster(*task.room_view)
                log.note(f"已确认非 V 伙伴 {len(plan.roster)} 名，下一步 {target}")
            elif name == "SessionPickerScan":
                target = plan.on_picker(*task.room_view)
                log.note(f"候选心形 {plan.pick.level if plan.pick else None}，下一步 {target}")
            else:
                return False
            task.room_view = None
            routes = context.get_node_data(name)["attach"]["routes"]
            if target not in routes or not context.override_next(name, [target]):
                raise ValueError(f"培欲分支不可用 {target}")
            return True
        except Exception as exc:
            task.rooms = task.room_view = None
            log.warn(f"停止选择培欲室 {exc}")
            return False

"""单帧读取房间与候选卡片。点击由 Pipeline 依据刚刚核实的框执行。"""

from maa.custom_recognition import CustomRecognition

from rooms.screen import guarded_click, read_picker, read_rooms, read_roster
from utils.session import session_of
from utils.status import Status


class RoomsView(CustomRecognition):
    name = "Rooms.View"

    def analyze(self, context, argv):
        task = session_of(argv.task_detail.task_id)
        plan = task.rooms
        if plan is None:
            return None
        name = argv.node_name
        try:
            if name == "SessionPlanList":
                data = read_rooms(context, argv.image, plan)
                if not data or not plan.list_ready(data):
                    return None
                task.room_view = data
                return self.AnalyzeResult(box=[0, 198, 720, 940], detail={
                    "rooms": [[r.number, r.status, r.level] for r in data]})
            if name == "SessionPickerScan":
                data = read_picker(context, argv.image, plan)
                if not data:
                    return None
                task.room_view = data
                return self.AnalyzeResult(box=[22, 568, 676, 592], detail={"status": data[0]})
            if name == "SessionRosterScan":
                data = read_roster(context, argv.image)
                if not data:
                    return None
                task.room_view = data
                return self.AnalyzeResult(box=[20, 197, 680, 976], detail={"non_v": len(data[0])})
            box = guarded_click(context, argv.image, plan, name)
            if box is None:
                return None
            if name == "SessionPlanRelease":
                plan.release_requested = True
            elif name == "SessionPlanConfirmRelease":
                plan.after_release = True
                plan.pages.clear()
            elif name == "SessionPlanSubmit":
                plan.submitted = True
            return self.AnalyzeResult(box=box, detail={"room": plan.target,
                                      "candidate": plan.pick.level if plan.pick else None})
        except Exception as exc:
            task.rooms = task.room_view = None
            Status(context, name).warn(f"停止培欲识别 {exc}")
            return None

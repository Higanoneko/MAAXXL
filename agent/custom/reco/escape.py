"""密室选择只在所属任务内有效。操作、转场和超时交给 Pipeline。"""
from maa.custom_recognition import CustomRecognition

from guild.escape import Explore, HIT
from guild.escape_map import board
from utils.recognition import text_reader
from utils.session import session_of
from utils.status import Status


class EscapeView(CustomRecognition):
    name = "Guild.Explore"

    def analyze(self, context, argv):
        state = session_of(argv.task_detail.task_id)
        step = argv.node_name.removeprefix("EscapeCheck")
        log = Status(context, argv.node_name)
        try:
            if state.explore is None:
                if step != "Scan":
                    return None
                limit = context.get_node_data("GuildExplore")["attach"]["energy_limit"]
                state.explore = Explore(limit)
            run = state.explore
            read = text_reader(context, argv.image, 0.95)
            if step in ("Open", "Preview", "Fight"):
                box = HIT if run.approve(step, argv.image, read) else None
            elif step == "Receipt":
                box = HIT if run.receipt(argv.image, read) else None
                if box:
                    log.note(f"密室已核对原格变化，累计消耗 {run.spent}，剩余 {run.balance}")
            else:
                if step not in ("Scan", "Arrived", "Changed") and (not run.choice or run.choice.kind != step):
                    return None
                view = board(argv.image, read)
                if view is None:
                    return None
                if step == "Scan":
                    box = HIT if run.observe(view) else None
                elif step == "Changed":
                    box = HIT if run.changed(view) else None
                elif step == "Arrived":
                    box = HIT if run.arrived(view) else None
                    if box:
                        log.note(f"已核对新楼层，累计前进 {run.floors} 层，剩余 {run.balance} 点")
                else:
                    box = run.confirm(step, view)
                    if box and step == "Done":
                        log.result(run.summary())
            if box:
                detail = {"step": step, "spent": run.spent, "balance": run.balance, "limit": run.limit}
                return self.AnalyzeResult(box=list(box), detail=detail)
        except Exception as exc:
            log.warn(f"无法核对密室状态，停止操作。{exc}")
        return None

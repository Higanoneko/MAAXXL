"""只读进度使用任务页签作为门禁，数据只用于后续拼接。"""

from maa.custom_recognition import CustomRecognition
from maa.pipeline import JOCR

from quests.activity import assess
from quests.audit import PERIODS, Survey
from quests.vision import read_page
from utils.game_day import server_day
from utils.recognition import matcher, single_text
from utils.session import session_of
from utils.status import Status


def make_reader(context, image):
    def read(roi, model, threshold):
        param = JOCR(expected=[], roi=roi, model=model, threshold=threshold, only_rec=True)
        return single_text(context.run_recognition_direct("OCR", param, image))
    return read


def read_activity(context, image, period):
    match = matcher(context, image)

    def number(node):
        return single_text(match(node)).strip()

    # 每日 0 的宽框置信度低。窄框只接受单个 0，避免 1150 被截为 150。
    current = number("QuestActivityValue") or number("QuestActivityZero")
    return assess(period, current, number(f"Quest{period}Goal"),
                  green=bool(match("QuestChest5Icon")), locked=bool(match("QuestWeeklyFinalChest")),
                  checked=bool(match(f"Quest{period}ActivityTicks")), glowing=bool(match("QuestChest5Glow")))


SCANS = {f"QuestAudit{period}{step}": period for period in PERIODS for step in ("Scan", "Activity")}


class QuestRead(CustomRecognition):
    name = "Quest.Read"

    def analyze(self, context, argv):
        session = session_of(argv.task_detail.task_id)
        session.quest_page = None
        try:
            period = SCANS[argv.node_name]
            guard = context.run_recognition(f"Quest{period}Inspect", argv.image)
            if not guard or not guard.hit:
                return None
            if not session.quest_day:
                session.quest_day = server_day()
            if argv.node_name.endswith("Activity"):
                activity = read_activity(context, argv.image, period)
                if not activity or session.quest_day != server_day():
                    return None
                session.quest_activity = activity
                return self.AnalyzeResult(box=list(guard.box), detail={"period": period, "activity": activity.report()})
            if session.survey is None:
                session.survey = Survey(day=session.quest_day)
            page = read_page(argv.image, period, make_reader(context, argv.image))
            if not page:
                return None
            session.quest_page = page
            detail = {"period": period, "rows": [r.report() for r in page.rows], "bars": list(page.bars)}
            # 最后一屏必须与上一次内容、位置都相同。导出端还会要求 Done 通过。
            if session.survey.rows and page.stable(session.survey.previous):
                detail["list"] = [r.report() for r in session.survey.rows]
            return self.AnalyzeResult(box=list(guard.box), detail=detail)
        except Exception as exc:
            Status(context, argv.node_name).warn(f"任务进度读取失败 {exc}")
            return None

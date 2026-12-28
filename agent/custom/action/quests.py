"""只选择方向。动作限定为同一页签内的上下滑动或结束。"""

import os

from maa.custom_action import CustomAction

from quests.audit import PERIODS
from utils.game_day import server_day
from utils.session import session_of
from utils.status import Status


def announce(context, log, target, summary):
    message = {"content": summary, "display": ["log", "toast"]}
    if not context.override_pipeline({target: {"focus": {"Node.Action.Starting": message}}}):
        raise ValueError("无法显示任务进度")
    log.note(summary)


class QuestRoute(CustomAction):
    name = "Quest.Route"

    def run(self, context, argv):
        session = session_of(argv.task_detail.task_id)
        log = Status(context, argv.node_name)
        try:
            period = next(p for p in PERIODS if argv.node_name in (f"QuestAudit{p}Scan", f"QuestAudit{p}Activity"))
            if session.quest_day != server_day():
                raise ValueError("任务进度已跨日")
            if argv.node_name.endswith("Activity"):
                locale = os.environ.get("PI_CLIENT_LANGUAGE", "zh_cn")
                text = session.quest_activity.summary(period, locale)
                announce(context, log, f"QuestAudit{period}Summary", text)
                return True
            state = session.survey
            direction = state.scan(session.quest_page)
            target = f"QuestAudit{period}{direction}"
            allowed = context.get_node_data(argv.node_name)["attach"]["routes"]
            if target not in allowed or not context.override_next(argv.node_name, [target]):
                raise ValueError(f"进度分支不可用 {target}")
            if state.finished:
                summary = state.summary(period, completed=session.quest_activity.completed)
                announce(context, log, target, summary)
                session.survey = None
            return True
        except Exception as exc:
            session.survey = None
            log.warn(f"停止进度检查 {exc}")
            return False
        finally:
            session.quest_page = None

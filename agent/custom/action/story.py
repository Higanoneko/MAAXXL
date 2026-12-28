"""主线有序列表跨页定位。任何不确定的编号均不允许回退到首个可见关。"""

from maa.custom_action import CustomAction

from battle.prompt import GUARDS, MILESTONES, PromptHistory
from utils.session import session_of
from utils.status import Status


class StoryRoute(CustomAction):
    name = "Story.Route"

    def run(self, context, argv):
        state = session_of(argv.task_detail.task_id)
        name = argv.node_name
        log = Status(context, name)
        try:
            if name in GUARDS:
                if state.story_ink is None:
                    return False
                if state.story_prompt is None:
                    state.story_prompt = PromptHistory()
                milestone = sum(n.completed and n.name in MILESTONES for n in argv.task_detail.nodes)
                allowed = state.story_prompt.allow(state.story_ink, name, milestone)
                state.story_ink = None
                if not allowed:
                    log.warn("同一段剧情已确认三次，期间没有新的出击或结算，停止推关")
                    return context.override_next(name, ["FlowTransitionFailed"])
                return True
            if argv.task_detail.entry != "StoryFarm" or not state.story_search:
                return False
            plan = state.story_search
            if name == "StoryTargetMissing":
                log.warn(f"找不到已解锁的三星战斗关 {plan.chapter}-{plan.stage}，停止本次刷取")
                return False
            kind = {"StoryTargetChapterScan": "Chapter", "StoryTargetStageScan": "Stage"}[name]
            target = plan.decide(kind, state.story_labels)
            log.note(f"目标 {plan.chapter}-{plan.stage}，本屏 {[(l.chapter, l.stage) for l in state.story_labels]}，{target}")
            routes = context.get_node_data(name)["attach"]["routes"]
            return target in routes and context.override_next(name, [target])
        except Exception as exc:
            log.warn(f"主线关卡身份不明确，停止选关 {exc}")
            return False

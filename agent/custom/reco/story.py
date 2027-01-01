"""同帧复核章节、难度、编号和战斗卡。真正的点击只在 Pipeline 中发生。"""

from maa.custom_recognition import CustomRecognition

from battle.prompt import summary_ink
from battle.story import Search, chapters, parse_title, row_for_label, same_page, stages
from utils.recognition import matcher, node_text
from utils.session import session_of
from utils.status import Status


class StoryView(CustomRecognition):
    name = "Story.View"

    def analyze(self, context, argv):
        try:
            return self.read(context, argv)
        except Exception as exc:
            Status(context, argv.node_name).warn(f"主线定位失败 {exc}")
            return None

    def read(self, context, argv):
        state = session_of(argv.task_detail.task_id)
        name, frame = argv.node_name, argv.image
        if frame.shape != (1280, 720, 3):
            return None
        if name == "StoryReadSummary":
            state.story_ink = summary_ink(frame)
            return self.AnalyzeResult(box=[122, 508, 478, 154], detail={"summary": True})
        if argv.task_detail.entry != "StoryFarm":
            return None
        config = context.get_node_data("StoryTargetChapterScan")["attach"]
        mode = context.get_node_data("StoryFarm")["attach"]["hard"]
        if state.story_search is None:
            state.story_search = Search(config["chapter"], config["stage"], mode)
        plan = state.story_search
        if (plan.chapter, plan.stage, plan.hard) != (config["chapter"], config["stage"], mode):
            return None
        difficulty = "Hard" if plan.hard else "Normal"

        hit = matcher(context, frame)
        if name == "StoryTargetVerify":
            prepared = hit("Story" + difficulty + "Ready")
            if not prepared:
                return None
            pair = parse_title(node_text(context, frame, "StoryTargetNumber"))
            if pair != (plan.chapter, plan.stage):
                return None
            return self.AnalyzeResult(box=list(prepared.box), detail={"chapter": pair[0], "stage": pair[1]})

        chapter_page = name.startswith("StoryTargetChapter")
        if chapter_page:
            if not hit("StoryFarmChapters") or not hit("BattleChapter" + difficulty):
                return None
            labels = chapters(frame)
        else:
            if not hit("Story" + difficulty + "List"):
                return None
            labels = stages(frame)
        if not labels:
            return None
        if name.endswith("Scan"):
            # 选章后的入场动画能让整页上下移动 59 px。先等连续两帧编号和位置都稳定再定方向。
            previous = state.story_probe
            state.story_probe = labels
            if not same_page(previous, labels):
                return None
            state.story_probe = ()
            state.story_labels = labels
            return self.AnalyzeResult(box=list(labels[0].box),
                                      detail={"visible": [[l.chapter, l.stage] for l in labels]})
        if name.endswith(("Higher", "Lower")):
            # 翻页前再次确认屏幕仍是决策时的同一批编号。
            if same_page(state.story_labels, labels):
                return self.AnalyzeResult(box=list(labels[0].box), detail={"confirmed": True})
            return None
        target = plan.target
        if target is None:
            return None
        confirmed = [item for item in labels if (item.chapter, item.stage) == (target.chapter, target.stage)]
        if len(confirmed) != 1 or not confirmed[0].aligned(target):
            return None
        target = confirmed[0]
        if chapter_page:
            box = target.box if target.stage == 0 else None
        else:
            box = row_for_label(frame, target, plan.hard) if target.stage == plan.stage else None
        if box is not None:
            return self.AnalyzeResult(box=list(box), detail={"chapter": target.chapter, "stage": target.stage})
        return None

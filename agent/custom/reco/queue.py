"""任务交接仅传递起点信息。页面、目标和阻塞弹窗在当前帧重认。"""

from time import monotonic

from maa.custom_recognition import CustomRecognition

from utils.session import session_of


def _clear(context, image):
    blocked = context.run_recognition("QueueHomeBlocked", image)
    return blocked is not None and not blocked.hit


class QueueHome(CustomRecognition):
    name = "Flow.QueueHome"

    def analyze(self, context, argv):
        state = session_of(context.get_task_job().job_id)
        prior, state.previous_home = state.previous_home, None
        if prior is None:
            return None
        task_id, node_id, expires = prior
        if monotonic() > expires:
            return None
        # 上个任务中途也可能回过主页。只接受成功结束且最后一个节点完成了主页稳定等待。
        try:
            last = context.tasker.get_task_detail(task_id)
            if not last or not last.status.succeeded or last.node_id_list[-1:] != [node_id]:
                return None
            if not _clear(context, argv.image):
                return None
        except (RuntimeError, ValueError):
            return None
        return self.AnalyzeResult(box=list(argv.roi), detail={"previous": task_id})


# 只衔接现有日常中相邻的入口。预算、票数、选购清单均不交接。
PAGE_LINKS = {
    "DailyMarket": ("WorkMarket", "DailyToWorkShelf"),
    "WorkMarket": ("EssenceMarket", "WorkToEssenceShelf"),
    "BattleWorkshopPreview": ("BattleGymPreview", "WorkshopToGymMenu"),
}


class QueuePage(CustomRecognition):
    name = "Flow.QueuePage"

    def analyze(self, context, argv):
        task_id = context.get_task_job().job_id
        state = session_of(task_id)
        try:
            if argv.node_name in ("QueuePageEnd", "WorkshopReturn"):
                if state.queue_entry not in PAGE_LINKS or state.market_cycle is not None:
                    return None
                expected, page = PAGE_LINKS[state.queue_entry]
                if argv.node_name == "WorkshopReturn":
                    if state.queue_entry != "BattleWorkshopPreview":
                        return None
                    page = "WorkshopExit"
                # 编号只用来定位候选。必须在本 Tasker 确认待执行的真实入口，间断或查不到就返家。
                queued = context.tasker.get_task_detail(task_id + 1)
                if (not queued or queued.task_id != task_id + 1 or queued.entry != expected
                        or not queued.status.pending or queued.node_id_list):
                    return None
            elif argv.node_name == "QueuePageStart":
                previous, state.previous_page = state.previous_page, None
                if not previous or monotonic() > previous[1]:
                    return None
                page = previous[0]
            else:
                return None
            result = context.run_recognition(page, argv.image)
            if not result or not result.hit or not _clear(context, argv.image):
                return None
        except (RuntimeError, ValueError):
            return None
        if argv.node_name == "QueuePageEnd":
            state.page_successor = (queued.task_id, expected, page)
        return self.AnalyzeResult(box=list(argv.roi), detail={"page": page})

"""与本帧已确认节点绑定的楼层记录。页面跳转、领取和返回均由 Pipeline 负责。"""
import os

from maa.custom_action import CustomAction

from battle.expedition import Expedition, read_value
from utils.session import session_of
from utils.status import Status


class ExpeditionRecord(CustomAction):
    name = "Expedition.Record"

    def run(self, context, argv):
        state = session_of(argv.task_detail.task_id)
        node = argv.node_name
        log = Status(context, node)
        try:
            final = node == "ExpeditionSettled"
            value = read_value(argv.reco_detail, total=final)
            result = (state.expedition or Expedition()).advance(node, value)
            state.expedition = result
            if final:
                message = result.summary(os.environ.get("PI_CLIENT_LANGUAGE", "zh_cn"))
                focus = {"Node.Action.Starting": {"content": message, "display": ["log", "toast"]}}
                if not context.override_pipeline({"ExpeditionSummary": {"focus": focus}}):
                    raise ValueError("无法显示秘境结算")
                log.note(message)
            elif result.stars is None:
                log.note(f"秘境探险第 {result.floor} 层准备完成")
            else:
                log.result(f"秘境探险第 {result.floor} 层结算 {result.stars} 星")
            return True
        except Exception as exc:
            log.warn(f"停止秘境推关，{exc}")
            return False

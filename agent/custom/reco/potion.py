"""推关补给的同帧复核与到账校验。识别器不点击，不操作控制器。"""

from maa.custom_recognition import CustomRecognition

from battle.potion import GAINS, PORTALS, check_cost, restored
from utils.params import load_params
from utils.recognition import matcher, single_text
from utils.session import session_of


def number(context, image, field):
    return single_text(context.run_recognition("StoryPotion" + field, image)).strip()


def last_click(task):
    return next((n.name for n in reversed(task.nodes)
                 if n.completed and n.action and n.action.action == "Click" and n.action.success), "")


class PotionCost(CustomRecognition):
    name = "Battle.PotionCost"

    def analyze(self, context, argv):
        previous = last_click(argv.task_detail)
        if previous not in (*PORTALS, "StoryPotionSelectSmall"):
            return None
        portal = next((n.name for n in reversed(argv.task_detail.nodes)
                       if n.name in PORTALS and n.completed and n.action and n.action.success), "")
        if not portal:
            return None

        hit = matcher(context, argv.image)
        if not hit("BattleRefillCancel") or not hit(PORTALS[portal]):
            return None
        selected = [kind for kind in GAINS if hit("StoryPotion" + kind + "Selected")]
        small = bool(hit("StoryPotionSmallIcon"))
        if previous == "StoryPotionSelectSmall" and selected != ["Small"]:
            return None
        fields = ("StockBefore", "StockAfter", "EnergyBefore", "EnergyAfter")
        digits = [number(context, argv.image, key) for key in fields]
        refill = check_cost(portal, selected, small, bool(hit("StoryPotionGem")), digits)
        if refill is None:
            return None
        session_of(argv.task_detail.task_id).refill = refill
        return self.AnalyzeResult(box=list(argv.roi), detail=vars(refill))


class PotionReceived(CustomRecognition):
    name = "Battle.PotionReceived"

    def analyze(self, context, argv):
        pending = session_of(argv.task_detail.task_id).refill
        if pending is None:
            return None
        previous = last_click(argv.task_detail)
        phase = load_params(argv.custom_recognition_param).get("phase")
        if phase == "panel":
            # 补给成功通常仍留在面板，看到的是下一瓶预览。只读本次的新余额。
            if (previous != "StoryPotionConfirm"
                    or number(context, argv.image, "EnergyBefore") != str(pending.after)):
                return None
            same = context.run_recognition("StoryPotion" + pending.kind + "Before", argv.image)
            if same and same.hit and number(context, argv.image, "StockBefore") != str(pending.stock - 1):
                return None
            return self.AnalyzeResult(box=list(argv.roi), detail={"credited": pending.after})
        if phase != "ready" or previous not in {"StoryPotionConfirm", "StoryPotionDismiss"}:
            return None
        header = context.run_recognition(PORTALS[pending.portal], argv.image)
        if not header or not header.hit:
            return None
        balance = number(context, argv.image, "Balance")
        if not restored(pending, balance):
            return None
        return self.AnalyzeResult(box=list(header.box), detail={"energy": balance, "kind": pending.kind})

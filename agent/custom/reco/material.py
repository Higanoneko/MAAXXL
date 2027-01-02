"""在同一帧核对速通场数和费用。选量、提交与结算由 Pipeline 分开执行。"""
from __future__ import annotations

from functools import partial

from maa.custom_recognition import CustomRecognition

from battle.material import FIELDS, SUBMISSIONS, remaining_matches
from battle.sweep import (
    ENERGY_WIDTHS, INSPECTORS, MATERIAL, TRACK_Y, energy_roi, number_roi, parse_panel, priced_counts,
    select_batch, slider_x,
)
from utils.recognition import matcher, node_text, single_text
from utils.session import session_of


def submitted(task) -> int:
    """只在新准备页或新面板读取。上批有多场时还要加上同一确认内的其余场数。"""
    clicked = sum(1 for node in task.nodes
                  if node.name in SUBMISSIONS and node.completed and node.action
                  and node.action.success and node.action.action == "Click")
    return clicked + session_of(task.task_id).sweep_extra


class MaterialBudget(CustomRecognition):
    name = "Battle.MaterialBudget"

    def analyze(self, context, argv):
        result = context.run_recognition("BattleMaterialBalance", argv.image)
        current = single_text(result).strip()
        if not current:
            return None
        session = session_of(argv.task_detail.task_id)
        spent = submitted(argv.task_detail)
        if not remaining_matches(session.material_tickets, current, spent):
            return None
        if session.material_tickets is None:
            session.material_tickets = int(current)
        return self.AnalyzeResult(box=list(result.box), detail={"tickets": int(current), "spent": spent})


def read_balances(context, image, names, *, single=False) -> list[str] | None:
    """None 表示缺读，可等新图。明确矛盾返回空列表，让核价直接拒绝。"""
    texts = []
    for name in names:
        value = node_text(context, image, name)
        if not value and single and name in ("SweepEnergyBalance", "SweepEnergyAfter"):
            # 同帧双窗沿用原节点的模型、正则和分数门槛，只补读 10～19 → 0～9。
            first, second = (node_text(context, image, name, locate=partial(energy_roi, width=w))
                             for w in ENERGY_WIDTHS)
            if not first or not second:
                return None
            if first != second or int(first) > (19 if name == "SweepEnergyBalance" else 9):
                return []
            value = first
        # 三列券数宽窗有时把单个 0 读成 o。左侧全空且窄窗确认为 0 才接受，仍需逐列验差。
        if name == "MaterialPassAfter" and value in ("", "0"):
            zero = context.run_recognition("FarmPassZeroAfter", image)
            if not zero or not zero.hit:
                return [] if value else None
            value = "0"
        if not value:
            return None
        texts.append(value)
    return texts


def read_panel(context, image, origin, state):
    state.sweep_unread = False
    if origin not in INSPECTORS:
        return None

    hit = matcher(context, image)
    if not hit(origin) or hit("GemDialog") or not hit("BatchTotalPower") or not hit("SweepConfirmFill"):
        return None
    ratio = node_text(context, image, "BatchRatio", locate=number_roi)
    total = node_text(context, image, "BatchTotal", locate=number_roi)
    if not ratio or not total:
        state.sweep_unread = True
        return None
    material = origin in MATERIAL
    names = ([f"Material{field}{row}" for field in FIELDS for row in ("Before", "After")] if material else
             ["SweepEnergyBalance", "SweepEnergyAfter", "SweepTicketBalance", "SweepTicketAfter"])
    balances = read_balances(context, image, names, single=ratio == "1/1")
    if balances is None:
        # 即使缺了一列，也不能用换帧覆盖本帧已经读到的总价矛盾。
        state.sweep_unread = priced_counts(origin, ratio, total) is not None
        return None
    panel = parse_panel(origin, ratio, total, balances)
    if not panel:
        return None
    if material:
        tickets = node_text(context, image, "BattleMaterialBalance")
        if tickets != str(panel.before[2]):
            state.sweep_unread = not tickets
            return None
    knob = hit("BatchKnob")
    if not knob:
        return None
    x, y, w, h = list(knob.box)
    if abs(x + w // 2 - slider_x(panel.count, panel.maximum)) > 3 or abs(y + h // 2 - TRACK_Y) > 2:
        return None
    # 1/1 的减号和最大键都是灰色，滑块在最右。其余位置与数字互证。
    if bool(hit("BatchMaxIcon")) != (panel.count < panel.maximum):
        return None
    if (panel.count == 1) != bool(hit("SweepMinus")):
        return None
    state.sweep_retries = 0
    return panel


class BatchCanCancel(CustomRecognition):
    name = "Battle.BatchCanCancel"

    def analyze(self, context, argv):
        # 最后一张券可能在同一帧核价两次。只在候选列表末尾按帧计次。
        state = session_of(argv.task_detail.task_id)
        if state.sweep_unread and state.sweep_retries < 2:
            state.sweep_unread = False
            state.sweep_retries += 1
            return None
        return self.AnalyzeResult(box=list(argv.roi), detail={"retries": state.sweep_retries})


class SweepPlan(CustomRecognition):
    name = "Battle.SweepPlan"

    def analyze(self, context, argv):
        task = argv.task_detail
        state = session_of(task.task_id)
        origin = next((n.name for n in reversed(task.nodes) if n.name in INSPECTORS and n.completed), None)
        panel = read_panel(context, argv.image, origin, state)
        if not panel:
            return None
        if argv.node_name == "BatchSelect":
            spent = submitted(task)
            if origin in MATERIAL and (state.material_tickets is None or not remaining_matches(
                    state.material_tickets, str(panel.before[2]), spent)):
                return None
            reserved = sum(1 for n in task.nodes if n.name == "FarmReserve" and n.completed)
            limit = context.get_node_data("FarmReserve")["max_hit"]
            plan = select_batch(panel, limit, reserved, spent)
        elif argv.node_name == "BatchAdjust" and state.sweep:
            plan = state.sweep.recheck(panel)
        else:
            return None
        if not plan:
            return None
        state.sweep = plan
        return self.AnalyzeResult(box=[204, 684, 310, 48], detail={
            "selected": panel.count, "maximum": panel.maximum, "target": plan.target, "route": plan.route,
            "origin": origin, "before": panel.before, "after": panel.after, "adjustments": plan.adjustments,
        })


class StandardCost(CustomRecognition):
    name = "Battle.StandardCost"
    material = False

    def analyze(self, context, argv):
        state = session_of(argv.task_detail.task_id)
        plan = state.sweep
        if not plan or not plan.ready or (plan.panel.origin in MATERIAL) != self.material:
            return None
        # 绝不凭上一次识别的数字直接确认。任何一列、总价、次数、滑块或图标有变都不提交。
        panel = read_panel(context, argv.image, plan.panel.origin, state)
        if panel != plan.panel:
            return None
        return self.AnalyzeResult(box=[220, 493, 325, 133], detail={
            "count": panel.count, "before": panel.before, "after": panel.after,
        })


class MaterialCost(StandardCost):
    name = "Battle.MaterialCost"
    material = True

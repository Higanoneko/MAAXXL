"""把打工单帧判据转为框架识别框。"""

from time import monotonic

from maa.custom_recognition import CustomRecognition

from work.catalog import read_category
from work.picker import CANCEL
from work.quota import pass_status
from work.readouts import parse_condition

from utils.recognition import text_reader
from utils.session import session_of
from utils.status import Status
from work.vision import (
    condition_patch, condition_similarity, crop_reward, has_trailing_partial,
    matches_reward, read_rows, read_team, trailing_sample,
)


class DispatchView(CustomRecognition):
    name = "Work.View"

    def analyze(self, context, argv):
        session = session_of(argv.task_detail.task_id)
        try:
            box = self.check(context, session, argv.node_name, argv.image)
            if box is not None:
                return self.AnalyzeResult(box=box, detail={"step": argv.node_name})
        except Exception as exc:
            session.dispatch = None
            Status(context, argv.node_name).warn(f"打工识别失败 {exc}")
        return None

    @staticmethod
    def check(context, session, name, image):
        if name == "WorkQuotaBack":
            page = context.run_recognition("WorkQuotaPage", image)
            previous = session.work_probe
            session.work_probe = session.work_business = None
            if not page or not page.hit:
                return None
            active = context.run_recognition("WorkQuotaActive", image)
            inactive = context.run_recognition("WorkQuotaInactive", image)
            value = pass_status(active=bool(active and active.hit), inactive=bool(inactive and inactive.hit))
            session.work_probe = value
            if value is None or previous is not value:
                return None
            session.work_business = value
            return list(page.box)
        state = session.dispatch
        if state is None:
            return None
        state.guard()
        if name in ("WorkAllRunning", "WorkAllReceipt"):
            rows = read_rows(image)
            if state.observe(rows, has_trailing_partial(image, rows)) and state.verify_all(
                    rows, idle=name == "WorkAllRunning"):
                return [0, 216, 720, 944]
            return None
        if name == "DispatchQuickList":
            rows = read_rows(image)
            if rows and (state.limit == "all" or not has_trailing_partial(image, rows)) and state.batch_matches(rows):
                return [0, 216, 720, 944]
            return None
        if name == "DispatchQuickPanel":
            # 调用方同帧已检验面板、系统勾选和按钮。跨服日、状态丢失或超额均不提交。
            return [0, 0, 720, 1280] if state.batch_allowed() else None
        if name.startswith("DispatchPick") and name != "DispatchPickOpen":
            if state.phase != "forming" or state.picker is None:
                return None
            return state.picker.check(name, image, monotonic())
        if name in ("DispatchScan", "DispatchOpenRow"):
            rows = read_rows(image)
            if name == "DispatchScan":
                if state.observe(rows, has_trailing_partial(image, rows)):
                    state.tail = trailing_sample(image, rows) if state.trailing_partial else None
                    return [0, 216, 720, 944]
                return None
            if not rows or any(row.status == "unknown" for row in rows):
                return None
            row = state.row_for_click(rows)
            if row:
                state.crop = crop_reward(image, row.top)
                x, y = row.click
                return [x - 3, y - 3, 6, 6]
            return None

        read = text_reader(context, image, 0.66) if context is not None else None

        def condition(roi):
            if read:
                for model in ("", "ko_kr"):
                    value = parse_condition(read(roi, model))
                    if value is not None:
                        return value
            return None

        # 概率只在离线样本中统计。派遣使用任务条件、实际队员和黄绿两种加成。
        team = read_team(image, condition, preview=False)
        if not team or state.crop is None or not matches_reward(state.crop, image):
            return None
        if state.target is None or team.formed is None:
            return None
        if name == "DispatchEmpty" and (state.phase != "open" or team.formed):
            return None
        if (name == "DispatchEmpty" and read and not state.quick and (state.prefix or state.goal - state.running > 1)
                and state.target not in state.categories):
            if category := read_category(read):
                state.categories[state.target] = category
        if (name in ("DispatchFilled", "DispatchSubmit") and state.picker is not None
                and not state.picker.matches_detail(image)):
            return None
        if name == "DispatchFilled" and not state.observe_formation(team, monotonic()):
            return None
        if team.need.kind is None or team.need.count is None:
            # 未收录条件只比本行、本次成队状态下的局部图。多次重开仍复核原图。
            key = (state.target, team.formed)
            patch = condition_patch(image)
            if patch is None:
                return None
            previous = state.unknown_conditions.get(key)
            if previous is None:
                if name not in ("DispatchEmpty", "DispatchFilled"):
                    return None
                state.unknown_conditions[key] = patch
            elif condition_similarity(previous, patch) < 0.98:
                return None
        if name == "DispatchCanLeave":
            if (state.shifts and state.phase == "forming" and state.picker and state.picker.route == CANCEL
                    and state.picker.confirmed and team == state.team and team.formed is False):
                state.finish_cancel()
            if state.phase == "leaving" and team == state.team:
                return [0, 0, 720, 1280]
        elif name in ("DispatchPickOpen", "DispatchFormAllowed"):
            if state.phase == "forming" and team == state.team and team.formed is False:
                if name == "DispatchPickOpen":
                    if state.picker and not state.picker.route:
                        return [135, 720, 6, 6]
                elif state.picker is None:
                    return [191, 1188, 153, 46]
                elif not state.shifts and state.picker.confirmed and state.picker.route == CANCEL:
                    # 已取消选人且原任务的空队页已恢复，才允许使用一次系统编队。
                    state.picker = None
                    state.note("未确认自选组合，改由本项系统编队，仍须实际绿字")
                    return [191, 1188, 153, 46]
        elif name == "DispatchSubmit":
            if team == state.team and state.arm_receipt(team):
                return [376, 1188, 153, 46]
        elif name in ("DispatchEmpty", "DispatchFilled"):
            state.team = team
            return [87, 607, 546, 230]
        return None

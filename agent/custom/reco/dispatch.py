"""把打工单帧判据转为框架识别框。"""

from time import monotonic

from maa.custom_recognition import CustomRecognition
from maa.pipeline import JOCR

from work.readouts import parse_condition

from utils.session import session_of
from utils.status import Status
from work.vision import (
    condition_patch, condition_similarity, crop_reward, has_trailing_partial,
    matches_reward, read_rows, read_team,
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
        state = session.dispatch
        if state is None:
            return None
        state.guard()
        if name == "DispatchQuickList":
            rows = read_rows(image)
            if rows and not has_trailing_partial(image, rows) and state.batch_matches(rows):
                return [0, 216, 720, 944]
            return None
        if name == "DispatchQuickPanel":
            # 调用方同帧已检验面板、系统勾选和按钮。跨服日、状态丢失或超额均不提交。
            return [0, 0, 720, 1280] if state.batch_allowed() else None
        if name in ("DispatchScan", "DispatchOpenRow"):
            rows = read_rows(image)
            if name == "DispatchScan":
                if state.observe(rows, has_trailing_partial(image, rows)):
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

        def condition(roi):
            if context is None:
                return None
            for model in ("", "ko_kr"):
                param = JOCR(expected=[], roi=roi, model=model, threshold=0.66, only_rec=True)
                result = context.run_recognition_direct("OCR", param, image)
                if result and result.hit and len(result.filtered_results) == 1:
                    value = parse_condition(result.filtered_results[0].text)
                    if value is not None:
                        return value
            return None

        team = read_team(image, condition)
        if not team or state.crop is None or not matches_reward(state.crop, image):
            return None
        if state.target is None or team.formed is None:
            return None
        if name == "DispatchEmpty" and (state.phase != "open" or team.formed):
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
            if state.phase == "leaving" and team == state.team:
                return [0, 0, 720, 1280]
        elif name == "DispatchFormAllowed":
            if state.phase == "forming" and team == state.team and team.formed is False:
                return [191, 1188, 153, 46]
        elif name == "DispatchSubmit":
            if team == state.team and state.arm_receipt(team):
                return [376, 1188, 153, 46]
        elif name in ("DispatchEmpty", "DispatchFilled"):
            state.team = team
            return [87, 607, 546, 230]
        return None

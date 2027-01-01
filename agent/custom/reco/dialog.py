"""只处理同一帧里的候选归属。弹窗识别、全屏匹配和点击均使用 Pipeline。"""

from __future__ import annotations

from maa.custom_recognition import CustomRecognition

from utils.dialog import single_cancel


class DialogCancel(CustomRecognition):
    name = "Flow.DialogCancel"

    def analyze(self, context, argv):
        result = context.run_recognition("DialogCancelAnywhere", argv.image)
        if not result or not result.hit:
            return None
        frame = list(argv.roi)
        box = single_cancel(frame, (r.box for r in result.filtered_results))
        if box:
            return self.AnalyzeResult(box=box, detail={"dialog": frame})
        return None

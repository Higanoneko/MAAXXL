"""用整张 720×1280 证据截图重建局部图标，量取 RGB 和模板分数。"""

import cv2
import numpy as np

from tools.measure.quests import IMAGES, crop, read


def rebuild(evidence, directory, crops, write=False):
    if write:
        directory.mkdir(parents=True, exist_ok=True)
    for name, (stem, rect) in crops.items():
        frame = read(evidence / f"{stem}.png" if isinstance(stem, str) else stem)
        if frame.shape[:2] != (1280, 720):
            raise ValueError(stem)
        pixels = crop(frame, rect)
        target = directory / f"{name}.png"
        if write and not cv2.imwrite(str(target), pixels):
            raise OSError(target)
        if not np.array_equal(pixels, read(target)):
            raise ValueError(f"图标与原图像素不符 {target}")


def measure(frame, nodes):
    """按 Pipeline 的方法量取各局部模板和 RGB 面积，不把反例处理为正例。"""
    result = {}
    for name, node in nodes.items():
        reco = node.get("recognition", {})
        param = reco.get("param", {})
        if reco.get("type") not in ("ColorMatch", "TemplateMatch"):
            continue
        region = crop(frame, param["roi"])
        if reco["type"] == "ColorMatch":
            assert param["method"] == 4 and param["connected"] is False
            low, high = (tuple(param[key][::-1]) for key in ("lower", "upper"))
            result[name] = cv2.countNonZero(cv2.inRange(region, low, high))
        else:
            assert param["method"] == 10001
            scores = (cv2.matchTemplate(region, read(IMAGES / template), cv2.TM_SQDIFF_NORMED)
                      for template in param["template"])
            result[name] = round(max(1 - float(values.min()) for values in scores), 6)
    return result

"""对一张已取得的画面执行只读判断。这里不取新帧，也不跨帧缓存命中。"""

from __future__ import annotations

from operator import index

from .params import load_params


def matcher(context, image):
    """将本次回调的图像绑定到命名识别。未命中的结果不能拿来计算坐标。"""
    def hit(node):
        result = context.run_recognition(node, image)
        return result if result and result.hit else None

    return hit


def single_text(result) -> str:
    """只接受一个已命中的 OCR 候选，保留原文，由各业务决定如何解析。"""
    if not result or not result.hit or len(result.filtered_results) != 1:
        return ""
    return result.filtered_results[0].text


def _region(image, roi):
    try:
        x, y, w, h = map(index, roi)
    except (TypeError, ValueError):
        return None
    height, width = image.shape[:2]
    if 0 <= x < x + w <= width and 0 <= y < y + h <= height:
        return x, y, w, h
    return None


def local_ocr(context, image, roi, **settings):
    """只传本帧内完整的正坐标区域。保留模型、单行模式和所有候选，框相对裁图。"""
    from maa.pipeline import JOCR

    region = _region(image, roi)
    if not region or any(settings.get("roi_offset", ())):
        return None
    x, y, w, h = region
    params = JOCR(roi=(0, 0, w, h), **settings)
    return context.run_recognition_direct("OCR", params, image[y:y+h, x:x+w])


def node_text(context, image, name, *, locate=None):
    """复用当前任务的单行 OCR 节点。按原 ROI 裁图，仅调整坐标，保留正则和模型。"""
    node = context.get_node_data(name) or {}
    recognition = node.get("recognition", {})
    params = recognition.get("param", {})
    region = _region(image, params.get("roi"))
    if (recognition.get("type") != "OCR" or not params.get("only_rec") or not region
            or any(params.get("roi_offset", ())) or params.get("condition") or params.get("color_filter")
            or node.get("inverse") or not node.get("enabled", True)):
        return ""
    x, y, w, h = region
    if locate:
        found = _region(image, locate(image, region))
        if not found:
            return ""
        a, b, width, height = found
        if not (x <= a and y <= b and a + width <= x + w and b + height <= y + h):
            return ""
        x, y, w, h = found
    patch = {name: {"recognition": {"param": {"roi": [0, 0, w, h]}}}}
    return single_text(context.run_recognition(name, image[y:y+h, x:x+w], patch)).strip()


def screen_box(roi, box):
    """局部识别框还原到原图坐标，不更改框架的原始结果。"""
    x, y, w, h = map(int, box)
    return int(roi[0]) + x, int(roi[1]) + y, w, h


def text_reader(context, image, confidence: float | None = None):
    """单行读取要求唯一命中，业务层可以逐框指定模型与置信度。"""
    def read(roi, model="", threshold=confidence):
        if threshold is None:
            raise ValueError("单行读取缺少识别阈值")
        return single_text(local_ocr(context, image, roi, model=model, threshold=threshold, only_rec=True))

    return read


def custom_detail(reco_detail) -> dict:
    """取上游 Custom 识别返回的 detail。

    实测 `recognition: Custom` 的识别结果里 `best` 为 null、`detail` 落在 `all[0]`
    （框架按算法类型解析结果，Custom 没有对应的 `best_result`），因此三条路径都要试：
    `best_result.detail` → `raw_detail.best.detail` → `raw_detail.all[0].detail`。
    """
    best = getattr(reco_detail, "best_result", None)
    parsed = load_params(getattr(best, "detail", None))
    if parsed:
        return parsed

    raw = getattr(reco_detail, "raw_detail", None) or {}
    if not isinstance(raw, dict):
        return {}
    best_node = raw.get("best")
    if isinstance(best_node, dict):
        parsed = load_params(best_node.get("detail"))
        if parsed:
            return parsed
    for node in raw.get("all") or []:
        if isinstance(node, dict):
            parsed = load_params(node.get("detail"))
            if parsed:
                return parsed
    return {}

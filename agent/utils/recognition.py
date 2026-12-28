"""对一张已取得的画面执行只读判断。这里不取新帧，也不跨帧缓存命中。"""

from __future__ import annotations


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

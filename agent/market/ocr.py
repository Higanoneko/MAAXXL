"""市集 OCR 只传当前帧内的识别区域，价格条坐标在这里换回屏幕坐标。"""

from __future__ import annotations

from utils.recognition import local_ocr, screen_box

from .infra.text import Token


def _recognize(context, image, roi, expected, threshold, model=""):
    detail = local_ocr(context, image, roi, expected=expected, threshold=threshold, model=model)
    return detail.filtered_results if detail and detail.hit else ()


def read_lines(context, image, roi, *, model="") -> list[str]:
    """面板标题、数量和金额只使用原始文字，保留全部候选。"""
    return [str(r.text) for r in _recognize(context, image, roi, [".+"], 0.90, model)]


def read_tokens(context, image, roi, expected, threshold, *, model="") -> list[Token]:
    """货架上的价格仍按绝对坐标分格，并排除左侧币种图标。"""
    tokens = []
    for result in _recognize(context, image, roi, expected, threshold, model):
        text, box = getattr(result, "text", None), getattr(result, "box", None)
        if text and box is not None:
            tokens.append(Token(str(text), screen_box(roi, box)))
    return tokens

"""同一帧上判定取消候选归属。运行时和离线量取使用同一套边界。"""

from __future__ import annotations


def inside_cancel_area(frame, box) -> bool:
    """白色取消按钮的折角必须完整落在当前弹框左半边。"""
    x, y, width, height = frame
    left, top, w, h = box
    return x <= left < left + w <= x + width // 2 and y <= top < top + h <= y + height


def single_cancel(frame, boxes):
    """有且仅有一个候选时才返回，任何歧义均不代点。"""
    inside = [tuple(box) for box in boxes if inside_cancel_area(frame, box)]
    return inside[0] if len(inside) == 1 else None

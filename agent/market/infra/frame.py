"""「两帧是不是同一屏内容」的判据（纯函数，无框架依赖）。

用于滑动浏览的「已到底」：滑一次之后再过一次，若商品区**内容**没变，就是到底了。

**不用画面哈希**：哈希会被游戏内的倒计时、动效与加载遮罩干扰，一次假阳/假阴就会让调用方
多滑或少滑一屏。这里只比较**商品区那一块矩形**内的像素，并要求差异像素比例低于阈值。
调用方必须连续两次得到 True 才允许判定到底——单次「这屏和上屏一样」在滑动惯性或回弹
还没结束时是假阳性（实测过）。
"""

from __future__ import annotations

# 两帧商品区差异像素比例低于它才算重复。实测同一屏连续两帧的差异 < 0.005，
# 而滑过一屏之后 > 0.30，中间空档很大。
DEFAULT_BOTTOM_THRESHOLD = 0.02

# 单个像素算不算「变了」：三通道绝对差之和超过它才算。
PIXEL_DELTA = 30


def crop(image, roi: tuple[int, int, int, int]):
    """取一块矩形（越界自动裁剪）；整块落在画面外时返回 None。"""
    if image is None:
        return None
    height, width = image.shape[:2]
    x, y, w, h = roi
    x0, x1 = max(0, x), min(width, x + w)
    y0, y1 = max(0, y), min(height, y + h)
    if x1 <= x0 or y1 <= y0:
        return None
    return image[y0:y1, x0:x1]


def same_region(previous, current, *, threshold: float = DEFAULT_BOTTOM_THRESHOLD) -> bool:
    """两块矩形是不是「内容重复」。形状不同直接判 False（画面尺寸变了就不是同一屏）。"""
    import numpy as np

    if previous is None or current is None:
        return False
    if previous.shape != current.shape:
        return False
    diff = np.abs(previous.astype(np.int16) - current.astype(np.int16)).sum(axis=2)
    changed = float((diff > PIXEL_DELTA).mean())
    return changed <= threshold

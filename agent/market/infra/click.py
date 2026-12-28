"""商品格几何（纯函数，无框架依赖）。

市集的商品格按行排列，**每行格数随设备布局变化**（模拟器常见 5 格、手机常见 4 格）。
因此这里不放任何「第 N 格」的位置常量，只放两件与布局无关的事：

1. 由 OCR 得到的商品名框推出该格的点击点——`cell_center_from_name`；
2. 在商品名下方的一小条带里，用「与中位色的差异」找图标质心——`refine_by_icon`。

两者都以 720 短边为基准，数值来自 `DevDocs/evidence/daily-market/`
下的实机截图（量取脚本见 `tools/measure/market.py`）。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# 商品名框中心 → 格子点击点的实测偏移（720 基准，模拟器每行 5 格）。
#
# 纵向上可点的范围是一整格：从图标上沿到价格行。实测图标像素覆盖商品名框下沿
# +0~+85（第一行 547~645），价格行在 +49~+70，因此「商品名框中心 + 49」落在
# 格中央，与图标质心的实测偏差不超过 35px（格子高约 170px）。
ICON_DX = 4
ICON_DY = 49

# 图标质心的候选条带：从商品名框上沿往下取这么一段。
# 下界 26 在商品名下方，上界 40 在价格行上方——实测该条带内只有图标，不含文字。
# 注意质心是对条带内「与中位色不同」的全部像素求的，因此比视觉中心高约 15px。
ICON_BAND_TOP = 26
ICON_BAND_BOTTOM = 40

# 图标条带内「与中位色的差异」阈值（RGB 三通道差值之和）。
ICON_COLOR_DISTANCE = 60

# 质心与偏移估算的最大容许偏差：超过它说明条带里混进了别的东西（弹窗、动效），
# 此时退回偏移估算，而不是采信一个被污染的质心。实测两种取值的偏差最大约 33px
# （第一行），格子高约 170px，因此 45 既放得下真实偏差，又挡得住混进来的东西。
REFINE_TOLERANCE = 45


@dataclass(frozen=True)
class Cell:
    """一个商品格的点击点。"""

    x: int
    y: int
    source: str  # "icon" = 图标质心， "offset" = 商品名框偏移


def cell_center_from_name(name_box: tuple[int, int, int, int]) -> tuple[int, int]:
    """由商品名 OCR 框推格子点击点（商品名框在格内位置固定）。"""
    x, y, w, h = name_box
    return x + w // 2 + ICON_DX, y + h // 2 + ICON_DY


def refine_by_icon(
    image: np.ndarray,
    name_box: tuple[int, int, int, int],
    *,
    min_pixels: int = 120,
) -> tuple[int, int] | None:
    """在商品名下方条带里找图标质心；像素太少（图标被裁切/遮挡）时返回 None。

    用「与条带中位色的差异」而不是固定背景色：格子的底色随商品稀有度与折扣变化，
    固定色会在换一批商品后失效。
    """
    height, width = image.shape[:2]
    x, y, w, h = name_box
    x0, x1 = max(0, x), min(width, x + w)
    y0, y1 = max(0, y + ICON_BAND_TOP), min(height, y + ICON_BAND_BOTTOM)
    if x1 <= x0 or y1 <= y0:
        return None

    band = image[y0:y1, x0:x1].astype(np.int16)
    median = np.median(band.reshape(-1, 3), axis=0)
    mask = np.abs(band - median).sum(axis=2) > ICON_COLOR_DISTANCE
    ys, xs = np.nonzero(mask)
    if len(xs) < min_pixels:
        return None
    return x0 + int(round(float(xs.mean()))), y0 + int(round(float(ys.mean())))


def locate_cell(image: np.ndarray, name_box: tuple[int, int, int, int]) -> Cell:
    """先按实测偏移估算，再用图标质心精修。"""
    cx, cy = cell_center_from_name(name_box)
    refined = refine_by_icon(image, name_box)
    if refined is None:
        return Cell(cx, cy, "offset")
    if abs(refined[0] - cx) > REFINE_TOLERANCE or abs(refined[1] - cy) > REFINE_TOLERANCE:
        return Cell(cx, cy, "offset")
    return Cell(refined[0], refined[1], "icon")

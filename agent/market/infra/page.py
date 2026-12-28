"""旧版市集页面量取辅助。

每日市集当前通过 Pipeline 的 DailyMarketPageReady 同帧核对购物袋与选中页签。
残留购买面板交由公共导航处理，选品识别不再调用此处的点击或标题 OCR。
"""

from __future__ import annotations

import time

import numpy as np

# 购买面板底部「购买数量」滑条的 ROI 与颜色（720 基准）。
# 实测（`tools/measure/market.py panel`，证据见 `DevDocs/evidence/daily-market/panel-quantity-*.png`）：
# 数量 1/5 时该区间绿色 0 像素，数量 5/5（到上限）时 4019 像素；商品网格态 0 像素。
# 因此「这一条是绿的」= 购买面板正开着。阈值取 1200，两侧余量都很大。
QUANTITY_ROI = (200, 700, 320, 20)
QUANTITY_LOWER = np.array([0, 200, 120])
QUANTITY_UPPER = np.array([90, 255, 200])
QUANTITY_MIN = 1200

# 面板「取消」按钮的中心（720 基准，实测底色框 [210,785,126,47]，文字框中心 (259,808)）。
CANCEL_POINT = (259, 809)
# 点「取消」之后给面板消失留的时间。
CLOSE_WAIT = 0.6


def panel_quantity_green(image: np.ndarray, roi: tuple[int, int, int, int] = QUANTITY_ROI) -> int:
    """数出 ROI 内的绿色像素。

    注意通道：MaaFramework 交给 Custom 的图像是 **BGR**，而颜色区间是按 RGB 定的，
    因此这里比较前要反过来取通道。
    """
    height, width = image.shape[:2]
    x, y, w, h = roi
    x0, x1 = max(0, x), min(width, x + w)
    y0, y1 = max(0, y), min(height, y + h)
    if x1 <= x0 or y1 <= y0:
        return 0
    region = image[y0:y1, x0:x1][..., ::-1].astype(np.int16)
    mask = np.all((region >= QUANTITY_LOWER) & (region <= QUANTITY_UPPER), axis=-1)
    return int(mask.sum())


def panel_open(image: np.ndarray) -> bool:
    return panel_quantity_green(image) >= QUANTITY_MIN


def close_panel(context, status, *, wait: float = CLOSE_WAIT) -> bool:
    """关掉残留的购买面板。仅当面板确实开着时才点击，避免在网格上盲点。

    仅保留给历史调用方。此函数会直接点击，不能从识别回调调用。
    """
    image = context.tasker.controller.cached_image
    if not panel_open(image):
        return False

    status.warn("检测到残留的购买面板，先关掉它再识别商品")
    context.tasker.controller.post_click(*CANCEL_POINT).wait()
    time.sleep(wait)
    return True


def on_page(context, image, anchor: str, roi: tuple[int, int, int, int]) -> bool:
    """页面身份判据。上一代实测过在错误市集按商品名命中同名商品的后果。"""
    from maa.pipeline import JOCR

    detail = context.run_recognition_direct("OCR", JOCR(expected=[anchor], roi=roi), image)
    return bool(detail is not None and detail.hit)

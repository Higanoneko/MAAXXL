"""商品格几何的单元测试。

期望值是**在同一张实机截图上量出来的两个数**：

- `ICON`：`refine_by_icon` 在商品名下方条带里算出的图标质心；
- `OFFSET`：`cell_center_from_name` 按实测偏移算出的点。

两者只差几像素，互相印证；条带被裁切时（例如图标被弹窗遮住）必须退化为 OFFSET，
而不是返回一个随机点。

商品名框取自 `tests/fixtures/market-grid-ocr.json`（对同一张图的真实 OCR 结果），
量取脚本是 `tools/measure/market.py grid`。
"""

from __future__ import annotations

import pytest
import numpy as np
from PIL import Image

from tests import DAILY_MARKET as EVIDENCE
from market.infra.click import ICON_DX, ICON_DY, Cell, cell_center_from_name, locate_cell, refine_by_icon

# (说明, 商品名 OCR 框, 图标质心, 按偏移估算的点)
# 商品名框取自 tests/fixtures/market-grid-ocr.json（对该图的真实 OCR 结果）。
MEASURED = [
    ("第一行第一格 特卖型录", (40, 539, 66, 22), (72, 568), (77, 599)),
    ("第一行第二格 能量大满罐", (177, 541, 79, 19), (213, 569), (220, 599)),
    ("第二行第一格 银酒铃", (47, 726, 51, 21), (72, 754), (76, 785)),
    ("第二行第二格 金酒铃", (190, 726, 51, 21), (215, 754), (219, 785)),
    ("第三行第一格 培欲房卡", (40, 911, 66, 21), (73, 940), (77, 970)),
    ("第三行第四格 入门营养惊喜包", (446, 912, 111, 20), (500, 943), (505, 971)),
]

# 两种取值都落在同一格内：实测格子高约 170px、宽约 136px。
CLICKABLE_BAND = 40


def grid_image() -> np.ndarray:
    return np.array(Image.open(EVIDENCE / "market-grid-20260918.png").convert("RGB"))


def test_offset_estimate_matches_the_measured_offset():
    for label, box, _icon, offset in MEASURED:
        assert cell_center_from_name(box) == offset, label


@pytest.mark.evidence
def test_icon_centroid_refines_to_the_measured_center():
    image = grid_image()
    for label, box, icon, _offset in MEASURED:
        refined = refine_by_icon(image, box)
        assert refined is not None, label
        assert abs(refined[0] - icon[0]) <= 2 and abs(refined[1] - icon[1]) <= 2, (label, refined)


@pytest.mark.evidence
def test_both_estimates_land_inside_the_clickable_cell():
    """质心与偏移估算必须彼此接近：差得远就说明其中一个是错的。"""
    image = grid_image()
    for label, box, icon, offset in MEASURED:
        cell = locate_cell(image, box)
        assert isinstance(cell, Cell)
        assert cell.source == "icon", label
        assert abs(cell.x - icon[0]) <= 2 and abs(cell.y - icon[1]) <= 2, (label, cell)
        assert abs(offset[1] - icon[1]) <= CLICKABLE_BAND, (label, offset, icon)


def test_the_measured_offset_is_a_constant_shift_from_the_name_box():
    """`ICON_DX` / `ICON_DY` 是商品名框中心到点击点的实测偏移；逐格复算应当一致。"""
    for label, box, _icon, offset in MEASURED:
        cx = box[0] + box[2] // 2
        cy = box[1] + box[3] // 2
        assert offset[0] - cx == ICON_DX, label
        assert offset[1] - cy == ICON_DY, label


def test_refine_gives_up_when_the_band_has_no_icon():
    """图标被裁切或条带几乎单色时必须放弃精修，而不是返回一个随机的点。"""
    flat = np.full((1280, 720, 3), 60, dtype=np.uint8)
    assert refine_by_icon(flat, (100, 500, 60, 20)) is None
    # 退化为实测偏移，而不是失败
    cell = locate_cell(flat, (100, 500, 60, 20))
    assert cell.source == "offset"
    assert (cell.x, cell.y) == cell_center_from_name((100, 500, 60, 20))

"""打工市集的可见行、滑动后残留的半行及只读清单。"""

from dataclasses import replace

import numpy as np

from .art import match_cell_art
from .infra.layout import BORDER_LUM_MIN, BORDER_SAT_MIN, DIVIDER_MIN_COVERAGE, GridLayout
from .infra.text import ZONE_WORK
from .items import OCR_EXPECTED, MarketItem, Ocr, cell_regions, price_number_min_x, read_price


# 62/63 两帧的商品区，和每日市集的徽标搜索范围相同。上方的倒计时条会盖住首行。
GRID_TOP = 410
GRID_BOTTOM = 1126
BOTTOM_MARGIN = 10  # 63 的最后一行边框比估算底部低 7px，去掉这段误差


def visible_layout(layout: GridLayout) -> GridLayout:
    """只保留能同时看到美术和价格的整行，去掉末页上端被横幅遮住的半行。"""
    cells, tops = [], []
    for row, anchor in enumerate(layout.price_tops):
        band = layout.row_cells(row)
        if band and all(GRID_TOP <= c.y and c.y + c.h <= GRID_BOTTOM for c in band):
            cells.extend(replace(c, row=len(tops)) for c in band)
            tops.append(anchor)
    return replace(layout, cells=cells, price_tops=tops)


def trailing_border_width(image: np.ndarray, layout: GridLayout) -> int:
    """下一排的横描边仍在画面下方时，两次清单相同也不能证明到底。"""
    start = max(c.y + c.h for c in layout.cells) + BOTTOM_MARGIN
    band = image[start:GRID_BOTTOM]
    if not band.size:
        return 0
    border = (band.mean(axis=2) > BORDER_LUM_MIN) & (np.ptp(band, axis=2) > BORDER_SAT_MIN)
    return int(border.sum(axis=1).max())


def has_unread_row(image: np.ndarray, layout: GridLayout) -> bool:
    return trailing_border_width(image, layout) >= layout.col_pitch * DIVIDER_MIN_COVERAGE


def describe_work_item(image, layout, item: MarketItem, *, preview: bool, ocr: Ocr, threshold: float):
    """只修正清单上的显示，不改授权商品名、原始单价、币种和售罄判据。"""
    if item.sold_out and not (item.name or item.raw_text):
        art = match_cell_art(image, layout, item.cell, sold_out=True)
        if art.name:
            return replace(item, raw_text=art.name, name_source="sold-out-template")
    if preview and not item.sold_out and item.zone == ZONE_WORK and item.price is None:
        # 63 的精华原框把右侧边框认成了 ]。预览将右侧收进 4px，再按原规则完整解析。
        x, y, w, h = cell_regions(image, layout, item.cell)[1]
        if w > 4:
            box = (x, y, w - 4, h)
            price = read_price(
                ocr(box, OCR_EXPECTED, threshold),
                price_box=box,
                price_min_x=price_number_min_x(box, item.cell),
            )
            return replace(item, preview_price=price)
    return item

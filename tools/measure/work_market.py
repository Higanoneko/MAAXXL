"""只读复核打工市集完整商品行、画面下沿、已售完图案和末行价格。"""

import sys

import numpy as np

from tools.paths import EVIDENCE, ROOT

sys.path.insert(0, str(ROOT / "agent"))

from market.art import match_cell_art
from market.infra.grid import visible_layout
from market.infra.layout import detect_layout, has_unread_row, trailing_border_width
from market.items import cell_regions
from tools.measure.market_payments import ocr
from tools.probe_pipeline import DEFAULT_RESOURCE, LoggingLevelEnum, OfflineController, Tasker, load_bundle, read_frame


LIVE = EVIDENCE / "assistant-20261226"


def main():
    old = read_frame(EVIDENCE / "work-market-20261226/historical-work.png")
    top = read_frame(LIVE / "62-work-top.png")
    bottom = read_frame(LIVE / "63-work-bottom.png")
    for label, frame in (("历史首屏", old), ("当前首屏", top), ("当前末屏", bottom)):
        original = detect_layout(frame)
        layout = visible_layout(original)
        print(label, "格顶", [c.y for c in original.cells if not c.col],
              "可用价格上沿", layout.price_tops, "尾部最大亮边宽度", trailing_border_width(frame, layout),
              "仍有商品", has_unread_row(frame, layout))
    layout = visible_layout(detect_layout(top))
    for pos in (2, 8):
        cell = layout.cells[pos - 1]
        end = layout.row_price_top(cell.row) - round(35 * layout.card_scale)
        roi = np.s_[cell.y:end, cell.x:cell.x + cell.w]
        mask = old[roi] > 96
        ratio = float(np.median(top[roi][mask] / old[roi][mask]))
        match = match_cell_art(top, layout, cell, sold_out=True)
        print(f"售罄 #{pos} 亮像素比 {ratio:.4f}，{match.name} {match.score:.4f}，次高 {match.runner_up:.4f}")

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    controller, tasker = OfflineController(), Tasker()
    controller.frame = bottom
    if not controller.post_connection().wait().succeeded or not tasker.bind(resource, controller):
        raise RuntimeError("离线控制器绑定失败")
    layout = visible_layout(detect_layout(bottom))
    cell = layout.row_cells(layout.rows - 1)[0]
    x, y, w, h = cell_regions(bottom, layout, cell)[1]
    for trim in (0, 4):
        roi = (x, y, w - trim, h)
        print("价格框", roi, ocr(tasker, bottom, roi))


if __name__ == "__main__":
    main()

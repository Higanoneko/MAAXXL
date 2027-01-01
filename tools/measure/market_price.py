"""按货架行和单格两种方法量取价格框及数字 ROI。传 --out 新目录可导出对照裁图。

    .venv/Scripts/python.exe -m tools.measure.market_price [截图] [--out debug/price-bars]

基线图 market-grid-training.png 的第一格左上角为 (13, 437)，列周期 143，格高 168。
亮分隔条在 y=562..570，价格框 x=18..129、y=572..596。三行上沿为 572、757、943。
框的上沿相对格顶偏移 135，按列周期缩放。格高受边缘遮挡影响，不能拿它推算价格框。
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import cv2
import numpy as np

from tools.paths import EVIDENCE, ROOT

sys.path.insert(0, str(ROOT / "agent"))
from market.infra.layout import detect_layout
from market.infra.price import find_price_bar, price_text_roi


def inspect(image: np.ndarray, output: Path | None = None) -> int:
    layout = detect_layout(image[:, :, ::-1])
    print(layout.summary(), "行锚点", layout.price_tops)
    if output:
        output.mkdir(parents=True, exist_ok=False)
    found = 0
    for i, cell in enumerate(layout.cells, 1):
        anchor = layout.row_price_top(cell.row)
        bar = find_price_bar(image, cell, price_top=anchor)
        single = find_price_bar(image, cell)
        location = f"#{i:02} r{cell.row}c{cell.col} 格顶 ({cell.x}, {cell.y})"
        if not bar.found:
            print(location, "未找到价格框")
            continue
        found += 1
        text = price_text_roi(bar, cell)
        print(location, "价格框", bar.box, "数字 ROI", text,
              "单格复核", single.box if single.found else "未命中", f"覆盖率 {bar.coverage:.3f}")
        if output:
            for kind, (x, y, width, height) in (("bar", bar.box), ("text", text)):
                crop = image[y:y + height, x:x + width]
                ok, encoded = cv2.imencode(".png", crop)
                if not ok:
                    raise OSError(f"无法导出 {location} 的 {kind}")
                encoded.tofile(output / f"{i:02}_{kind}.png")
    print(f"已定位 {found}/{len(layout.cells)} 格的价格框")
    return found


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, nargs="?", default=EVIDENCE / "daily-market/market-grid-training.png")
    parser.add_argument("--out", type=Path, help="导出对照图的全新目录")
    args = parser.parse_args()
    frame = cv2.imdecode(np.fromfile(args.image, dtype=np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        parser.error(f"读不到截图 {args.image}")
    raise SystemExit(0 if inspect(frame, args.out) else 1)

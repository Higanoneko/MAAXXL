#!/usr/bin/env python3
"""按**颜色分界**在商品格内定位价格框（用户定稿的做法）。

## 为什么不用格高

价格框**包含在商品框内部**，两者颜色有明显分界：商品框是稀有度描边色（绿/蓝/紫/金），
价格框是深色底（实测 `rgb(38,40,35)`），中间隔着描边线。因此边界可以直接从颜色跳变读出来，
**不需要知道格高**——这一点很关键，因为检测出的格高并不稳定（旧实现给出 198 / 180 / 192），
任何按格高取比例的做法都会飘。

## 实测标定

第 1 格（列相位 x=13、商品框 y 437..604、143×168）逐像素量到：

| 边界 | 绝对 | 相对商品框左上 |
| --- | --- | --- |
| 商品框上沿 | y 437 | 0 |
| 亮分隔条 | y 562..570 | +125 |
| 价格框上沿 | y 572 | **+135**（= 列周期 143 × 0.943） |
| 价格框下沿 | y 596 | +159（高 25）|
| 价格框左沿 | x 18 | +5 |
| 价格框右沿 | x 129 | +116 |
| 商品框下沿 | y 604 | +167 |

三行的**价格框上沿**恒为 572 / 757 / 943（相邻差 185、186），是画面里最稳的横向结构；
由它减「列周期 × `PRICE_TO_CELL_TOP_RATIO`（0.943）」得到商品框上沿 437 / 623 / 808，
与逐像素量到的一致（这张图是 5 列布局，列周期 143，所以偏移恰好是 135；
仍以检测到的列周期乘 0.943，避免把这个 135 当成无条件的绝对坐标）。

本脚本走的是**逐格输出**，用来目视核对；整行的锚定与判据复核见 `tools/measure/rows.py`。

    uv run python tools/price_box_by_color.py [图片]
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

from market.infra.layout import detect_layout  # noqa: E402
from market.infra.price import find_price_bar, price_text_roi  # noqa: E402


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else (
        ROOT / "DevDocs" / "evidence" / "daily-market" / "market-grid-training.png"
    )
    image = np.array(Image.open(path).convert("RGB"))
    layout = detect_layout(image)
    print(f"图片 {path.name}；{layout.summary()}")
    print(f"行锚点（价格框上沿）：{layout.price_tops}")
    print()
    print(f"{'编号':<5}{'行/列':<7}{'格左上':<14}{'价格框（绝对）':<22}{'相对格左上':<18}{'尺寸':>10}")
    for index, cell in enumerate(layout.cells, start=1):
        bar = find_price_bar(image, cell, price_top=layout.row_price_top(cell.row))
        if not bar.found:
            print(f"#{index:<4}r{cell.row}c{cell.col:<3}({cell.x},{cell.y})   未找到（可能是已售完）")
            continue
        x, y, w, h = bar.box
        tx, ty, tw, th = price_text_roi(bar, cell)
        print(
            f"#{index:<4}r{cell.row}c{cell.col:<3}({cell.x},{cell.y})"
            f"{'':<3}({x},{y}){'':<8}(+{x - cell.x},+{y - cell.y}){'':<6}{w}×{h}"
            f"   数字 ROI ({tx},{ty},{tw},{th})"
        )
    print()
    print("参考（第 1 格实测，5 列布局）：价格框上沿 y 572（相对 +135），x 18（相对 +5），112×25")
    return 0


if __name__ == "__main__":
    sys.exit(main())

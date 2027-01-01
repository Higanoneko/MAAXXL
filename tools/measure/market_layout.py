#!/usr/bin/env python3
"""复核「从截图检测商品格与排列方式」（`agent/market/infra/layout.py`）。

在一批不同排列的截图上跑检测，逐图打印检测到的行列数与格子矩形，并与目视核对的结果比对。

    uv run python tools/measure/market_layout.py [图片 ...]

不给参数时用仓库里的证据图。检测结果要求：

- 行列数与该图实际排列一致；
- 格子矩形落在实际格子上（相邻格中心间距 ≈ 格宽）；
- 受支持的 16:9、5 列基线不改任何参数。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))

from market.infra.layout import detect_layout  # noqa: E402

# (图片, 目视核对的 (行, 列))
CASES = [
    (ROOT / "DevDocs/evidence/daily-market/MarketItemColor_All.png", (3, 5)),
    (ROOT / "DevDocs" / "evidence" / "daily-market" / "market-grid-live.png", (3, 5)),
    (ROOT / "DevDocs" / "evidence" / "daily-market" / "zone-model-run1.png", (3, 5)),
    (ROOT / "DevDocs" / "evidence" / "daily-market" / "market-grid-20260918.png", (3, 5)),
]


def main() -> int:
    paths = [Path(arg) for arg in sys.argv[1:]]
    cases = [(path, None) for path in paths] if paths else CASES

    ok = True
    for path, expected in cases:
        if not path.is_file():
            print(f"跳过（不存在）：{path}")
            continue
        image = np.array(Image.open(path).convert("RGB"))
        layout = detect_layout(image)
        print(f"=== {path.name}")
        print(f"  {layout.summary()}")
        if layout.cells:
            row0 = layout.row_cells(0)
            centers = [cell.center[0] for cell in row0]
            print(f"  第 1 行各格中心 x：{centers}")
            if len(centers) > 1:
                print(f"  相邻中心间距：{[centers[i + 1] - centers[i] for i in range(len(centers) - 1)]}")
            print(f"  第 1 格矩形：({row0[0].x}, {row0[0].y}, {row0[0].w}, {row0[0].h})")
            print(f"  各行首格 y：{[layout.row_cells(r)[0].y for r in range(layout.rows)]}")
            print(f"  条带换算示例（徽标条带，相对格内 offset (0,8,60,45)）：{row0[0].rel((0, 8, 60, 45))}")
        if expected is not None:
            got = (layout.rows, layout.cols)
            hit = got == expected
            ok = ok and hit
            print(f"  期望 {expected} 实际 {got} {'OK' if hit else '✗'}")
        print()

    print("检测结果与目视核对一致" if ok else "存在不一致，见上面 ✗")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

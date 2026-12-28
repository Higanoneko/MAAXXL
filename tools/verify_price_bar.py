#!/usr/bin/env python3
"""复核「按颜色分界定位价格框」：把 15 格的价格框裁出来目视检查。

判据见 `agent/market/infra/price.py`。本脚本输出两件事：

1. 控制台表格：每格找到的价格框位置、高度、底色覆盖率，以及**两种定位路径**的对照
   （`hint` = 用 `layout.price_tops` 的行锚点；`self` = 单格按颜色自查）；
2. `debug_pricebar/` 下的裁剪图，供逐张目视确认（**这一步不能省**——
   之前按格高比例定位时，裁剪图一眼就看出第 1、2 行裁到了商品名）。

    uv run python tools/verify_price_bar.py [图片]
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

from market.infra.layout import detect_layout  # noqa: E402
from market.infra.price import find_price_bar, price_text_roi  # noqa: E402


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else (
        ROOT / "DevDocs" / "evidence" / "daily-market" / "market-grid-training.png"
    )
    screen = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if screen is None:
        raise SystemExit(f"读不到 {path}")
    layout = detect_layout(screen[:, :, ::-1])
    out = ROOT / "debug_pricebar"
    out.mkdir(exist_ok=True)

    print(f"图片 {path.name}；{layout.summary()}")
    print(f"行锚点（价格框上沿，来自全局颜色判据）：{layout.price_tops}")
    print()
    print(f"{'编号':<5}{'行':<4}{'锚点 y':<8}{'价格框 y/h':<14}{'覆盖率':>8}   {'单格自查 y/h':<14}说明")
    for index, cell in enumerate(layout.cells, start=1):
        anchor = layout.row_price_top(cell.row)
        bar = find_price_bar(screen, cell, price_top=anchor)
        self_bar = find_price_bar(screen, cell)
        note = "" if bar.found else "未找到（可能是已售完）"
        anchor_text = str(anchor) if anchor is not None else "—"
        box_text = f"{bar.box[1]}/{bar.box[3]}"
        self_text = f"{self_bar.box[1]}/{self_bar.box[3]}" if self_bar.found else "未命中"
        print(
            f"#{index:<4}{cell.row:<4}{anchor_text:<8}{box_text:<14}{bar.coverage:>8.3f}"
            f"   {self_text:<14}{note}"
        )
        if bar.found:
            x, y, w, h = bar.box
            cv2.imwrite(str(out / f"{index:02d}_bar.png"), screen[y : y + h, x : x + w])
            tx, ty, tw, th = price_text_roi(bar, cell)
            cv2.imwrite(str(out / f"{index:02d}_text.png"), screen[ty : ty + th, tx : tx + tw])

    print()
    print(f"裁剪图已写入 {out.relative_to(ROOT)}/（逐张目视确认价格框裁对了）")
    found = sum(
        1 for cell in layout.cells
        if find_price_bar(screen, cell, price_top=layout.row_price_top(cell.row)).found
    )
    print(f"按行锚点找到价格框 {found}/{len(layout.cells)} 格")
    return 0


if __name__ == "__main__":
    sys.exit(main())

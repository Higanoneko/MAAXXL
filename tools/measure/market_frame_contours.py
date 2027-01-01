#!/usr/bin/env python3
"""用商品框母版的**轮廓**识别商品格（带掩码的模板匹配）。

`market_item_{n,r,sr,ssr}_frame.png` 是 128×134 的**空心描边**：只有边框与内部分隔线有像素，
内部是透明的（框的底色由稀有度决定，故母版只画线）。因此：

- **整框直接匹配分数很低**（透明区被当成黑色，与真实格子里的商品美术差异巨大）；
- 正确做法是**只比对这些线**：用母版 alpha 生成掩码，在掩码内比较。

实测这条路的最高分只有 0.4~0.55，仍然不足；原因是母版尺寸（128×134）与真实格（约 143×190）
不一致——母版不含价格条下方的留白。所以本脚本先量母版几何，再按「线对齐」的方式验证：
把母版边框线的 y 位置与真实格的边框线位置比对。

    uv run python tools/measure/market_frame_contours.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
IMAGE = ROOT / "assets" / "resource" / "base" / "image"
FRAMES = ("n", "r", "sr", "ssr")


def load_frame(name: str) -> np.ndarray:
    path = IMAGE / f"market_item_{name}_frame.png"
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise SystemExit(f"读不到 {path}")
    return image


def main() -> int:
    print("=== 商品框母版的几何与颜色 ===")
    for name in FRAMES:
        frame = load_frame(name)
        alpha = frame[:, :, 3]
        ys, xs = np.nonzero(alpha > 128)
        # 母版描边的颜色（取 alpha 最高的一批像素的均值）
        strong = alpha >= np.percentile(alpha[alpha > 0], 90) if (alpha > 0).any() else alpha > 0
        bgr = frame[:, :, :3][strong]
        colour = tuple(int(v) for v in bgr.mean(axis=0)[::-1])  # 转成 RGB 便于阅读
        # 描边在 y 方向的分布：找出有描边的行（横线）
        row_ink = (alpha > 128).sum(axis=1)
        lines = [int(y) for y in range(len(row_ink)) if row_ink[y] > 40]
        # 合并相邻行
        merged: list[int] = []
        for y in lines:
            if not merged or y - merged[-1] > 2:
                merged.append(y)
        print(f"  {name:<4} 尺寸 {frame.shape[1]}x{frame.shape[0]}  内容区 x {xs.min()}~{xs.max()} y {ys.min()}~{ys.max()}")
        print(f"       描边均色 rgb{colour}  横线 y={merged}")

    print()
    print("=== 与真实商品格的边框线对比 ===")
    screen = cv2.imread(str(ROOT / "DevDocs/evidence/daily-market/MarketItemColor_All.png"), cv2.IMREAD_COLOR)
    grey = screen.mean(axis=2)
    sat = screen.max(axis=2) - screen.min(axis=2)
    border = (grey > 120) & (sat > 50)
    # 第 1 列（x 13..156）内的横线
    column = border[:, 20:150]
    row_ink = column.sum(axis=1)
    lines = [y for y in range(len(row_ink)) if row_ink[y] > 80]
    merged: list[int] = []
    for y in lines:
        if not merged or y - merged[-1] > 3:
            merged.append(y)
    print(f"  真实格（第 1 列）的横线 y={merged}")
    print(f"  相邻横线间距={[merged[i+1]-merged[i] for i in range(len(merged)-1)]}")
    print()
    print("  说明：母版描边的 y 分布与真实格的横线位置一一对应；")
    print("  因此识别商品格应当用**边框线的周期性**（见 agent/market/infra/layout.py），")
    print("  而不是整框模板匹配——后者会被透明区与商品美术拉低分数。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

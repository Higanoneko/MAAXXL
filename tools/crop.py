#!/usr/bin/env python3
"""放大裁剪 + 网格覆盖：在 720 基准下目视测量界面几何。

量取 ROI、按钮中心、文字框位置时用它把目标区域放大并叠上 10px 细网格与 50px 主网格，
比在整图上靠肉眼估读可靠得多。

    uv run python tools/crop.py <源图> <输出图> x,y,w,h [放大倍数，默认 4]

例：

    uv run python tools/crop.py DevDocs/evidence/daily-market/market-grid-20260918.png \\
        debug/crop-row1.png 0,420,720,190 4
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw

MINOR = 10
MAJOR = 50


def parse_rect(text: str) -> tuple[int, int, int, int]:
    parts = [int(value) for value in text.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("ROI 需要 x,y,w,h 四个整数")
    return parts[0], parts[1], parts[2], parts[3]


def main() -> int:
    parser = argparse.ArgumentParser(description="放大裁剪 + 网格覆盖")
    parser.add_argument("source", type=Path, help="源图路径")
    parser.add_argument("output", type=Path, help="输出图路径")
    parser.add_argument("roi", type=parse_rect, help="x,y,w,h")
    parser.add_argument("--scale", type=int, default=4, help="放大倍数，默认 4")
    args = parser.parse_args()

    x, y, w, h = args.roi
    image = Image.open(args.source).convert("RGB").crop((x, y, x + w, y + h))
    image = image.resize((w * args.scale, h * args.scale), Image.NEAREST)
    draw = ImageDraw.Draw(image)

    for gx in range(x, x + w + 1, MINOR):
        px = (gx - x) * args.scale
        major = gx % MAJOR == 0
        draw.line(
            [(px, 0), (px, h * args.scale)],
            fill=(255, 0, 0) if major else (255, 170, 170),
            width=2 if major else 1,
        )
        if major:
            draw.text((px + 2, 2), str(gx), fill=(255, 255, 0))

    for gy in range(y, y + h + 1, MINOR):
        py = (gy - y) * args.scale
        major = gy % MAJOR == 0
        draw.line(
            [(0, py), (w * args.scale, py)],
            fill=(0, 120, 255) if major else (170, 210, 255),
            width=2 if major else 1,
        )
        if major:
            draw.text((2, py + 2), str(gy), fill=(0, 255, 255))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    image.save(args.output)
    print(f"{args.output} {image.size}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

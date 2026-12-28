#!/usr/bin/env python3
"""验证「商品格与内部条带的**比例**表示」跨分辨率成立。

要求：把同一张画面缩放到不同短边长度后，检测出来的行列数一致、比例条带落点一致。
这是「跨设备也能匹配」的直接检验——设备差异最后都体现为缩放。

    uv run python tools/verify_scale_invariance.py [图片 ...]
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

from market.infra.layout import detect_layout  # noqa: E402

DEFAULT = ROOT / "DevDocs" / "evidence" / "daily-market" / "market-grid-training.png"

# 内部条带的比例（`tools/measure/rows.py` 量出，与 `market.infra.layout` 的比例一致）。
# **只作展示**：真正在跑的价格框定位是 `market.infra.price.find_price_bar` 按颜色分界现算，
# 不按格高取比例；这里列出来是为了目视确认「条带随格子等比缩放」。
# (名称, x 比例, y 比例, 宽比例, 高比例)
BANDS = [
    ("徽标条带", -0.14, -0.12, 0.55, 0.34),
    ("限购行", 0.20, 0.065, 0.80, 0.11),
    ("图区", 0.05, 0.20, 0.82, 0.52),
    ("价格框", 0.035, 0.80, 0.78, 0.15),
]

# 测试的短边长度（720 是基线；其余模拟别的设备/分辨率）
SCALES = (720, 900, 1080)


def main() -> int:
    paths = [Path(arg) for arg in sys.argv[1:]] or [DEFAULT]
    ok = True
    for path in paths:
        if not path.is_file():
            print(f"跳过（不存在）：{path}")
            continue
        source = Image.open(path).convert("RGB")
        print(f"=== {path.name} 原始 {source.size[0]}x{source.size[1]}")
        baseline: tuple[int, int] | None = None
        for short_side in SCALES:
            ratio = short_side / min(source.size)
            size = (round(source.size[0] * ratio), round(source.size[1] * ratio))
            scaled = np.array(source.resize(size, Image.LANCZOS))
            layout = detect_layout(scaled)
            shape = (layout.rows, layout.cols)
            if baseline is None:
                baseline = shape
            same = shape == baseline
            ok = ok and same
            first = layout.row_cells(0)[0] if layout.cells else None
            print(f"  短边 {short_side:>5}: 检测 {layout.rows} 行 × {layout.cols} 列"
                  f"（{shape == baseline and 'OK' or '✗ 与基线不一致'}）")
            if first is not None:
                bands = []
                for name, rx, ry, rw, rh in BANDS:
                    box = (
                        first.x + round(first.w * rx),
                        first.y + round(first.h * ry),
                        round(first.w * rw),
                        round(first.h * rh),
                    )
                    bands.append(f"{name}{box}")
                print(f"           第 1 格 {first.w}×{first.h}；条带 " + " ".join(bands))
        print()

    print("比例表示跨分辨率成立" if ok else "存在不一致，见上面 ✗")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

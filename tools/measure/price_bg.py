#!/usr/bin/env python3
"""用「价格条底色亮度」判币种，并复核已售完状态——离线、不需要设备。

用户在 `MarketItemColor_All.png` 上指出的结构：商品格下半部分是**价格条**（深色圆角矩形），
条内左侧是货币图标、右侧是价格数字；**已售完时整条价格条被蓝底「已售完」替换**。

实测两条结论（两套商品、共 30 格）：

| 状态 | 价格条底色采样亮度（R+G+B，采样区 x 相对格内 40~128、y 相对商品名 +38~+46） |
| --- | --- |
| 钻石结算 | 165~252（偏暗、偏冷） |
| 金币结算 | 317~367（偏亮、偏暖） |
| 已售完 | 139（蓝底，且能被 OCR 直读为「已售完」） |

因此判据是：**先 OCR 判「已售完」，再用条内亮度分币种**，阈值取 **280**（两组间距 ≥ 65）。

    uv run python -m tools.measure.price_bg                     # 标定图
    uv run python -m tools.measure.price_bg <截图> <标注json>    # 复核任意截图

标注 json 格式：`{"540": ["gem","gem","gem","gem","gem"], "726": [...], "912": [...]}`，
键是商品名行的 y，值是每格的真实状态（`gem` / `coin` / `sold`）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from tools.paths import EVIDENCE as EVIDENCE_DIR, ROOT

CELL_W = 136
NAME_ROWS = (540, 726, 912)

# 价格条内采样：横向避开左侧货币图标（约 x 4..34）与右侧数字，纵向取条内底色带
SAMPLE_X = (40, 128)
SAMPLE_Y = (38, 46)

# 判币种的亮度阈值（R+G+B）。标定：钻石 ≤252、金币 ≥317。
COIN_BRIGHTNESS_MIN = 280

# 标定图的逐格真实状态（目视核对）
CALIBRATION = {
    "540": ["gem", "gem", "gem", "gem", "gem"],
    "726": ["gem", "gem", "gem", "gem", "gem"],
    "912": ["gem", "gem", "coin", "coin", "coin"],
}
CALIBRATION_IMAGE = EVIDENCE_DIR / "daily-market/MarketItemColor_All.png"


def measure(array: np.ndarray, name_y: int, col: int) -> tuple[int, tuple[int, int, int]]:
    y0, y1 = name_y + SAMPLE_Y[0], name_y + SAMPLE_Y[1]
    x0, x1 = col * CELL_W + SAMPLE_X[0], col * CELL_W + SAMPLE_X[1]
    patch = array[y0:y1, x0:x1].reshape(-1, 3)
    mean = patch.mean(axis=0)
    return int(mean.sum()), tuple(int(v) for v in mean)


def main() -> int:
    if len(sys.argv) > 1:
        image_path = Path(sys.argv[1])
        truth = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")) if len(sys.argv) > 2 else CALIBRATION
    else:
        image_path = CALIBRATION_IMAGE
        truth = CALIBRATION

    if not image_path.is_file():
        raise SystemExit(f"读不到图片：{image_path}")
    array = np.array(Image.open(image_path).convert("RGB")).astype(np.int16)

    print(f"图片 {image_path.name}；采样 价格条内 x {SAMPLE_X[0]}~{SAMPLE_X[1]}、y 相对商品名 +{SAMPLE_Y[0]}~+{SAMPLE_Y[1]}")
    print(f"判币种阈值：亮度 ≥ {COIN_BRIGHTNESS_MIN} 视为金币")
    print()
    print(f"{'格子':<10}{'真实':<7}{'亮度':>6}{'判定':>7}   底色均值")

    buckets: dict[str, list[int]] = {}
    wrong: list[str] = []
    for name_y in NAME_ROWS:
        kinds = truth.get(str(name_y), [])
        for col, kind in enumerate(kinds):
            brightness, mean = measure(array, name_y, col)
            buckets.setdefault(kind, []).append(brightness)
            if kind == "sold":
                verdict = "—"
            else:
                verdict = "coin" if brightness >= COIN_BRIGHTNESS_MIN else "gem"
                if verdict != kind:
                    wrong.append(f"r?c{col + 1} 真实={kind} 判定={verdict} 亮度={brightness}")
            print(f"  c{col + 1:<8}{kind:<7}{brightness:>6}{verdict:>7}   {mean}")

    print()
    print("=== 分组 ===")
    for kind in ("gem", "coin", "sold"):
        if kind in buckets:
            values = buckets[kind]
            print(f"  {kind:<5} {min(values)}~{max(values)}（{len(values)} 格）")
    if "gem" in buckets and "coin" in buckets:
        gap = min(buckets["coin"]) - max(buckets["gem"])
        print(f"  钻石/金币间距 = {gap:+d} → {'可用' if gap > 0 else '不可分'}")
    if "sold" in buckets and "gem" in buckets:
        print(f"  已售完与钻石的最高亮度差 = {max(buckets['sold']) - max(buckets['gem']):+d}（已售完更低，可由 OCR 直接判定）")

    print()
    if wrong:
        print(f"判定不符 {len(wrong)} 处：")
        for item in wrong:
            print(f"  ✗ {item}")
        return 1
    print("标定与判定全部一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())

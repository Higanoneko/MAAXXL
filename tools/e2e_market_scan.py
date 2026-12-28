#!/usr/bin/env python3
"""端到端：对**已归档的证据图**跑一遍真实识别链，并与当日构成对照（不需要设备）。

流程（与生产路径同一套代码）：

1. `detect_layout` 不预设行列数地定出商品框，从左到右、从上到下编号；
2. `read_items` **逐商品框**判免费 / 打折 / 金币 / 原价；
3. 与游戏设定对照：至多 1 个免费、2 个 50% off、3 个 20% off，末尾至少 3 格金币。

    .venv\\Scripts\\python.exe tools/e2e_market_scan.py [图片] [--partial]

**「当日构成」对照只在列表顶部的整屏上成立**：`1 免费 / 2×50% / 3×20% / 末尾 3 格金币`
是**一整天**的构成；滑动过的帧看不到全部。
这种帧加 `--partial`：只报分区，不做当日对照（判据本身没有放宽，只是不适用）。

**OCR 用空实现**（`lambda roi, expected, threshold: []`）。这是刻意的：这个脚本检查的是
**分区**（徽标模板匹配 + 币种蓝像素），那两条判据都不经过 OCR；把 OCR 留空，脚本就不依赖
设备、也不会因为某天 OCR 读了什么而变色。要连文字一起验证请用
`tools/verify_daily_pick.py`（跑生产节点）或 `tests/test_market_items.py`（跑固件）。

历史：本脚本原先自己拼一套「布局 + `detect_zones`」的判据，于是出现过「脚本绿、
生产路径其实错开一列」的情况。现在它直接调生产的 `read_items`，那条缝隙没有了。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

from market.infra.badge import load_badge_templates  # noqa: E402
from market.infra.layout import DAILY_ITEM_TOTAL, detect_layout  # noqa: E402
from market.infra.text import ZONE_COIN, ZONE_DISCOUNT, ZONE_FREE  # noqa: E402
from market.items import read_items  # noqa: E402

IMAGE_DIR = ROOT / "assets" / "resource" / "base" / "image"
EVIDENCE_DIR = ROOT / "DevDocs" / "evidence" / "daily-market"
CHECK_ROI = (0, 0, 270, 356)
BADGE_ROI = (0, 410, 720, 716)
EXPECTED = {ZONE_FREE: 1, (ZONE_DISCOUNT, 50): 2, (ZONE_DISCOUNT, 20): 3}
COIN_AT_TAIL = 3


def load_bgr(path: Path) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise SystemExit(f"读不到：{path}")
    if image.ndim == 3 and image.shape[2] == 4:
        alpha = image[:, :, 3:4].astype(np.float32) / 255.0
        image = (image[:, :, :3].astype(np.float32) * alpha).astype(np.uint8)
    return image


def no_ocr(_roi, _expected, _threshold):
    """空 OCR：见模块头「OCR 用空实现」的说明。"""
    return []


def match_score(screen: np.ndarray, template: np.ndarray, roi) -> float:
    x, y, w, h = roi
    height, width = screen.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(width, x + w), min(height, y + h)
    region = screen[y0:y1, x0:x1]
    if region.shape[0] < template.shape[0] or region.shape[1] < template.shape[1]:
        return -1.0
    return float(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED).max())


def main() -> int:
    parser = argparse.ArgumentParser(description="对证据图跑一遍真实识别链并与当日设定对照")
    parser.add_argument("image", nargs="?", default=str(EVIDENCE_DIR / "market-grid-training.png"))
    parser.add_argument(
        "--partial",
        action="store_true",
        help="这一帧不是列表顶部（滑动过 / 一屏装不下当日全部）→ 只报分区，不做当日构成对照",
    )
    args = parser.parse_args()

    path = Path(args.image)
    screen = load_bgr(path)
    print(f"图片 {path.name} {screen.shape[1]}x{screen.shape[0]}")

    checked = match_score(screen, load_bgr(IMAGE_DIR / "hide_sold_item_checked.png"), CHECK_ROI)
    unchecked = match_score(screen, load_bgr(IMAGE_DIR / "hide_sold_item_unchecked.png"), CHECK_ROI)
    state = "已开启隐藏已售完商品" if checked > unchecked else "未开启隐藏已售完商品"
    print(f"\n[1] 勾选状态：checked={checked:.3f} unchecked={unchecked:.3f} → **{state}**")

    layout = detect_layout(screen)
    print(f"\n[2] {layout.summary()}")
    if not layout.cells:
        return 1

    items = read_items(
        screen,
        layout,
        ocr=no_ocr,
        pool=[],
        templates=load_badge_templates(IMAGE_DIR),
        badge_roi=BADGE_ROI,
        # 没有 OCR 就判不出「空位」（空位与「已售完」的区别要靠文字），所以保留全部几何格：
        # 本脚本检查的是分区，分区判据（模板匹配 + 蓝像素）不打折。
        keep_blank=True,
    )

    print("\n[3] 逐格分区（先框后型，与生产路径同一套代码）：")
    print(f"    {'编号':<5}{'格位置':<24}{'类型':<12}{'徽标分':>8}{'蓝像素':>7}")
    for item in items:
        box = f"({item.cell.x:>3},{item.cell.y:>3},{item.cell.w:>3},{item.cell.h:>3})"
        print(
            f"    #{item.index:<4}{box:<24}{item.zone_text():<12}"
            f"{item.badge_score:>8.3f}{item.blue_pixels:>7}"
        )

    counts: dict = {}
    for item in items:
        key = (item.zone, item.discount) if item.zone == ZONE_DISCOUNT else item.zone
        counts[key] = counts.get(key, 0) + 1

    print("\n[4] 与游戏设定对照：")
    ok = True
    total = sum(counts.values())
    if args.partial:
        ok = True
        print(f"    （--partial：这一帧不是列表顶部的整屏，跳过「1 免费 / 2×50% / 3×20% / 末尾 3 金币」")
        print(f"      这四条**一整天**才成立的判据；只报上面逐格的分区结果）")
        print(f"    商品件数 {total}")
        print()
        print("分区识别跑通（当日构成未对照）")
        return 0
    for label, want in EXPECTED.items():
        got = counts.get(label, 0)
        hit = got == want
        ok = ok and hit
        text = "免费" if label == ZONE_FREE else f"打折 {label[1]}%"
        print(f"    {text:<10} 期望 {want}  实际 {got}  {'OK' if hit else '✗'}")
    # 「末尾 3 格金币」只在完整的 16:9 顶部整屏上成立；读到不足满排时跳过。
    if total >= DAILY_ITEM_TOTAL:
        tail = [item.zone for item in items[-COIN_AT_TAIL:]]
        tail_ok = tail == [ZONE_COIN] * COIN_AT_TAIL
        ok = ok and tail_ok
        print(f"    末尾 {COIN_AT_TAIL} 格   期望全金币  实际 {tail}  {'OK' if tail_ok else '✗'}")
    else:
        print(f"    末尾 {COIN_AT_TAIL} 格   跳过：这一屏只有 {total} 格（一屏装不下当日全部），")
        print("                        金币那一行还在下面——这条判据只在整屏上成立")
    print(f"    商品件数 {total}（当日设定 15：不足说明当天上架少、或这一屏没排满）")
    print()
    print("识别结果与设定一致" if ok else "与设定不符——识别仍需修正，见上面 ✗")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

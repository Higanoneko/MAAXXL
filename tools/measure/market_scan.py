#!/usr/bin/env python3
"""在实拍上复核每日市集的完整行、商品图、折扣与币种，不连接设备。

    .venv\\Scripts\\python.exe tools/measure/market_scan.py [图片] [--partial]

普通首屏需 2 件五折、3 件八折。商务护照首屏需 3 件五折、5 件八折。
滑动后用 --partial 查看当前屏。几何网格可能包含空位，按生产规则移除无内容的格子。
本工具跳过 OCR。售罄文字、数字价格和跨页合并由 tests/market/test_replay.py 验证。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "agent")]

from market.infra.badge import load_badge_templates  # noqa: E402
from market.infra.layout import DAILY_ITEM_TOTAL, has_unread_row, visible_grid  # noqa: E402
from market.infra.text import ZONE_COIN, ZONE_DISCOUNT, ZONE_FREE  # noqa: E402
from market.items import read_items  # noqa: E402
from tools.measure.market import load_pool  # noqa: E402

IMAGE_DIR = ROOT / "assets" / "resource" / "base" / "image"
EVIDENCE_DIR = ROOT / "DevDocs" / "evidence" / "daily-market"
CHECK_ROI = (0, 0, 270, 356)
BADGE_ROI = (0, 410, 720, 716)
EXPECTED = {ZONE_FREE: 1, (ZONE_DISCOUNT, 50): 2, (ZONE_DISCOUNT, 20): 3}
PASS_EXPECTED = {ZONE_FREE: 1, (ZONE_DISCOUNT, 50): 3, (ZONE_DISCOUNT, 20): 5}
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
    """只验证图标和布局。"""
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
        help="滑动后仅报告本屏可识别的商品，跳过完整首屏的折扣构成检查",
    )
    args = parser.parse_args()

    path = Path(args.image)
    screen = load_bgr(path)
    print(f"图片 {path.name} {screen.shape[1]}x{screen.shape[0]}")

    checked = match_score(screen, load_bgr(IMAGE_DIR / "hide_sold_item_checked.png"), CHECK_ROI)
    unchecked = match_score(screen, load_bgr(IMAGE_DIR / "hide_sold_item_unchecked.png"), CHECK_ROI)
    state = "已开启隐藏已售完商品" if checked > unchecked else "未开启隐藏已售完商品"
    print(f"\n[1] 勾选状态：checked={checked:.3f} unchecked={unchecked:.3f} → **{state}**")

    layout = visible_grid(screen)
    print(f"\n[2] {layout.summary()}")
    if not layout.cells:
        return 1

    items = read_items(
        screen,
        layout,
        ocr=no_ocr,
        pool=load_pool(),
        templates=load_badge_templates(IMAGE_DIR),
        badge_roi=BADGE_ROI,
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

    total = len(items)
    if args.partial:
        print(f"\n本屏识别出 {total} 件商品，跳过首屏构成对照")
        return 0 if items else 1

    print("\n[4] 核对首屏构成")
    ok = True
    more = has_unread_row(screen, layout)
    for label, want in (PASS_EXPECTED if more else EXPECTED).items():
        got = counts.get(label, 0)
        hit = got == want
        ok = ok and hit
        text = "免费" if label == ZONE_FREE else f"打折 {label[1]}%"
        print(f"    {text:<10} 期望 {want}  实际 {got}  {'OK' if hit else '✗'}")
    # 普通版的完整首屏直接显示金币行。商务护照版需要单独检查滑动后的画面。
    if more:
        print("    下方有未读商品行，使用 tools.measure.market pass 核对滑动后的金币商品")
    elif total >= DAILY_ITEM_TOTAL:
        tail = [item.zone for item in items[-COIN_AT_TAIL:]]
        tail_ok = tail == [ZONE_COIN] * COIN_AT_TAIL
        ok = ok and tail_ok
        print(f"    末尾 {COIN_AT_TAIL} 格   期望全金币  实际 {tail}  {'OK' if tail_ok else '✗'}")
    else:
        print(f"    末尾 {COIN_AT_TAIL} 格   跳过：这一屏只有 {total} 格（一屏装不下当日全部），")
        print("                        金币那一行还在下面——这条判据只在整屏上成立")
    print(f"    当前屏商品格数 {total}")
    print()
    print("识别结果与设定一致" if ok else "与设定不符——识别仍需修正，见上面 ✗")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

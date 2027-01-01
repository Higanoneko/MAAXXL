#!/usr/bin/env python3
"""给识别链**计时**，找出真正的时间开销在哪一段。

优化必须基于实测：先拆开测各段的耗时（布局检测、徽标搜索、币种判据、模板读盘），
再决定优化哪一段——避免凭感觉改。

    uv run python tools/measure/market_profile.py [图片] [--repeat N]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))

from market.infra.layout import detect_layout  # noqa: E402
from market.infra.badge import (  # noqa: E402
    blue_pixels,
    find_badges,
    load_badge_templates,
)
from market.items import read_items  # noqa: E402

IMAGE_DIR = ROOT / "assets" / "resource" / "base" / "image"


def no_ocr(_roi, _expected, _threshold):
    """空 OCR：本脚本量的是**几何 + 模板匹配**那几段，OCR 走框架、无法在这里计时。

    真正的逐格 OCR 耗时（每格约 0.3s）只能实机量，见 `tools/verify_daily_pick.py` 的日志。
    """
    return []


def timed(label: str, func, repeat: int) -> float:
    """跑 repeat 次取平均，返回毫秒。"""
    start = time.perf_counter()
    result = None
    for _ in range(repeat):
        result = func()
    elapsed = (time.perf_counter() - start) * 1000 / repeat
    print(f"  {label:<34}{elapsed:>9.2f} ms")
    return elapsed, result


def main() -> int:
    parser = argparse.ArgumentParser(description="识别链计时")
    parser.add_argument("image", nargs="?", default=str(
        ROOT / "DevDocs" / "evidence" / "daily-market" / "market-grid-training.png"))
    parser.add_argument("--repeat", type=int, default=5)
    args = parser.parse_args()

    screen = cv2.imread(str(Path(args.image)), cv2.IMREAD_COLOR)
    if screen is None:
        raise SystemExit(f"读不到 {args.image}")
    rgb = screen[:, :, ::-1]
    print(f"图片 {Path(args.image).name} {screen.shape[1]}x{screen.shape[0]}；每项测 {args.repeat} 次取平均")
    print()

    print("=== 各段耗时 ===")
    templates = {}
    timed("读徽标母版（3 张）", lambda: load_badge_templates(IMAGE_DIR), args.repeat)[1]
    templates = load_badge_templates(IMAGE_DIR)

    total = 0.0
    ms, layout = timed("布局检测 detect_layout", lambda: detect_layout(rgb), args.repeat)
    total += ms
    ms, _ = timed("徽标搜索 find_badges", lambda: find_badges(screen, layout, templates), args.repeat)
    total += ms
    ms, _ = timed("币种判据 blue_pixels × 15", lambda: [blue_pixels(screen, c) for c in layout.cells], args.repeat)
    total += ms
    ms, _ = timed(
        "逐格识别 read_items（几何+模板）",
        lambda: read_items(
            screen,
            layout,
            ocr=no_ocr,
            pool=[],
            templates=templates,
            badge_roi=(0, 410, 720, 716),
            keep_blank=True,
        ),
        args.repeat,
    )
    total += ms

    print()
    print(f"  识别链合计（布局＋类型）约 {total:.1f} ms（不含 OCR）")
    print()
    print("=== 布局检测内部 ===")
    from market.infra.layout import _column_pitch, _column_phase, _border_mask
    ms, _ = timed("  边框掩码 _border_mask", lambda: _border_mask(rgb, __import__(
        "market.infra.layout", fromlist=["_Bounds"])._Bounds(1.0)), args.repeat)
    band = rgb[421:600]
    profile = band.mean(axis=2).mean(axis=0)
    from market.infra.layout import _Bounds
    bounds = _Bounds(1.0)
    ms, pitch = timed("  自相关定周期 _column_pitch", lambda: _column_pitch(profile, bounds), args.repeat)
    print(f"      （周期={pitch}）")
    ms, _ = timed("  相位搜索 _column_phase", lambda: _column_phase(profile, int(pitch), bounds), args.repeat)
    print()
    print("=== 徽标搜索内部（3 次模板匹配）===")
    for key, (template, _pct) in templates.items():
        ms, _ = timed(f"  模板匹配 {key}", lambda t=template: cv2.matchTemplate(
            screen, t, cv2.TM_CCOEFF_NORMED), args.repeat)
    return 0


if __name__ == "__main__":
    sys.exit(main())

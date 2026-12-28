#!/usr/bin/env python3
"""复核商品框母版的识别方式：**必须带掩码匹配**。

`market_item_{n,r,sr,ssr}_frame.png` 是 128×134 的**空心描边**——只有边框与内部分隔线有像素，
框内是透明的（底色由稀有度决定，母版只画线）。这带来一个关键事实：

| 匹配方式 | 四档母版的最高分 |
| --- | --- |
| 不带掩码（透明区当黑色） | 0.40 ~ 0.55 ← 会被商品美术彻底拉低 |
| **带掩码（只比对描边像素）** | **0.97 ~ 0.99** |

因此**商品框识别必须用掩码匹配**。MaaFramework 的 `TemplateMatch` 不带掩码参数，
所以这一条要么写 CustomRecognition（自己按掩码比对），要么改用母版提取出的几何
（`tools/analyze_item_frames.py` 量出描边的 y 分布）配合行列周期。

    uv run python tools/verify_item_frames.py [图片]
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "assets" / "resource" / "base" / "image"
FRAMES = ("n", "r", "sr", "ssr")

THRESHOLD = 0.90


def load(path: Path) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise SystemExit(f"读不到：{path}")
    return image


def suppress(hits: list[tuple[int, int, float]], radius: int = 40) -> list[tuple[int, int, float]]:
    """同一格会有多个相邻命中，保留分数最高的那些。"""
    kept: list[tuple[int, int, float]] = []
    for x, y, score in sorted(hits, key=lambda item: -item[2]):
        if all(abs(x - kx) > radius or abs(y - ky) > radius for kx, ky, _ in kept):
            kept.append((x, y, score))
    return sorted(kept, key=lambda item: (item[1] // 100, item[0]))


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "DevDocs/evidence/daily-market/MarketItemColor_All.png"
    screen = load(path)[:, :, :3]
    print(f"图片 {path.name} {screen.shape[1]}x{screen.shape[0]}；阈值 {THRESHOLD}")
    print()
    print(f"{'母版':<6}{'不带掩码最高分':>16}{'带掩码最高分':>16}{'候选位置数':>12}")

    ok = True
    for name in FRAMES:
        frame = load(IMAGE / f"market_item_{name}_frame.png")
        template = frame[:, :, :3]
        mask = (frame[:, :, 3] > 128).astype(np.uint8)
        if mask.sum() == 0:
            continue

        plain = float(cv2.matchTemplate(screen, template, cv2.TM_CCOEFF_NORMED).max())
        masked = cv2.matchTemplate(screen, template, cv2.TM_CCORR_NORMED, mask=mask * 255)
        hits = []
        ys, xs = np.nonzero(masked >= THRESHOLD)
        for y, x in zip(ys, xs):
            hits.append((int(x), int(y), float(masked[y, x])))
        hits = suppress(hits)

        masked_max = float(masked.max())
        # 四张空心描边的轮廓相同，整屏搜索会交叉命中；候选数不能当作各档稀有度的
        # 件数真值。这里仅验证「掩码是必要且足够让母版可检出的」，不声称完成分类。
        usable = plain < THRESHOLD and masked_max >= THRESHOLD
        ok = ok and usable
        mark = "  OK" if usable else "  ✗"
        print(f"{name:<6}{plain:>16.3f}{masked_max:>16.3f}{len(hits):>12}{mark}")
        if hits:
            print(f"      命中位置（前 8 个）：{[(x, y) for x, y, _s in hits[:8]]}")

    print()
    if ok:
        print("带掩码匹配可用；候选数不是稀有度分类结果。逐格取最高分仍待 CustomRecognition 落地。")
    else:
        print("至少一张母版不满足『无掩码不可用、带掩码可用』，见上面 ✗")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

"""按框架的实际用法测大金币模板：**整屏** FeatureMatch（不裁 ROI）。

`FeatureMatch` 要在整张画面里找模板，所以模板必须比 ROI 小得多。上一轮把 ROI 裁到
140×50 去测，等于人为缩小了搜索空间。这次按框架的用法来：整屏 + `count` 从 1 往上试，
看金币格与宝石格能不能分开。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BIG = ROOT / "assets" / "resource" / "base" / "image" / "daily" / "daily_market_coin_item_big.png"
SMALL = ROOT / "assets" / "resource" / "base" / "image" / "daily" / "daily_market_coin_item.png"

# (截图, 说明, 该屏上有几个金币格)
SCREENS = [
    ("DevDocs/evidence/daily-market/market-grid-20260918.png", "4:3 证据图（3 个金币格）", 3),
    ("DevDocs/evidence/daily-market/zone-model-run1.png", "今日回放（1 个金币格）", 1),
]


def load_gray(path: Path) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image.shape[2] == 4:
        alpha = image[:, :, 3:4].astype(np.float32) / 255.0
        image = (image[:, :, :3].astype(np.float32) * alpha).astype(np.uint8)
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def match(screen_gray: np.ndarray, template_gray: np.ndarray, ratio: float):
    det = cv2.SIFT_create()
    kp1, des1 = det.detectAndCompute(template_gray, None)
    kp2, des2 = det.detectAndCompute(screen_gray, None)
    if des1 is None or des2 is None or not len(kp1) or not len(kp2):
        return [], 0, 0
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    pairs = matcher.knnMatch(des1, des2, k=2)
    good = [m for m, n in (p for p in pairs if len(p) == 2) if m.distance < ratio * n.distance]
    return good, len(kp1), len(kp2)


def main() -> int:
    for template_path in (SMALL, BIG):
        template_gray = load_gray(template_path)
        print(f"=== 模板 {template_path.name} ({template_gray.shape[1]}x{template_gray.shape[0]}) ===")
        for shot, label, expected_coins in SCREENS:
            screen_path = ROOT / shot
            if not screen_path.is_file():
                print(f"  {label}: 缺少截图")
                continue
            screen_gray = cv2.imread(str(screen_path), cv2.IMREAD_GRAYSCALE)
            for ratio in (0.7, 0.75, 0.8, 0.85):
                good, n1, n2 = match(screen_gray, template_gray, ratio)
                extra = ""
                if good:
                    src = np.float32([good[0].queryIdx and 0 or 0])
                    # 打印匹配点落在画面上的大致位置，便于判断是不是落在金币格上
                    points = np.float32([kp for kp in []])
                    first = good[0]
                    pt = None
                    det = cv2.SIFT_create()
                    kp2 = det.detect(screen_gray, None)
                    if first.trainIdx < len(kp2) and kp2:
                        pt = tuple(int(v) for v in kp2[first.trainIdx].pt)
                    extra = f" 首个匹配点={pt}"
                print(
                    f"  {label:<28}ratio={ratio}  模板特征点={n1:>3} 画面特征点={n2:>4} "
                    f"通过 ratio 的匹配={len(good):>3}{extra}"
                )
            print(f"  {label:<28}该屏实际金币格数={expected_coins}（命中数应与之相当，且不应落在宝石格上）")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())

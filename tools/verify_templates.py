#!/usr/bin/env python3
"""离线验证 `image/daily/` 里四个模板的可分辨性，并回答「哪个识别算法该用在哪个模板上」。

用 OpenCV 直接跑框架同一套算法（`matchTemplate` 对应 TemplateMatch；检测器 + KNN + ratio
对应 FeatureMatch），因此**不需要设备**就能复核阈值，也避免设备状态影响结论。

    uv run python tools/verify_templates.py

输出两部分：

1. **TemplateMatch 分数矩阵**：每行是一个已知格子（附真实分区），每列是一个模板。
   看「对角线上最高、其余明显更低」即说明模板互相可分；
2. **每个模板的 SIFT 特征点数与整屏匹配数**：判断它能不能用 FeatureMatch。
   协议里写明模板「建议至少 64x64」，特征点太少时 FeatureMatch 会直接匹配失败——
   这不是阈值问题，调阈值无用。

`debug/` 下的截图由开发期采集，不在仓库里；脚本缺少它们时会跳过对应行并说明。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
IMAGE_DIR = ROOT / "assets" / "resource" / "base" / "image" / "daily"

TEMPLATES = {
    "free": "daily_market_free_item.png",
    "20off": "daily_market_20off_item.png",
    "50off": "daily_market_50off_item.png",
    "coin": "daily_market_coin_item.png",
    # 备用大模板：只用来核对「特征点够不够」，不参与判据（见 tools/measure/market_coin_templates.py）
    "coin_big": "daily_market_coin_item_big.png",
}

# 徽标探针：ROI 要**套住整个徽标**（44×44 以上），只框文字会小于模板而无法匹配
BADGE_PROBES = [
    ("DevDocs/evidence/daily-market/market-grid-live.png", (0, 425, 50, 45), "free", "FREE 徽标"),
    ("DevDocs/evidence/daily-market/zone-model-run1.png", (0, 425, 50, 45), "free", "FREE 徽标"),
    ("DevDocs/evidence/daily-market/zone-model-run1.png", (140, 425, 50, 45), "50off", "50% 徽标"),
    ("DevDocs/evidence/daily-market/zone-model-run1.png", (283, 425, 50, 45), "50off", "50% 徽标"),
    ("DevDocs/evidence/daily-market/zone-model-run1.png", (426, 425, 50, 45), "20off", "20% 徽标"),
    ("DevDocs/evidence/daily-market/zone-model-run1.png", (569, 425, 50, 45), "20off", "20% 徽标"),
]

# 价格图标探针：价格条区域，附真实币种（逐格目视核对）
# 注意 `r3c3 征才广告`：**金币价格但限购 1/1**。它推翻了本项目早期「限购上限 1 = 付费区」
# 那条分区判据——币种必须看价格图标，不能看限购上限。
COIN_PROBES = [
    ("DevDocs/evidence/daily-market/market-grid-20260918.png", (446, 937), "coin", "r3c4 入门营养惊喜包"),
    ("DevDocs/evidence/daily-market/market-grid-20260918.png", (588, 937), "coin", "r3c5 初级营养惊喜包"),
    ("DevDocs/evidence/daily-market/market-grid-20260918.png", (272, 937), "coin", "r3c3 征才广告（限购 1/1）"),
    ("DevDocs/evidence/daily-market/market-grid-20260918.png", (0, 758), "gem", "r2c1 银酒铃"),
    ("DevDocs/evidence/daily-market/market-grid-20260918.png", (136, 758), "gem", "r2c2 金酒铃"),
    ("DevDocs/evidence/daily-market/market-grid-20260918.png", (0, 937), "gem", "r3c1 培欲房卡"),
]

PRICE_WIDTH, PRICE_HEIGHT = 120, 45


def load_template(name: str) -> np.ndarray:
    """读模板。RGBA 的透明像素按黑色处理——框架对模板不做 alpha 掩码。"""
    path = IMAGE_DIR / TEMPLATES[name]
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise SystemExit(f"读不到模板：{path}")
    if image.shape[2] == 4:
        alpha = image[:, :, 3:4].astype(np.float32) / 255.0
        image = (image[:, :, :3].astype(np.float32) * alpha).astype(np.uint8)
    return image


def template_score(screen: np.ndarray, template: np.ndarray, roi) -> float:
    x, y, w, h = roi
    region = screen[y : y + h, x : x + w]
    if region.shape[0] < template.shape[0] or region.shape[1] < template.shape[1]:
        return float("nan")
    return float(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED).max())


def sift_keypoints(template: np.ndarray) -> int:
    gray = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
    return len(cv2.SIFT_create().detect(gray, None))


def main() -> int:
    templates = {name: load_template(name) for name in TEMPLATES}

    print("=== 模板尺寸与 SIFT 特征点数 ===")
    print("（协议建议模板至少 64x64；特征点过少时 FeatureMatch 会直接失败）")
    for name, template in templates.items():
        print(f"  {name:<6} {template.shape[1]:>3}x{template.shape[0]:<3}  SIFT 特征点={sift_keypoints(template)}")

    print()
    print("=== 徽标 TemplateMatch 分数（行=已知格子，列=模板）===")
    print(f"  {'位置':<22}" + "".join(f"{name:>9}" for name in TEMPLATES))
    ok = True
    for shot, roi, expect, label in BADGE_PROBES:
        screen = cv2.imread(str(ROOT / shot), cv2.IMREAD_COLOR)
        if screen is None:
            print(f"  {label:<22} 跳过（缺少 {shot}）")
            continue
        scores = {name: template_score(screen, template, roi) for name, template in templates.items()}
        best = max(scores, key=lambda key: scores[key])
        hit = best == expect
        ok = ok and hit
        print(
            f"  {label:<22}"
            + "".join(f"{scores[name]:>9.3f}" for name in TEMPLATES)
            + f"   期望={expect} 最高={best} {'OK' if hit else '✗'}"
        )

    print()
    print("=== 金币模板对价格条 TemplateMatch 分数 ===")
    coin = templates["coin"]
    for shot, (x, y), truth, label in COIN_PROBES:
        screen = cv2.imread(str(ROOT / shot), cv2.IMREAD_GRAYSCALE)
        if screen is None:
            print(f"  {label:<22} 跳过（缺少 {shot}）")
            continue
        region = screen[y : y + PRICE_HEIGHT, x : x + PRICE_WIDTH]
        score = float(cv2.matchTemplate(region, cv2.cvtColor(coin, cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED).max())
        hit = (truth == "coin" and score >= 0.9) or (truth == "gem" and score < 0.9)
        ok = ok and hit
        print(f"  {label:<22} 真实={truth:<5} 最高分={score:.3f}  {'OK' if hit else '✗'}")

    print()
    print("模板判据全部通过" if ok else "存在不通过的判据，见上面 ✗")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

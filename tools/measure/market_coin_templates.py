"""对比两张金币模板，ROI 取「整格宽度 + 价格行高度」，两张都装得下。

小模板 22×22 与 大模板 72×72 都放进 136×85 的 ROI 里，直接比最高分。
答案要看：金币格是否明显高于宝石格，且大模板是否比小模板更稳。
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[2]
IMAGE_DIR = ROOT / "assets" / "resource" / "base" / "image" / "daily"

# 价格行：商品名下方；ROI 取整格宽 × 85 高（两张模板都装得下）
ROI_OFFSET = (0, 24, 136, 85)

# (商品名行 y, 该行 5 格的真实币种)  —— 逐格目视核对 market-grid-20260918.png
ROWS = [
    (540, ["gem", "gem", "gem", "gem", "gem"], "第 1 行（全为钻石）"),
    (726, ["gem", "gem", "gem", "gem", "gem"], "第 2 行（全为钻石）"),
    (912, ["gem", "gem", "coin", "coin", "coin"], "第 3 行（c3/c4/c5 为金币）"),
]


def load_bgr(path: Path):
    image = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if image is None:
        raise SystemExit(f"读不到模板：{path}")
    if image.shape[2] == 4:
        alpha = image[:, :, 3:4].astype("float32") / 255.0
        image = (image[:, :, :3].astype("float32") * alpha).astype("uint8")
    return image


def main() -> int:
    shot = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "DevDocs/evidence/daily-market/market-grid-20260918.png"
    screen = cv2.imread(str(shot), cv2.IMREAD_COLOR)
    if screen is None:
        raise SystemExit(f"读不到截图：{shot}")

    templates = {
        "small(22×22)": load_bgr(IMAGE_DIR / "daily_market_coin_item.png"),
        "big(72×72)": load_bgr(IMAGE_DIR / "daily_market_coin_item_big.png"),
    }
    for name, image in templates.items():
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        print(f"{name}: SIFT 特征点={len(cv2.SIFT_create().detect(gray, None))}")
    print()

    ox, oy, ow, oh = ROI_OFFSET
    stats: dict[str, dict[str, list[float]]] = {name: {"coin": [], "gem": []} for name in templates}
    for name_y, truth, label in ROWS:
        print(f"=== {label}")
        for col, kind in enumerate(truth):
            region = screen[name_y + oy : name_y + oy + oh, col * 136 + ox : col * 136 + ox + ow]
            line = f"  第 {col + 1} 格 真实={kind:<5}"
            for name, image in templates.items():
                score = float(cv2.matchTemplate(region, image, cv2.TM_CCOEFF_NORMED).max())
                stats[name][kind].append(score)
                line += f"  {name}={score:.3f}"
            print(line)
        print()

    print("=== 汇总 ===")
    for name, buckets in stats.items():
        coin = buckets["coin"]
        gem = buckets["gem"]
        coin_min = min(coin) if coin else float("nan")
        gem_max = max(gem) if gem else float("nan")
        margin = coin_min - gem_max
        verdict = "可用" if margin > 0.1 else ("勉强" if margin > 0 else "不可用")
        print(
            f"  {name:<14} 金币格 {min(coin):.3f}~{max(coin):.3f}  宝石格 {min(gem):.3f}~{max(gem):.3f}  "
            f"最小间距={margin:+.3f} → {verdict}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())

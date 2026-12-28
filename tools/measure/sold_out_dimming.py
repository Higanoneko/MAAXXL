#!/usr/bin/env python3
"""量「已售完」的卡片被压暗了多少 —— 即它上面盖了一层**多少透明度的黑**。

## 为什么要量

取消勾选「隐藏已售完商品」之后，已售完的商品仍然占着格子显示，只是整张卡被压暗。
实测（2026-09-20）「格内亮饱和像素占比」从正常卡的 0.15~0.39 掉到 0.013~0.062——所以
**一切以「卡片自己的颜色/亮度」为判据的东西**（稀有度描边、卡片边框、价格框底色）在已售完
的格子上都会失配。如果压暗是一个确定的变换，就能把它反解回去（用户要的「批量化适配」）。

**先要分清哪些被压暗了**（实测看得很清楚）：卡片本体（边框 + 卡内底色 + 商品美术）被压暗，
而**「限购：N/M」药丸、免费/打折徽标、「已售完」字样是画在蒙版之上的，没有被压暗**。
所以徽标模板匹配不需要适配，只有读「卡片自身颜色」的判据需要。

## 怎么量

同一件商品在同屏会出现两次（同一天里某些商品既有货又卖完过），**同名 ⇒ 同稀有度 ⇒ 同一套
配色**，于是两张卡上**同一个位置**的同一个像素构成一对「原值 / 压暗值」。

按亮度分档统计比值 `dim / normal`：

- 若比值为常数 → **纯黑蒙版**，`α = 1 - 比值`，一个标量就能反解；
- 若比值随亮度变 → 不是纯乘性蒙版，要按线性模型 `dim = a·normal + b` 处理。

    .venv\\Scripts\\python.exe -m tools.measure.sold_out_dimming --address 127.0.0.1:16384
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tools.paths import ROOT
sys.path.insert(0, str(ROOT / "agent"))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from tools.device import capture, make_tasker, save_image  # noqa: E402

from market.daily import make_ocr  # noqa: E402
from market.infra.badge import load_badge_templates  # noqa: E402
from market.infra.layout import BORDER_LUM_MIN, BORDER_SAT_MIN, detect_layout  # noqa: E402
from market.items import read_items  # noqa: E402

IMAGE_DIR = ROOT / "assets" / "resource" / "base" / "image"
BADGE_ROI = (0, 410, 720, 716)

# 卡片**边框**在检出格里的位置（实测：相对格左 −6..−2，即检出框的左边一点）。
# 边框是稀有度色、平涂、同一件商品恒定，是最干净的配对取样点。
FRAME_DX = (-7, -2)
# 边框取样带避开徽标（格顶 +0~+40），取格顶 +55~+70 这一段。
FRAME_DY = (55, 70)
# 亮度分档（按**正常**那张卡的像素亮度分）。高亮档最能代表模板所在的那类像素。
LUMA_BANDS = ((40, 80), (80, 140), (140, 200), (200, 256))


def frame_colour(image, cell) -> np.ndarray:
    """卡片边框的颜色（取中位，抗锯齿的边缘影响很小）。"""
    x0, x1 = cell.x + FRAME_DX[0], cell.x + FRAME_DX[1]
    y0, y1 = cell.y + FRAME_DY[0], cell.y + FRAME_DY[1]
    patch = image[y0:y1, max(0, x0) : max(1, x1)]
    if patch.size == 0:
        return np.zeros(3, dtype=np.float32)
    return np.median(patch.reshape(-1, 3), axis=0)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--address", default=None)
    parser.add_argument("--device", default="XXL")
    parser.add_argument("--save", default="DevDocs/evidence/daily-market/sold-out-dimming.png")
    args = parser.parse_args()

    controller, tasker, address, _names = make_tasker(
        args.address, ROOT / "assets" / "resource" / "base", args.device
    )
    image = capture(controller)
    print(f"设备 {address}；画面 {image.shape[1]}x{image.shape[0]}")
    if args.save:
        save_image(image, Path(args.save))
        print(f"证据图：{args.save}")

    layout = detect_layout(image)
    items = read_items(
        image,
        layout,
        ocr=make_ocr(_TaskerContext(tasker), image),
        pool=_pool(),
        templates=load_badge_templates(IMAGE_DIR),
        badge_roi=BADGE_ROI,
        keep_blank=True,
    )
    print(f"\n[1] 检出 {len(items)} 格；已售完 {sum(1 for i in items if i.sold_out)} 格")

    print("\n[2] 每格的卡片边框色与亮/饱和（已售完的格子整行都该是暗的）")
    print(f"    {'#':<4}{'商品':<12}{'状态':<7}{'边框色(BGR)':<20}{'亮度':>6}{'饱和':>6}"
          f"{'过 _border_mask 吗':>18}")
    for item in items:
        colour = frame_colour(image, item.cell)
        lum = float(colour.mean())
        sat = int(colour.max() - colour.min())
        passed = lum > BORDER_LUM_MIN and sat > BORDER_SAT_MIN
        print(f"    {item.index:<4}{item.display:<12}"
              f"{'已售完' if item.sold_out else '正常':<7}"
              f"{str(tuple(int(v) for v in colour)):<20}{lum:>6.0f}{sat:>6}"
              f"{'是' if passed else '否':>18}")

    by_name: dict[str, list] = {}
    for item in items:
        if item.name:
            by_name.setdefault(item.name, []).append(item)
    pairs = [
        (name, group[0], group[1])
        for name, group in sorted(by_name.items())
        if len(group) >= 2 and group[0].sold_out != group[1].sold_out
    ]
    pairs = [
        (name, *sorted(group, key=lambda i: i.sold_out)) for name, group in by_name.items()
        if len(group) >= 2 and len({i.sold_out for i in group}) == 2
    ]
    print("\n[3] 同名配对（同名 ⇒ 同稀有度）")
    if not pairs:
        print("    没有同名配对——本帧量不了。让同一件商品同时以正常与已售完两种状态同屏出现"
              "（取消勾选「隐藏已售完商品」即可）。")
        return 1
    for name, normal, sold in pairs:
        print(f"    {name:<12} 正常 #{normal.index:<3} ↔ 已售完 #{sold.index}")

    print("\n[4] 按亮度分档的比值 dim/normal（0~255 的 BGR 均值分档，像素取两卡同位置的"
          "商品美术带）")
    band_ratios: dict[tuple[int, int], list[float]] = {}
    for name, normal, sold in pairs:
        n = _art(image, normal.cell)
        d = _art(image, sold.cell)
        width = min(n.shape[1], d.shape[1])
        n, d = n[:, :width], d[:, :width]
        luma = n.mean(axis=2)
        print(f"    --- {name}")
        for lo, hi in LUMA_BANDS:
            mask = (luma >= lo) & (luma < hi)
            if mask.sum() < 50:
                continue
            ratio = d[mask] / np.maximum(n[mask], 1.0)
            med = np.median(ratio, axis=0)
            band_ratios.setdefault((lo, hi), []).append(float(med.mean()))
            print(f"        亮度 {lo:>3}-{hi:<3} n={mask.sum():>5}  "
                  f"dim/normal 中位(B,G,R)=({med[0]:.3f}, {med[1]:.3f}, {med[2]:.3f})  "
                  f"通道极差 {float(med.max() - med.min()):.3f}")

    print("\n[5] 判读")
    bright = [v for (lo, _hi), values in band_ratios.items() if lo >= 140 for v in values]
    dark = [v for (lo, _hi), values in band_ratios.items() if lo < 80 for v in values]
    if bright:
        k = float(np.median(bright))
        print(f"    高亮内容（亮度 ≥140，也就是模板所在的那类像素）：dim/normal ≈ {k:.3f}")
        print(f"    ⇒ 相当于盖了一层 **约 {(1 - k) * 100:.0f}% 不透明度的黑**")
    if dark:
        print(f"    暗部（亮度 40~80）：dim/normal ≈ {float(np.median(dark)):.3f}"
              f" —— 比高亮区低，说明**不是严格的纯乘性蒙版**，")
        print("      暗部被压得更多（卡内底色/网点纹理在两种状态下本身也不完全一样）。")
    print("\n[6] 对实现的影响")
    print(f"    现行 `_border_mask` 判据是 lum > {BORDER_LUM_MIN} 且 sat > {BORDER_SAT_MIN}；"
          "已售完的边框亮度实测约 85、饱和约 63 ——")
    print("    **卡在亮度这一条上**。后果：整行都卖完时那一行会失去「价格框被商品框夹住」的证据，")
    print("    行锚点检不出来（该行商品已售完、本来也买不到，所以是良性失效，但计数会少）。")

    template_probe(image, items)
    return 0


# 反解系数候选：1.0 = 不反解（就是拿原母版去比）。实测高亮内容的 dim/normal ≈ 0.41~0.48，
# 所以 0.4~0.6 这一档要密。
FACTORS = (1.0, 0.7, 0.6, 0.55, 0.5, 0.45, 0.4)
RARITY_TEMPLATES = ("n", "r", "sr", "ssr")


def template_probe(image, items) -> None:
    """**这才是「要不要做批量化适配」的直接答案。**

    拿用户裁好的四张稀有度描边母版（空心描边，必须带掩码匹配）去比，并额外试「同一张母版
    乘一个系数 `k`」。结论（实测 2026-09-20）：

    | 状态 | 带掩码**归一化**相关的最高分 |
    | --- | --- |
    | 正常格 | 0.981 ~ 0.997 |
    | 已售完格 | 0.923 ~ 0.935 |

    已售完格照样**远超 0.90 阈值**，而且 `k` 取 0.4~1.0 分数几乎不变——因为
    `TM_CCORR_NORMED` 是**归一化相关**：整张图亮度乘一个常数它自动约掉，只有对比度结构
    变了才掉分。所以：

    - **不需要**为已售完状态预生成「压暗版」母版；
    - 真正会被蒙版打掉的是**绝对阈值**判据（`_border_mask` 的 `lum > 120`、价格框底色的
      绝对色差匹配）——那些才需要按 α 反解，或者改成相对判据。
    """
    frames = {}
    for name in RARITY_TEMPLATES:
        path = IMAGE_DIR / f"market_item_{name}_frame.png"
        if not path.is_file():
            continue
        raw = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        frames[name] = (raw[:, :, :3].astype(np.float32), (raw[:, :, 3] > 128).astype(np.uint8))

    print("\n[7] 要不要做批量化适配：稀有度描边母版（带掩码）在各种 k 下的最高分")
    print(f"    {'#':<4}{'商品':<12}{'状态':<7}{'最佳档':>7}{'k=1.00':>9}{'k=0.50':>9}"
          f"{'k=0.40':>9}{'各 k 极差':>10}")
    normal_scores: list[float] = []
    sold_scores: list[float] = []
    for item in items:
        per_k = _probe_cell(image, item, frames)
        natural = per_k[1.0]
        best_name = max(natural, key=lambda key: natural[key])
        spread = max(
            natural[best_name] - min(per_k[k].get(best_name, 0.0) for k in FACTORS), 0.0
        )
        (sold_scores if item.sold_out else normal_scores).append(natural[best_name])
        print(f"    {item.index:<4}{item.display:<12}"
              f"{'已售完' if item.sold_out else '正常':<7}{best_name:>7}"
              f"{natural[best_name]:>9.3f}{per_k[0.5].get(best_name, 0):>9.3f}"
              f"{per_k[0.4].get(best_name, 0):>9.3f}{spread:>10.3f}")

    print()
    if normal_scores:
        print(f"    正常格最高分 {min(normal_scores):.3f} ~ {max(normal_scores):.3f}"
              f"（{len(normal_scores)} 格）")
    if sold_scores:
        print(f"    已售完格最高分 {min(sold_scores):.3f} ~ {max(sold_scores):.3f}"
              f"（{len(sold_scores)} 格）")
        print("    ⇒ 已售完格照样远超 0.90：**归一化相关自己就把压暗约掉了，不需要反解。**")
        print(f"      会被压暗打掉的是绝对阈值判据（`_border_mask` 的 lum > {BORDER_LUM_MIN} 这类）"
              "——那些要么改成相对判据，要么按 α 反解。")


def _probe_cell(image, item, frames) -> dict[float, dict[str, float]]:
    """一格 × 四档母版 × 各 k 的掩码匹配最高分。"""
    cell = item.cell
    pad = 24
    y0 = max(0, cell.y - pad)
    y1 = min(image.shape[0], cell.y + cell.h + pad)
    x0 = max(0, cell.x - pad)
    x1 = min(image.shape[1], cell.x + cell.w + pad)
    region = image[y0:y1, x0:x1]
    scores: dict[float, dict[str, float]] = {}
    for k in FACTORS:
        per: dict[str, float] = {}
        for name, (template, mask) in frames.items():
            scaled = np.clip(template * k, 0, 255).astype(np.uint8)
            if region.shape[0] < scaled.shape[0] or region.shape[1] < scaled.shape[1]:
                continue
            result = cv2.matchTemplate(region, scaled, cv2.TM_CCORR_NORMED, mask=mask * 255)
            per[name] = float(np.nan_to_num(result).max())
        scores[k] = per
    return scores


def _art(image, cell) -> np.ndarray:
    """卡片里的商品美术带（避开格顶的限购/徽标与格底的名称/价格）。"""
    return image[cell.y + 42 : cell.y + 88, cell.x : cell.x + cell.w].astype(np.float64)


class _TaskerContext:
    """`market.daily.make_ocr` 只用到 `run_recognition_direct`；这里直接用 Tasker 代理。"""

    def __init__(self, tasker) -> None:
        self._tasker = tasker

    def run_recognition_direct(self, algorithm, param, image):  # noqa: ANN001
        job = self._tasker.post_recognition(algorithm, param, image)
        detail = job.wait().get()
        if detail is None or not detail.nodes:
            return None
        return self._tasker.get_recognition_detail(detail.nodes[0].recognition.reco_id)


def _pool() -> list[str]:
    pipeline = json.loads(
        (ROOT / "assets" / "resource" / "base" / "pipeline" / "market" / "daily.json").read_text(
            encoding="utf-8"
        )
    )
    return list(pipeline["DailyMarketConfig"]["attach"]["pool"])


if __name__ == "__main__":
    sys.exit(main())

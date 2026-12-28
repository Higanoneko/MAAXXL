#!/usr/bin/env python3
"""量取**商品框 / 价格框**的纵向几何（行锚定的标定依据）。

## 要回答的问题

`market.infra.layout` 的行顶一直不可靠（实测 402 / 628 / 940），而**价格框上沿**很稳
（实测 572 / 757 / 943）。要改成「用价格框锚定行」，必须先量清楚三件事，
并且要在**多张截图**上成立（只在一张图上拟合出来的常量不算标定）：

1. 商品框（card）的**上沿 / 下沿** —— 真实格顶与格高；
2. 价格框的**上沿 / 下沿** —— 真实价格条几何；
3. 两者的**偏移** —— 由它把价格框换算回格顶，并检查它在行与行、图与图之间是否恒定。

## 判据（都在 720 短边基准上标定，按 scale 换算）

- **边框像素**：够亮且有颜色（`sat > 60 且 lum > 110`）——商品框描边、分隔条都是它；
- **价格底色**：与 `rgb(38,40,35)` 的通道差 ≤ 14；
- **商品框左右边沿**：整幅高度上「边框像素占比高」的 x 段（竖描边是贯穿整卡的直线）；
- **商品框上/下沿与分隔条**：在**卡宽 x 区间**里「边框像素占比高」的 y 段（横线横跨整卡）；
- **价格框**：在**卡内部 x 区间**（去掉左右描边）里「价格底色占比高」的 y 段。

**为什么价格框的判据要限定在「卡内部」**：页面背景与价格底色几乎同色（实测背景亮度
35.6，价格底 37.7），全画面找价格底色会把**卡片之间的空隙**也当成价格条（实测多出
y=606..621 与 y=977..1123 两段假条）。而价格框**在商品框内部**——它的左右两侧紧邻
描边，卡外是页面背景——所以「只在卡内部、并且该 y 上卡左右描边存在」才是价格框。

    .venv\\Scripts\\python.exe -m tools.measure.rows [图片 ...]
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

from tools.paths import EVIDENCE as EVIDENCE_DIR, ROOT

sys.path.insert(0, str(ROOT / "agent"))

from market.infra.layout import PRICE_BG_TOLERANCE, _near_price_bg  # noqa: E402

REFERENCE_SHORT_SIDE = 720

# 边框像素：够亮 且 有颜色。
# **这是本工具自己的量取阈值，故意比生产判据（`layout.BORDER_LUM_MIN/SAT_MIN`
# = 120/50）更宽松**：量取时宁可多找出几条候选线再人工核对，识别时则要严。
# 名字带 `MEASURE_` 前缀就是为了不和生产的同名常量混淆——两者是不同的东西。
MEASURE_BORDER_SAT_MIN = 60
MEASURE_BORDER_LUM_MIN = 110

# 竖描边：整幅高度上至少这么大比例的行是边框像素
EDGE_ROW_RATIO = 0.25
# 横线/价格条：在卡宽（或卡内宽）内至少这么大比例的像素命中
LINE_COVERAGE = 0.60
# 连续多少行才算一段
MIN_RUN = 4

DEFAULT_IMAGES = [
    EVIDENCE_DIR / "daily-market" / "market-grid-training.png",
    EVIDENCE_DIR / "daily-market" / "market-grid-live.png",
    EVIDENCE_DIR / "daily-market" / "market-grid-20260918.png",
    EVIDENCE_DIR / "daily-market" / "zone-model-run1.png",
    EVIDENCE_DIR / "daily-market" / "zone-model-run2.png",
]


def _runs(flags: np.ndarray, *, min_len: int, gap: int = 0) -> list[tuple[int, int]]:
    """连续 True 的段（可先合并近距离段）。"""
    raw: list[list[int]] = []
    start: int | None = None
    for index, value in enumerate(flags):
        if value and start is None:
            start = index
        elif not value and start is not None:
            raw.append([start, index - 1])
            start = None
    if start is not None:
        raw.append([start, len(flags) - 1])

    merged: list[list[int]] = []
    for run in raw:
        if merged and run[0] - merged[-1][1] <= gap:
            merged[-1][1] = run[1]
        else:
            merged.append(run)
    return [(a, b) for a, b in merged if b - a + 1 >= min_len]


def _card_column_spans(border: np.ndarray, scale: float) -> list[tuple[int, int]]:
    """商品框的左右 x 区间：竖描边在整幅高度上都是边框像素。"""
    height = border.shape[0]
    column = border.mean(axis=0)
    edges = _runs(column >= EDGE_ROW_RATIO, min_len=max(1, int(scale)), gap=int(round(3 * scale)))
    if len(edges) < 2:
        return []
    # 相邻两条竖描边（左、右）配成一卡：宽度落在合法范围内
    min_w, max_w = int(round(100 * scale)), int(round(240 * scale))
    spans: list[tuple[int, int]] = []
    for index in range(len(edges) - 1):
        left = edges[index][0]
        right = edges[index + 1][1]
        if min_w <= right - left + 1 <= max_w:
            spans.append((left, right))
    return spans


def _horizontal_lines(border: np.ndarray, x0: int, x1: int, scale: float) -> list[tuple[int, int]]:
    """卡宽内的横线（卡上沿、分隔条、卡下沿）。"""
    band = border[:, x0 : x1 + 1]
    return _runs(band.mean(axis=1) >= LINE_COVERAGE, min_len=MIN_RUN, gap=int(round(2 * scale)))


def _price_rows(price: np.ndarray, border: np.ndarray, x0: int, x1: int, scale: float) -> list[tuple[int, int]]:
    """卡内部的价格框 y 段。

    两个条件同时成立才算价格框（这是与「页面背景」区分的全部依据）：

    1. 卡**内部**（去掉左右描边，各内缩一个描边宽）价格底色占比高；
    2. 该 y 上卡的**左右描边仍然存在**——页面背景那种「整行都是深色」的 y 没有描边。
    """
    inset = max(1, int(round(6 * scale)))
    ix0, ix1 = x0 + inset, x1 - inset
    if ix1 - ix0 < 8:
        return []
    inside = price[:, ix0 : ix1 + 1].mean(axis=1) >= LINE_COVERAGE
    edge_x = list(range(x0, x0 + inset)) + list(range(x1 - inset + 1, x1 + 1))
    edge_x = [x for x in edge_x if 0 <= x < border.shape[1]]
    edge = border[:, edge_x].mean(axis=1) >= 0.5 if edge_x else np.zeros(border.shape[0], dtype=bool)
    return _runs(inside & edge, min_len=MIN_RUN, gap=int(round(2 * scale)))


def measure(path: Path) -> None:
    image = np.array(Image.open(path).convert("RGB")).astype(np.int16)
    height, width = image.shape[:2]
    scale = min(height, width) / REFERENCE_SHORT_SIDE
    sat = image.max(axis=2) - image.min(axis=2)
    lum = image.mean(axis=2)
    border = (sat > MEASURE_BORDER_SAT_MIN) & (lum > MEASURE_BORDER_LUM_MIN)
    # **用生产的同一套判据量价格底色**（含「两种通道序都试」）——否则量出来的边界
    # 与生产算出来的不是一回事，标定就白做了。图上这里是 RGB、生产多数喂 BGR，
    # 正是靠 `_near_price_bg` 才两边一致。
    price = _near_price_bg(image.astype(np.int16), PRICE_BG_TOLERANCE)

    print(f"=== {path.name}  {width}×{height}  scale={scale:.3f} ===")
    spans = _card_column_spans(border, scale)
    if not spans:
        print("  未找到商品框竖描边")
        print()
        return
    lefts = [a for a, _b in spans]
    print(f"  卡 x 区间（前 3 个）：{spans[:3]}  共 {len(spans)} 张卡")
    if len(lefts) >= 2:
        deltas = [lefts[i + 1] - lefts[i] for i in range(len(lefts) - 1)]
        print(f"  卡左沿 x：{lefts}  周期={deltas}")

    for index, (x0, x1) in enumerate(spans[:3], start=1):
        lines = _horizontal_lines(border, x0, x1, scale)
        prices = _price_rows(price, border, x0, x1, scale)
        print(f"  --- 第 {index} 列（x {x0}..{x1}，卡宽 {x1 - x0 + 1}）---")
        print(f"      横线 y 段：{lines}")
        print(f"      价格框 y 段：{prices}")
        for top, bottom in prices:
            # 该价格框上方最近的一条横线 = 分隔条；再往上第一条 = 卡上沿
            above = [line for line in lines if line[1] < top]
            if not above:
                continue
            divider = above[-1]
            card_top = above[-2][0] if len(above) >= 2 else None
            card_bottom = next((line[1] for line in lines if line[0] > bottom), None)
            offset = f"{top - card_top}" if card_top is not None else "?"
            card_h = f"{card_bottom - card_top + 1}" if card_top is not None and card_bottom else "?"
            print(
                f"      价格框 y {top}..{bottom}（高 {bottom - top + 1}）；"
                f"分隔条 {divider}；卡上沿 {card_top}；卡下沿 {card_bottom}；"
                f"价格框上沿→卡上沿 = {offset}；卡高 = {card_h}"
            )
    print()


def main() -> int:
    paths = [Path(arg) for arg in sys.argv[1:]] or DEFAULT_IMAGES
    for path in paths:
        if not path.exists():
            print(f"跳过（不存在）：{path}")
            continue
        measure(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

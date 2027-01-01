"""按**颜色分界**在商品格内定位价格框（纯函数，无框架依赖）。

用户定稿的顺序：**先定位商品框 → 得到商品所在区域 → 再在区域内按颜色分界定位价格框**。
方法**不使用任何「检测框高度」**，因此不会像按格高取比例那样在行高不稳时飘走。

## 为什么不能用格高

价格框**包含在商品框内部**，两者之间有一条明确的颜色分界：

```
     商品美术 / 亮分隔条        ← 商品框内侧
     ─────────────────────
     深色价格框 rgb(38,40,35)   ← 价格框（左端币种图标、右侧价格数字）
     ─────────────────────
     商品框底部描边
```

因此边界可以直接从颜色跳变读出来，**不需要知道格高**。这一点不是洁癖：实测检测出的格高
并不稳定（旧实现给出 198 / 180 / 192 三个值），任何「格顶 + 格高 × 比例」的定位都会飘——
旧实现按 0.55 倍格高起搜，第 1、2 行裁到了商品名、第 3 行落到了内容之外的空底。

## 两条定位路径

1. **优先用上游的行锚点**：`market.infra.layout.detect_layout` 已经把每一行价格框的上沿
   （`GridLayout.price_tops`）用**全局**判据定出来了（价格框被商品框竖描边夹住 + 上沿紧接
   亮分隔条），比单格判据稳得多。传 `price_top=` 进来时，只在其附近取实际边界；
2. **没有锚点时单格自查**：在格内逐行统计「接近价格框底色」的像素占比，取占比高、连续、
   高度合理、且**上沿紧接亮分隔条**的那一段。取**最靠下**的一段——价格框在格内下部。

**为什么必须带「上沿紧接亮分隔条」这一条**：已售完的格子里价格条换成了「已售完」字样
（底色不再匹配），而商品美术下方的**卡片底色区也是深色**，实测会长达 28px 并骗过高度判据
（`zone-model-run1.png` 第 2 行第 1 格）。加了分隔条判据之后这类格正确返回 `found=False`，
交给「已售完」OCR 确认。

## 找不到 ≠ 没有价格条

已售完时价格条底色不同，因此按底色会找不到。此时 `found=False`，而 `price_region()` 仍会
返回一条可用的 ROI（由价格框上沿 + 典型框高退化得来），供「已售完」OCR 使用。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from .grid import CellRect
from .layout import PRICE_BG_RGB, PRICE_BG_TOLERANCE, REFERENCE_SHORT_SIDE, _near_price_bg

# 价格框横向占一格宽的比例。实测格宽 143、价格框 x 18..129（相对格相位 13：+5..+116）
# ⇒ 0.03~0.85。往内收一点，避开左右描边与格间空隙。
BAR_X_RANGE = (0.03, 0.85)

# 一行里至少这么大比例的像素接近底色，才算价格框的一行
ROW_COVERAGE = 0.55
# 价格框的高度范围（720 基准，按缩放换算）。
# 下限同时排除「商品美术下方一小段深色底」这类假条，上限排除「整块卡片底色」。
MIN_BAR_HEIGHT, MAX_BAR_HEIGHT = 18, 40
# 价格框被价格数字/币种图标打断时允许合并的最大空档（720 基准）。
# 实测第 3 行的金币价格（15,000）把 25px 的条从中间打断 **15px**，取 20 留余量；
# 不合并的话上下两截都过不了高度下限（实测第 3 行的第 3~5 格因此漏判，覆盖率明明有 0.94）。
#
# 放宽空档在这里是安全的：合并的两条硬边界是价格框上下两侧的亮分隔条 / 卡底描边
# （见 `find_price_bar` 的 `blocked`），商品美术的深色底不会被并进来。
MERGE_GAP = 20

# 亮分隔条判据（与 `layout` 的边框判据同一套颜色事实）
DIVIDER_LUM_MIN = 120
DIVIDER_SAT_MIN = 50
DIVIDER_MIN_COVERAGE = 0.40
# 价格框上沿往上这么多像素内要有分隔条
DIVIDER_LOOKBACK = 8

# 上游给了价格框上沿时，允许在它附近 ±这么多像素内取实际边界
TOP_SLACK = 4
# 量价格框横向范围时取哪几行：从框上沿往下第 H_BAND_OFFSET 行起、共 H_BAND_HEIGHT 行。
# 第 1 行是抗锯齿过渡，再往下就会被币种图标与价格数字切断（见 `_box_from_run`）。
H_BAND_OFFSET, H_BAND_HEIGHT = 1, 3
# 找不到价格框底色时（已售完）退化的 ROI 高度（720 基准；实测正常框高 25）
FALLBACK_BAR_HEIGHT = 25

# 价格文本：去掉千分位后只剩数字
PRICE_DIGITS = re.compile(r"[0-9]+")
# 单个 0 → 免费
FREE_PRICE = re.compile(r"^0$")


@dataclass(frozen=True)
class PriceBar:
    """一格的价格框定位结果。"""

    found: bool
    box: tuple[int, int, int, int]
    coverage: float
    # 价格框上沿（绝对 y）。`found=False` 时它是**退化的锚点**：传了 `price_top` 就是那个锚点，
    # 没传就是格顶——调用方要判「有没有真的找到框」请用 `found`，不要用 `top != 0`。
    top: int = 0

    @property
    def height(self) -> int:
        return self.box[3]


def _scale_of(screen: np.ndarray) -> float:
    return min(screen.shape[0], screen.shape[1]) / REFERENCE_SHORT_SIDE


def _px(value: float, scale: float) -> int:
    return max(1, int(round(value * scale)))


def _bar_columns(cell: CellRect, width: int) -> tuple[int, int]:
    """价格框横向覆盖的列（在格内，避开左右描边与格间空隙）。"""
    x0 = max(0, cell.x + int(round(cell.w * BAR_X_RANGE[0])))
    x1 = min(width, cell.x + int(round(cell.w * BAR_X_RANGE[1])))
    return x0, max(x0, x1)


def _runs(flags: np.ndarray, *, max_gap: int, blocked: np.ndarray | None = None) -> list[tuple[int, int]]:
    """连续 True 的段（空档 ≤ `max_gap` 算同一段，`blocked` 的行不许跨越）。"""
    runs: list[tuple[int, int]] = []
    start: int | None = None
    last = -1
    for index, value in enumerate(flags):
        if not value:
            continue
        if start is None:
            start = index
        else:
            crossed = blocked is not None and bool(blocked[last + 1 : index].any())
            if index - last - 1 > max_gap or crossed:
                runs.append((start, last))
                start = index
        last = index
    if start is not None:
        runs.append((start, last))
    return runs


@dataclass(frozen=True)
class _CellProfile:
    """一格的价格框证据：逐像素的底色判定、逐行的覆盖率与分隔条判定、横向范围。"""

    x0: int
    x1: int
    near: np.ndarray
    coverage: np.ndarray
    divider: np.ndarray
    y_top: int


def _profile(
    screen: np.ndarray, cell: CellRect, target: np.ndarray, tol: int
) -> _CellProfile | None:
    """截出这一格的价格框证据。

    **只在这一格的范围内算，不整幅算。** 实测（720×1280，15 格）：

    | 做法 | 耗时 |
    | --- | --- |
    | 逐格算（本实现）| 28 ms |
    | 整幅算一次再切片 | 45 ms |

    整幅是 921k 像素，而 15 格的并集只有约 295k——批量并不划算（格间空隙是白算的）。
    """
    height, width = screen.shape[:2]
    x0, x1 = _bar_columns(cell, width)
    y0 = max(0, cell.y)
    y1 = min(height, cell.y + cell.h)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    region = screen[y0:y1, x0:x1].astype(np.int16)
    near = _near_price_bg(region, tol)
    lum = region.mean(axis=2)
    sat = region.max(axis=2) - region.min(axis=2)
    bright = (lum > DIVIDER_LUM_MIN) & (sat > DIVIDER_SAT_MIN)
    return _CellProfile(
        x0=x0,
        x1=x1,
        near=near,
        coverage=near.mean(axis=1),
        divider=bright.mean(axis=1) >= DIVIDER_MIN_COVERAGE,
        y_top=y0,
    )


def _box_from_run(
    profile: _CellProfile, top: int, bottom: int, width: int, scale: float
) -> tuple[int, int, int, int]:
    """定价格框的横向范围。

    **取价格框顶上第 2~4 行来量**，既不用整条也不用中线：

    - 第 1 行是描边与底色的抗锯齿过渡，按它量会把右端截短（实测第 2 行第 1 格只量到
      x 129 而不是 138）；
    - 中线会被币种图标与价格数字切断。图标竖直方向不矮，实测第 1 行第 1 格的图标
      一直顶到价格框第 3 行，按 8 行取平均会把左沿从 +4 推到 +20；
    - 顶上第 2~4 行既干净又稳定：实测 45 格全部给出**同一个左沿（相对格左上 +4）**。
    """
    start = max(0, top - profile.y_top + _px(H_BAND_OFFSET, scale))
    stop = min(profile.near.shape[0], start + _px(H_BAND_HEIGHT, scale))
    rows = profile.near[start:stop]
    if rows.size == 0:
        return profile.x0, top, profile.x1 - profile.x0, bottom - top + 1
    flags = rows.mean(axis=0) >= 0.6
    spans = _runs(flags, max_gap=max(2, (profile.x1 - profile.x0) // 12))
    if not spans:
        return profile.x0, top, profile.x1 - profile.x0, bottom - top + 1
    left, right = max(spans, key=lambda item: item[1] - item[0])
    x = profile.x0 + left
    return x, top, min(width - x, right - left + 1), bottom - top + 1


def find_price_bar(
    screen: np.ndarray,
    cell: CellRect,
    *,
    price_top: int | None = None,
    price_bg: tuple[int, int, int] | None = None,
    tolerance: int | None = None,
    scale: float | None = None,
) -> PriceBar:
    """按**颜色分界**在格内定位价格框。

    `screen` 与 `cv2.imread` 一致（**BGR**）。`price_bg` 是**通道无关**的：默认常量按 RGB 写
    （`rgb(38,40,35)`，与文档一致），但 `_profile` 用的是「逐通道最大差 ≤ 容差」，
    而三个通道值彼此相差 ≤5 < 容差 14，所以传 RGB 或 BGR 得到的结果一样——
    调用方不必为通道序操心（`market.infra.badge.blue_pixels` 那种**只看蓝通道**的判据才必须 BGR）。

    `price_top` 是这一行价格框的上沿，来自 `GridLayout.price_tops`（**推荐传**：它是全局判据
    定出来的，单格自查在已售完的格子上会误判）。

    返回 `PriceBar`；`found=False` 时 `box` 退化为「价格框上沿 + 典型框高」的一条 ROI，
    通常意味着该格已售完（价格条换成了别的底色），交给「已售完」OCR 确认。
    这种情况下如果连 `price_top` 都没传，就退化成整格——调用方应改用 `found` 判读。

    **耗时**：单格约 1.9ms（每格只在自己范围内算颜色，见 `_profile`）。
    """
    fallback_top = price_top if price_top is not None else cell.y
    if screen is None or screen.size == 0:
        return PriceBar(False, (cell.x, cell.y, cell.w, cell.h), 0.0, fallback_top)
    scale = scale if scale is not None else _scale_of(screen)
    target = np.array(price_bg or PRICE_BG_RGB, dtype=np.int16)
    tol = tolerance if tolerance is not None else PRICE_BG_TOLERANCE
    profile = _profile(screen, cell, target, tol)
    if profile is None:
        return PriceBar(False, (cell.x, cell.y, cell.w, cell.h), 0.0, fallback_top)

    min_h, max_h = _px(MIN_BAR_HEIGHT, scale), _px(MAX_BAR_HEIGHT, scale)
    lookback = _px(DIVIDER_LOOKBACK, scale)
    width = screen.shape[1]
    dark = profile.coverage >= ROW_COVERAGE

    if price_top is not None:
        # 有上游锚点：只在它附近取实际边界（**不是**按格高算出来的位置）
        slack = _px(TOP_SLACK, scale)
        lo = max(0, price_top - profile.y_top - slack)
        hi = min(len(dark), price_top - profile.y_top + max_h)
        window = np.zeros_like(dark)
        window[lo:hi] = dark[lo:hi]
        # 合空档同样不许跨越亮分隔条 / 卡底描边：否则格高给大一点时，价格框会越过卡底描边
        # 与卡片下方的页面背景连成一条（实测格高 200 时高度从 26 涨到 40）。
        runs = _runs(window, max_gap=_px(MERGE_GAP, scale), blocked=profile.divider)
        best = None
        for start, end in runs:
            if end - start + 1 < min_h:
                continue
            if best is None or abs(profile.y_top + start - price_top) < abs(
                profile.y_top + best[0] - price_top
            ):
                best = (start, end)
        if best is not None:
            top = profile.y_top + best[0]
            bottom = min(profile.y_top + best[1], top + max_h - 1)
            box = _box_from_run(profile, top, bottom, width, scale)
            span = profile.coverage[best[0] : best[1] + 1]
            return PriceBar(True, box, float(span.mean()), top)
        box = (profile.x0, price_top, profile.x1 - profile.x0, _px(FALLBACK_BAR_HEIGHT, scale))
        window_cov = profile.coverage[max(0, lo) : max(1, hi)]
        return PriceBar(False, box, float(window_cov.max()) if window_cov.size else 0.0, price_top)

    # 无锚点：单格自查。取「占比高 + 连续 + 高度合理 + 上沿紧接亮分隔条」的**最靠下**一段。
    runs = _runs(dark, max_gap=_px(MERGE_GAP, scale), blocked=profile.divider)
    best: tuple[int, int] | None = None
    for start, end in runs:
        if not (min_h <= end - start + 1 <= max_h):
            continue
        above = profile.divider[max(0, start - lookback) : start]
        if above.size == 0 or not bool(above.any()):
            continue
        best = (start, end)
    if best is not None:
        top = profile.y_top + best[0]
        span = profile.coverage[best[0] : best[1] + 1]
        return PriceBar(
            True,
            _box_from_run(profile, top, profile.y_top + best[1], width, scale),
            float(span.mean()),
            top,
        )
    return PriceBar(
        False,
        (profile.x0, profile.y_top, profile.x1 - profile.x0, cell.h),
        float(profile.coverage.max()) if profile.coverage.size else 0.0,
        profile.y_top,
    )


def price_region(
    screen: np.ndarray,
    cell: CellRect,
    *,
    price_top: int | None = None,
    scale: float | None = None,
) -> tuple[int, int, int, int]:
    """价格区域的绝对 ROI：价格框的实际范围；已售完（找不到底色）时按上沿退化。

    这是**读价格 / 数币种蓝像素 / 认「已售完」**三件事共用的区域。它同样不依赖格高：

    - 传了 `price_top`（= `GridLayout.price_tops` 里这一行的锚点）⇒ 一定返回价格区域，
      正常情况下是颜色分界定出的实际框，已售完时是「上沿 + 典型框高」；
    - 没传锚点 ⇒ 只能靠单格颜色自查，找不到（已售完）时退回整格，
      调用方应改用 `find_price_bar()` 看 `found` 字段。
    """
    bar = find_price_bar(screen, cell, price_top=price_top, scale=scale)
    if bar.found or price_top is not None:
        return bar.box
    return cell.x, cell.y, cell.w, cell.h


def is_free_price(text: str) -> bool:
    """价格文本是否为单个 `0`（免费商品的判据）。"""
    digits = "".join(PRICE_DIGITS.findall(text or ""))
    return bool(FREE_PRICE.match(digits))


def price_text_roi(bar: PriceBar, cell: CellRect) -> tuple[int, int, int, int]:
    """价格**数字**的区域：价格框内、跳过左侧币种图标。

    **左侧切在哪里**（实测，训练图 15 格；坐标都相对价格框左沿）：币种图标是价格框左端
    的一块图形，占 +1..+27（其中含近白高光，所以不能靠「找白字」把它和数字分开）；
    价格数字右对齐，左缘随位数往左走——单个 `0` 在 +97，6 位的 `250,000` 一直到 **+30**。
    所以切在 0.20 格宽（= +28）：越过图标 1px，离最长的数字还有 2px。

    **这个余量很薄是游戏 UI 本身决定的**（图标 28px + 6 位数字约 72px，价格框总宽 112px）。
    位数再长就会与图标相撞，届时要改成按颜色实测图标右缘。回归见
    `tests/market/test_price_geometry.py::test_price_text_roi_does_not_clip_the_leading_digit`。
    """
    x, y, w, h = bar.box
    icon_w = round(cell.w * 0.20)
    return x + icon_w, y, max(1, w - icon_w), h

"""商品格布局检测的单元测试。

检测逻辑是**布局无关**的核心：先看图把格子找出来，之后所有定位相对格子矩形做。
因此它必须在不预设行列数的前提下，对一批不同画面给出正确结果。

测试数据是仓库里的实机证据图（不是合成图），所以这些断言跑的是真实像素分布。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from tests import ROOT
from market.infra.grid import CellRect
from market.infra.layout import (
    _Bounds as Bounds,
    _column_spans as column_spans,
    _expected_columns as expected_columns,
    detect_layout,
)

EVIDENCE = ROOT / "DevDocs" / "evidence" / "daily-market"

# (图片, 期望行数, 期望列数)。列数由图像决定，因此这里断言「检测结果 == 实际排列」。
CASES = [
    (EVIDENCE / "MarketItemColor_All.png", 3, 5),
    (EVIDENCE / "market-grid-live.png", 3, 5),
    (EVIDENCE / "market-grid-20260918.png", 3, 5),
    (EVIDENCE / "zone-model-run1.png", 3, 5),
]


def load(path: Path) -> np.ndarray:
    return np.array(Image.open(path).convert("RGB"))


def find_image(name: str) -> Path:
    return EVIDENCE / name


@pytest.mark.evidence
@pytest.mark.parametrize(("path", "rows", "cols"), CASES, ids=lambda value: getattr(value, "name", str(value)))
def test_detects_the_row_and_column_counts(path: Path, rows: int, cols: int):
    layout = detect_layout(load(path))
    assert (layout.rows, layout.cols) == (rows, cols), layout.summary()


@pytest.mark.evidence
@pytest.mark.parametrize(("path", "_rows", "_cols"), CASES, ids=lambda value: getattr(value, "name", str(value)))
def test_cells_are_equally_spaced(path: Path, _rows: int, _cols: int):
    """列等距：相邻格中心间距应等于列周期（实测 143）。

    这是「按相对位置定位」成立的前提——中心间距一旦不等距，偏移换算就会漂。
    最后一格会被画面右缘截断（720 不是 143 的整数倍），因此容差放到半个格宽以内。
    """
    layout = detect_layout(load(path))
    assert layout.col_pitch > 0
    for row in range(layout.rows):
        cells = layout.row_cells(row)
        centers = [cell.center[0] for cell in cells]
        gaps = [centers[i + 1] - centers[i] for i in range(len(centers) - 1)]
        assert all(abs(gap - layout.col_pitch) <= 15 for gap in gaps), (row, gaps)


@pytest.mark.evidence
@pytest.mark.parametrize(("path", "_rows", "_cols"), CASES, ids=lambda value: getattr(value, "name", str(value)))
def test_rows_are_detected_in_order_without_overlap(path: Path, _rows: int, _cols: int):
    """行必须按 y 递增、互不重叠，且高度一致。

    行顶由**价格框上沿**锚定（价格框在商品框内部、颜色有明显分界），所以行距天然一致
    （实测 185.5）；格高是商品框的高度 168，**不等于行距**。这两条一起锁住
    「用颜色分界而不是用格高」这个改动的结果。
    """
    layout = detect_layout(load(path))
    tops = [layout.row_cells(row)[0].y for row in range(layout.rows)]
    assert tops == sorted(tops)
    heights = {layout.row_cells(row)[0].h for row in range(layout.rows)}
    assert max(heights) - min(heights) <= 2, heights
    for row in range(layout.rows - 1):
        bottom = layout.row_cells(row)[0].y + layout.row_cells(row)[0].h
        assert bottom <= layout.row_cells(row + 1)[0].y, row
    # 行距必须一致（价格框上沿锚定的直接推论），且明显大于格高
    pitches = [tops[i + 1] - tops[i] for i in range(len(tops) - 1)]
    assert all(abs(pitch - pitches[0]) <= 3 for pitch in pitches), pitches
    assert pitches[0] > layout.cell_height(), (pitches, layout.cell_height())


# 逐像素真值（`tools/measure/rows.py` 量出）。**每张图一套**：它们不是同一次截图，
# 商品框上沿差 1px 是正常的。
TRUTH = {
    "MarketItemColor_All.png": ((437, 624, 809), (573, 758, 944), 168, 143),
    "market-grid-training.png": ((437, 623, 808), (572, 757, 943), 168, 143),
}
# 容差 3px：两个来源各约 1px——价格框上沿本身 ±1px 抖动；
# 偏移由**检测出的**列周期换算（降采样时测得 142 而非 143），四舍五入再差 1~2px。
TOP_TOLERANCE = 3
TRUTH_COL_X = (13, 156, 299, 442, 585)


def _truth(name: str):
    return TRUTH[name]


TRUTH_COL_X = (13, 156, 299, 442, 585)


@pytest.mark.evidence
@pytest.mark.parametrize("name", tuple(TRUTH))
def test_rows_are_anchored_on_the_price_box_top(name: str):
    """**核心回归**：行顶 = 价格框上沿 − 列周期 × 0.943，逐像素对上商品框上沿。

    旧实现由横线配对定行，给出 402 / 628 / 940（行 2、3 偏低 41 / 167），
    因为它把顶部海报的下沿（46px 厚的假线）也当成了横线。
    """
    truth_tops, truth_price, truth_h, _pitch = _truth(name)
    layout = detect_layout(load(find_image(name)))
    tops = tuple(layout.row_cells(row)[0].y for row in range(layout.rows))
    assert len(tops) == len(truth_tops), (tops, truth_tops)
    assert all(
        abs(got - want) <= TOP_TOLERANCE for got, want in zip(tops, truth_tops)
    ), tops
    assert len(layout.price_tops) == len(truth_price), layout.price_tops
    assert all(
        abs(got - want) <= TOP_TOLERANCE for got, want in zip(layout.price_tops, truth_price)
    ), layout.price_tops
    assert abs(layout.cell_height() - truth_h) <= TOP_TOLERANCE, layout.cell_height()


@pytest.mark.evidence
def test_price_tops_stay_aligned_with_rows():
    """**核心回归**：`price_tops` 与行一一对应，不能多出被行距守卫丢掉的假条。

    放宽条数判据后，`zone-model-run1.png` 在 y=630 多出一个候选价格框；它被行距守卫
    正确丢弃，但若 `price_tops` 仍取「全部候选」，锚点就会与行错位一格——
    价格 OCR 会去错的行上裁图，而且**不会报错**。
    """
    for name in (
        "zone-model-run1.png",
        "market-grid-training.png",
    ):
        layout = detect_layout(load(EVIDENCE / name))
        assert len(layout.price_tops) == layout.rows, (name, layout.price_tops, layout.rows)
        for row in range(layout.rows):
            cell = layout.row_cells(row)[0]
            anchor = layout.row_price_top(row)
            # 锚点必须落在这一行的纵向范围内
            assert cell.y < anchor < cell.y + cell.h, (name, row, cell, anchor)
    assert layout.row_price_top(layout.rows) is None


@pytest.mark.evidence
@pytest.mark.parametrize(
    "name",
    (
        "market-grid-training.png",
        "market-grid-live.png",
        "market-grid-20260918.png",
        "zone-model-run1.png",
    ),
)
def test_detection_is_channel_order_agnostic(name: str):
    """**核心回归**：RGB 与 BGR 必须给出同一个结果。

    这个契约一直写在文档里，但**判据本身曾经是通道序相关的**：价格框底色常量按 RGB 记
    `rgb(38,40,35)`，而喂进来的图有的 RGB、有的 BGR；三个通道虽然只差 ≤5，
    可像素本身可能正好贴着容差边——实测 `market-grid-live.png` / `market-grid-20260918.png`
    的价格条是 `rgb(52,51,47)`（按 RGB 序差 14 命中、按 BGR 序差 17 失配），
    于是那两张图**一个价格框都检不出来**，静默退回横线配对（格顶 402/628/940）。
    现在 `_near_price_bg` 把两种通道序都试一遍，才真正做到与序无关。
    """
    rgb = load(EVIDENCE / name)
    bgr = rgb[..., ::-1].copy()
    first, second = detect_layout(rgb), detect_layout(bgr)
    assert (first.rows, first.cols, first.col_pitch) == (second.rows, second.cols, second.col_pitch)
    assert first.price_tops == second.price_tops, (name, first.price_tops, second.price_tops)
    assert [c.y for c in first.cells] == [c.y for c in second.cells], name
    assert first.note == second.note, (name, first.note, second.note)


@pytest.mark.evidence
def test_column_positions_do_not_depend_on_row_geometry():
    """**核心回归**：列位置由与行几何无关的取样区间定出。

    旧实现拿「行的纵向中段」取列，行顶一变自相关就从 143 挑到 180，列跟着错。
    现在列检测用整幅高度的固定比例段，因此下面这组 x 是稳定的。
    """
    layout = detect_layout(load(find_image("MarketItemColor_All.png")))
    xs = tuple(layout.row_cells(0)[col].x for col in range(layout.cols))
    assert all(abs(got - want) <= 3 for got, want in zip(xs, TRUTH_COL_X)), xs


# ---------------------------------------------------------------------------
# 宽高比先验：16:9 恒为 5 列（用户给出，两套设备实测确认）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("width", "height", "want"),
    [
        (720, 1280, 5),   # 16:9 —— 唯一已确认的对应关系
        (1080, 1920, 5),  # 16:9 的另一种分辨率
        (720, 1152, None),  # 16:10
        (960, 720, None),   # 横屏
    ],
)
def test_aspect_prior_columns(width: int, height: int, want: int | None):
    """宽高比先验只认 16:9；其他比例必须返回 None，而不是猜一个数。"""
    assert expected_columns(width, height) == want


def test_column_pitch_falls_back_to_the_aspect_prior():
    """**核心回归**：自相关测不出周期时，用「16:9 恒 5 列」兜底，而不是整幅放弃。

    实测触发场景：画面被面板挡住、或截到半成品帧（整幅只剩一段横线）——
    旧实现直接返回「整幅图没有检出列周期」，于是这一帧完全不可用。
    兜底只提供**周期**，相位仍按亮度对比定，所以不会凭空造出列位置。
    """
    bounds = Bounds(1.0)
    flat = np.zeros(720)
    assert column_spans(flat, 720, bounds) == []          # 没有先验时确实测不出
    spans = column_spans(flat, 720, bounds, pitch_hint=720 // 5)
    assert len(spans) == 5, spans
    assert [right - left for left, right in spans] == [144] * 5


@pytest.mark.evidence
@pytest.mark.parametrize("downscale", (1, 2))
def test_downscaled_detection_keeps_every_row(downscale: int):
    """**核心回归**：降采样 2× **不能丢行**。

    实测基线设备（16:9、5 列、3 行 15 件）：`DIVIDER_LOOKBACK` 是「价格框上沿往回看多远
    才有亮分隔条」，它跟着 `scale` 一起缩，降采样 2× 后只剩 3 行——而分隔条在第 4 行，
    于是第 3 行整行被丢弃，只报 2 行 10 件。

    **这条比「少一行」更坏的地方在于它不报错**：15 件里读到 10 件，`note` 会说
    「可能还没滑到底」，调用方就去滑动——而列表其实已经在底部，滑不动。
    距离型窗口（回看几行）必须有下限，不能跟着分辨率一路缩。
    """
    layout = detect_layout(load(EVIDENCE / "market-grid-5col-live.png"), downscale=downscale)
    assert (layout.rows, layout.cols) == (3, 5), layout.summary()
    assert len(layout.cells) == 15, layout.summary()
    assert len(layout.price_tops) == 3, layout.price_tops
    assert not layout.note, layout.note


@pytest.mark.evidence
def test_relative_offsets_map_onto_the_cell():
    """所有条带（徽标 / 价格条 / 限购）都用「相对格子左上角的偏移」表达。"""
    layout = detect_layout(load(find_image("MarketItemColor_All.png")))
    cell = layout.row_cells(0)[0]
    x, y, w, h = cell.rel((0, 8, 60, 45))
    assert x == cell.x and y == cell.y + 8
    assert w == 60 and h == 45
    assert x + w <= cell.x + cell.w  # 条带不越出格子


def test_empty_image_is_reported_not_crashed():
    layout = detect_layout(np.zeros((1280, 720, 3), dtype=np.uint8))
    assert layout.cells == []
    assert layout.summary()  # 必须给出原因，不能静默返回空


def test_non_16_by_9_image_is_rejected_before_layout_detection():
    layout = detect_layout(np.zeros((1152, 720, 3), dtype=np.uint8))
    assert layout.cells == []
    assert "仅支持 16:9" in layout.note


def test_a_flat_image_without_borders_is_reported():
    """整幅纯色：没有边框像素，应给出说明而不是抛异常。"""
    blank = np.full((1280, 720, 3), 40, dtype=np.uint8)
    layout = detect_layout(blank)
    assert layout.cells == []
    assert "没有边框像素" in layout.note or layout.note


@pytest.mark.evidence
def test_layout_summary_mentions_the_shape():
    layout = detect_layout(load(find_image("MarketItemColor_All.png")))
    summary = layout.summary()
    assert "3 行" in summary and "5 列" in summary and "15 格" in summary


def test_cell_rect_center_is_inside_the_rect():
    cell = CellRect(x=13, y=443, w=143, h=186, row=0, col=0)
    cx, cy = cell.center
    assert cell.x < cx < cell.x + cell.w
    assert cell.y < cy < cell.y + cell.h


@pytest.mark.evidence
def test_detection_does_not_depend_on_channel_order():
    """检测只用亮度与饱和度，因此 RGB 与 BGR 应给出同一结果。"""
    rgb = load(find_image("MarketItemColor_All.png"))
    bgr = rgb[..., ::-1].copy()
    first = detect_layout(rgb)
    second = detect_layout(bgr)
    assert (first.rows, first.cols, first.col_pitch) == (second.rows, second.cols, second.col_pitch)


# 跨设备的核心要求：**缩放不影响匹配**。设备差异最终体现为画面尺寸，所以用缩放来检验。
SCALE_CASES = (720, 900, 1080)


def scaled_source(short_side: int) -> np.ndarray:
    source = Image.open(find_image("MarketItemColor_All.png")).convert("RGB")
    ratio = short_side / min(source.size)
    return np.array(source.resize((round(source.size[0] * ratio), round(source.size[1] * ratio))))


@pytest.mark.evidence
@pytest.mark.parametrize("short_side", SCALE_CASES)
def test_layout_detection_is_scale_invariant(short_side: int):
    """把同一张画面缩放到不同短边后，行列数必须一致。

    这是「跨设备」的判据：所有绝对尺寸阈值都要按 `短边 / 720` 换算；写死像素时实测会在
    短边 1080 上把行列数误判成 4×10。
    """
    layout = detect_layout(scaled_source(short_side))
    assert (layout.rows, layout.cols) == (3, 5), layout.summary()
    assert abs(layout.scale - short_side / 720) < 0.01


@pytest.mark.evidence
@pytest.mark.parametrize("short_side", SCALE_CASES)
def test_cell_size_scales_with_the_image(short_side: int):
    """格子尺寸应与缩放成正比——比例条带（徽标/价格条）靠这一点跨设备成立。"""
    layout = detect_layout(scaled_source(short_side))
    expected = 143 * short_side / 720
    assert abs(layout.cell_width() - expected) <= expected * 0.06, (short_side, layout.cell_width())


@pytest.mark.evidence
def test_relative_offsets_follow_the_cell_size():
    """**价格框的位置**随缩放成比例（跨设备的核心要求）。

    这里直接用 `layout.price_tops`（价格框上沿）而不是「格高 × 比例」——
    后者正是被替换掉的旧做法。
    """
    anchors = [detect_layout(scaled_source(short_side)).price_tops[0] for short_side in SCALE_CASES]
    assert anchors == sorted(anchors)
    for got, short_side in zip(anchors[1:], SCALE_CASES[1:]):
        want = anchors[0] * short_side / SCALE_CASES[0]
        assert abs(got - want) < want * 0.02, (anchors, short_side)
    tops = [detect_layout(scaled_source(short_side)).row_cells(0)[0].y for short_side in SCALE_CASES]
    for got, short_side in zip(tops[1:], SCALE_CASES[1:]):
        want = tops[0] * short_side / SCALE_CASES[0]
        assert abs(got - want) < want * 0.02, (tops, short_side)

"""商品格的几何信息、可见行和徽标区域。此处只处理坐标，不读取屏幕像素。"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np

# **标定基线的列周期**：5 列铺满 720 短边时实测 143。商品格是自相似的，所以
# 「一张图里的商品格比基线大多少」= 检测到的列周期 / 143，它同时含了
# 「分辨率缩放」与「每行几格」两个因素。凡是以商品格为基准的东西（徽标模板、
# 相对留边）都要按这个比值缩放，不能按 `scale`（那只含分辨率）。
REFERENCE_CARD_PITCH = 143

# **完整商品框 = 检出的商品框向上延伸 36px**（用户 2026-09-20 给出，720×1280 基线上量取）。
#
# 检出的框是**卡片**（价格框上沿 − 列周期×0.943 起、高 列周期×1.176），而徽标有一半探出
# 卡片上缘：免费的 44×44 母版中心实测在格左上 +10px，即纵向占 −12..+32。向上延伸 36px
# 正好把三档徽标整个并进来，于是「这一格有没有徽标、是哪一档」可以在**同一格的范围里**
# 复合判断，不必再让徽标与商品名各自算一遍归属。
#
# 与格高的比例 36/168 = 0.214，与列周期的比例 36/143 = 0.252。**按列周期换算**
# （`card_scale`），理由同 `PRICE_TO_CELL_TOP_RATIO`：商品格自相似，缩放基准是列周期。
#
# 注意它**不能**当作逐格 OCR 的 ROI：向上 36px 会与上一行的卡片重叠约 18px
# （卡高 168、行距 185.5），把上一行的价格数字读进来。逐格 OCR 用的 ROI 见
# `market.items.cell_text_roi`，它是**向下收缩**的。
COMPLETE_FRAME_UP = 36



def complete_frame_up(card_scale: float) -> int:
    """完整商品框比检出的框高多少像素（按列周期缩放）。"""
    return max(1, int(round(COMPLETE_FRAME_UP * card_scale)))


def complete_frame(cell: "CellRect", card_scale: float) -> tuple[int, int, int, int]:
    """一格的**完整商品框**：检出框向上延伸 `COMPLETE_FRAME_UP`（含徽标）。"""
    up = complete_frame_up(card_scale)
    return cell.x, max(0, cell.y - up), cell.w, cell.h + up


@dataclass(frozen=True)
class CellRect:
    """一格商品。坐标与传入图一致（绝对坐标）。"""

    x: int
    y: int
    w: int
    h: int
    row: int
    col: int

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2

    def rel(self, offset: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        """把「相对格子左上角的偏移」换算成绝对 ROI。

        分区判据（徽标条带、价格框、限购行）都用这个定位——换布局时偏移不变。
        """
        ox, oy, ow, oh = offset
        return self.x + ox, self.y + oy, ow, oh


@dataclass
class GridLayout:
    """一次检测的结果。"""

    cells: list[CellRect] = field(default_factory=list)
    hlines: list[int] = field(default_factory=list)
    col_pitch: int = 0
    scale: float = 1.0
    note: str = ""
    # 每一行的价格框上沿（与 rows 同序）。它是行的**锚点**，下游按颜色分界定位价格框时
    # 直接用它，不必再按格高取比例。
    price_tops: list[int] = field(default_factory=list)

    @property
    def rows(self) -> int:
        return max((cell.row for cell in self.cells), default=-1) + 1

    @property
    def cols(self) -> int:
        return max((cell.col for cell in self.cells), default=-1) + 1

    def row_cells(self, row: int) -> list[CellRect]:
        return sorted((cell for cell in self.cells if cell.row == row), key=lambda cell: cell.x)

    @property
    def card_scale(self) -> float:
        """商品格相对**标定基线**放大了多少倍（基线列周期 143）。

        与 `scale`（短边 / 720）不同：`scale` 只含分辨率缩放，而每行几格同样决定格子多大。
        以商品格为基准的一切（徽标模板、相对留边）都必须按这个比值缩放。

        受支持的 16:9 基线使用列周期约 143；检测值偏离时按该比值校正格内相对坐标。
        """
        if self.col_pitch:
            return self.col_pitch / REFERENCE_CARD_PITCH
        return self.scale

    @property
    def counts(self) -> list[int]:
        return [len(self.row_cells(row)) for row in range(self.rows)]

    def cell_width(self) -> int:
        return int(np.median([cell.w for cell in self.cells])) if self.cells else 0

    def cell_height(self) -> int:
        return int(np.median([cell.h for cell in self.cells])) if self.cells else 0

    def row_price_top(self, row: int) -> int | None:
        """某一行的价格框上沿（绝对 y）；该行不是靠价格框定出来的时为 None。"""
        if 0 <= row < len(self.price_tops):
            return self.price_tops[row]
        return None

    def summary(self) -> str:
        if not self.cells:
            return f"未检测到商品格（{self.note}）"
        return (
            f"检测到 {self.rows} 行 × {self.cols} 列、共 {len(self.cells)} 格；"
            f"格约 {self.cell_width()}×{self.cell_height()}，列周期 {self.col_pitch}，缩放 {self.scale:.2f}"
            + (f"；{self.note}" if self.note else "")
        )


# 62/63 两帧的商品区，与 20261229 月卡每日市集 11～13 的商品区相同。上方的倒计时条会盖住首行。
GRID_TOP = 410
GRID_BOTTOM = 1126
BOTTOM_MARGIN = 10  # 63 的最后一行边框比估算底部低 7px，去掉这段误差


def visible_layout(layout: GridLayout) -> GridLayout:
    """只保留能同时看到美术和价格的整行，去掉末页上端被横幅遮住的半行。"""
    cells, tops = [], []
    for row, anchor in enumerate(layout.price_tops):
        band = layout.row_cells(row)
        if band and all(GRID_TOP <= c.y and c.y + c.h <= GRID_BOTTOM for c in band):
            cells.extend(replace(c, row=len(tops)) for c in band)
            tops.append(anchor)
    return replace(layout, cells=cells, price_tops=tops)

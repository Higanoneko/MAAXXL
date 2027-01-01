"""价格框定位（按**颜色分界**，不按格高）与逐格读商品（价格 / 币种 / 徽标）的单元测试。

被测的核心主张（用户定稿）：

1. 价格框**包含在商品框内部**，两者颜色有明显分界 ⇒ 边界能从颜色跳变读出来；
2. 因此定位**不需要知道格高**——这一点必须被测试锁住：格高给错时，
   价格框的位置不能跟着错；
3. 徽标是**图**，用三张母版做模板匹配，按**完整商品框**归属到格子（不按文字猜位置）；
4. 「免费（徽标 / 价格 0）」「打折（徽标）」「金币（价格区无蓝）」「已售完（文字）」
   四路判据都落在**同一格的同一个 `MarketItem`** 上，不跨格拼。

数据是仓库里的实机证据图，断言跑在真实像素分布上。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from tests import ROOT
from market.infra.badge import (
    BADGE_THRESHOLD,
    blue_pixels,
    find_badges,
    load_badge_templates,
)
from market.infra.grid import CellRect, complete_frame, complete_frame_up
from market.infra.layout import detect_layout
from market.infra.price import (
    FALLBACK_BAR_HEIGHT,
    find_price_bar,
    is_free_price,
    price_region,
    price_text_roi,
)
from market.infra.text import ZONE_DISCOUNT, ZONE_FREE, ZONE_FULL_PRICE, Token
from market.items import MarketItem, cell_regions, read_items

EVIDENCE = ROOT / "DevDocs" / "evidence" / "daily-market"

# 训练图的逐像素真值（tools/measure/rows.py 量出）：
# 商品框上沿 437/623/808、价格框上沿 572/757/943、价格框高 25/26/25、格高 168。
TRAINING = EVIDENCE / "market-grid-training.png"
PRICE_TOPS = (572, 757, 943)
BAR_HEIGHT = 25
ROW_PITCH = 186

# 已售完的格子（zone-model-run1 的第 1 行第 4 格、第 2 行第 1/5 格）：
# 价格条换成了「已售完」字样，底色不再匹配 ⇒ 必须返回 found=False。
SOLD_OUT = EVIDENCE / "zone-model-run1.png"
SOLD_OUT_CELLS = ((0, 3), (1, 0), (1, 4))


def load(path: Path) -> np.ndarray:
    return np.array(Image.open(path).convert("RGB"))


def cell_at(layout, row: int, col: int) -> CellRect:
    return next(cell for cell in layout.cells if cell.row == row and cell.col == col)


def index_of(layout, cell: CellRect) -> int:
    """格子对象在 `layout.cells` 里的下标——`find_badges` 与 `read_items` 都用它当格子键。"""
    return next(i for i, other in enumerate(layout.cells) if other is cell)


def paste_badge(screen: np.ndarray, template: np.ndarray, center: tuple[int, int]) -> np.ndarray:
    """把实机裁出的徽标母版按**中心点**原样贴到画面上（模拟徽标挂在卡左上角）。"""
    height, width = template.shape[:2]
    x, y = center[0] - width // 2, center[1] - height // 2
    patched = screen.copy()
    patched[y : y + height, x : x + width] = template
    return patched


@pytest.mark.evidence
@pytest.mark.parametrize("row", (0, 1, 2))
def test_bar_top_matches_the_row_anchor(row: int):
    """带上行锚点时，价格框上沿应落在锚点附近（±2px）。"""
    screen = load(TRAINING)
    layout = detect_layout(screen)
    cell = layout.row_cells(row)[0]
    bar = find_price_bar(screen, cell, price_top=layout.row_price_top(row))
    assert bar.found
    assert abs(bar.box[1] - PRICE_TOPS[row]) <= 2, (bar.box, PRICE_TOPS[row])
    assert abs(bar.box[3] - BAR_HEIGHT) <= 3, bar.box


@pytest.mark.evidence
@pytest.mark.parametrize("row", (0, 1, 2))
def test_single_cell_fallback_finds_the_same_bar(row: int):
    """不给锚点时走单格颜色自查，也必须找到同一条价格框。

    这条覆盖 `find_price_bar` 的第二条路径——它同样不含格高。
    """
    screen = load(TRAINING)
    layout = detect_layout(screen)
    cell = layout.row_cells(row)[0]
    bar = find_price_bar(screen, cell)
    assert bar.found
    assert abs(bar.box[1] - PRICE_TOPS[row]) <= 2, (bar.box, PRICE_TOPS[row])


@pytest.mark.evidence
def test_bar_position_does_not_depend_on_the_cell_height():
    """**核心回归**：格高给错时，价格框位置不能跟着错。

    旧实现按「格顶 + 格高 × 0.55」起搜，行高一旦偏（实测 198 / 180 / 192），
    价格框就飘到商品名上。新实现只用颜色分界 + 行锚点，所以格高怎么变都不影响结果。
    """
    screen = load(TRAINING)
    layout = detect_layout(screen)
    base = cell_at(layout, 1, 0)
    anchor = layout.row_price_top(1)
    reference = find_price_bar(screen, base, price_top=anchor)

    # 只要格还装得下价格框（框在 757..782，格顶 622 ⇒ 高 ≥ 161），结果必须逐像素一致
    for height in (165, 168, 200, 260):
        patched = CellRect(x=base.x, y=base.y, w=base.w, h=height, row=base.row, col=base.col)
        got = find_price_bar(screen, patched, price_top=anchor)
        assert got.found
        assert got.box == reference.box, (height, got.box, reference.box)

    # 格高小到装不下价格框时，位置**退化到行锚点**，而不是按格高比例算出一个错误的 y
    short = CellRect(x=base.x, y=base.y, w=base.w, h=120, row=base.row, col=base.col)
    got = find_price_bar(screen, short, price_top=anchor)
    assert not got.found
    assert got.box[1] == anchor, (got.box, anchor)


@pytest.mark.evidence
def test_bar_is_inside_the_cell():
    """价格框必须落在商品格内部——这正是「颜色分界」成立的前提。"""
    screen = load(TRAINING)
    layout = detect_layout(screen)
    for row in range(layout.rows):
        anchor = layout.row_price_top(row)
        for cell in layout.row_cells(row):
            bar = find_price_bar(screen, cell, price_top=anchor)
            assert bar.found
            x, y, w, h = bar.box
            assert cell.y <= y and y + h <= cell.y + cell.h, (cell, bar.box)
            assert abs(x - (cell.x + round(cell.w * 0.03))) <= 6, (cell, bar.box)


@pytest.mark.evidence
def test_price_text_roi_skips_the_coin_icon():
    """数字 ROI 要跳过左侧币种图标，否则 OCR 会把图标当字符。"""
    screen = load(TRAINING)
    layout = detect_layout(screen)
    cell = layout.row_cells(0)[0]
    bar = find_price_bar(screen, cell, price_top=layout.row_price_top(0))
    tx, ty, tw, th = price_text_roi(bar, cell)
    assert tx > bar.box[0], (tx, bar.box)
    assert ty == bar.box[1] and th == bar.box[3]
    assert tx + tw <= bar.box[0] + bar.box[2] + 1


@pytest.mark.evidence
def test_price_text_roi_does_not_clip_the_leading_digit():
    """**回归**：数字 ROI 不能切掉首位数字——长价格（6 位）一直排到格内 +34。

    量法：在价格框纵向中段找「近白字」的列，取最右一段连续字的起点（= 数字首位），
    它必须落在 ROI 之内。价格右对齐，位数越多越靠左，所以这条对最长的价格也成立。
    """
    screen = load(TRAINING)
    layout = detect_layout(screen)
    lum = screen.astype(np.int16).mean(axis=2)
    sat = screen.astype(np.int16).max(axis=2) - screen.astype(np.int16).min(axis=2)
    ink = (lum > 150) & (sat < 90)
    checked = 0
    for cell in layout.cells:
        bar = find_price_bar(screen, cell, price_top=layout.row_price_top(cell.row))
        if not bar.found:
            continue
        x, y, w, h = bar.box
        inset = max(1, h // 5)
        band = ink[y + inset : y + h - inset, x : x + w]
        cols = np.nonzero(band.any(axis=0))[0]
        if cols.size == 0:
            continue
        gaps = np.nonzero(np.diff(cols) > 5)[0]
        text_start = int(cols[gaps[-1] + 1]) if gaps.size else int(cols[0])
        tx, _ty, _tw, _th = price_text_roi(bar, cell)
        assert tx <= x + text_start, (cell.row, cell.col, tx - x, text_start)
        checked += 1
    assert checked >= 12, checked


@pytest.mark.evidence
@pytest.mark.parametrize(("row", "col"), SOLD_OUT_CELLS)
def test_sold_out_cell_reports_not_found_but_still_has_a_region(row: int, col: int):
    """已售完的格子：价格条底色不再匹配 ⇒ `found=False`，但价格区域仍可用。

    这是「找不到 ≠ 没有价格条」的落地：`price_region` 用行锚点 + 典型框高退化出一条 ROI，
    供「已售完」OCR 使用。
    """
    screen = load(SOLD_OUT)
    layout = detect_layout(screen)
    cell = cell_at(layout, row, col)
    anchor = layout.row_price_top(row)
    bar = find_price_bar(screen, cell, price_top=anchor)
    assert not bar.found
    region = price_region(screen, cell, price_top=anchor)
    assert region[1] == anchor
    assert region[3] <= round(FALLBACK_BAR_HEIGHT * layout.scale) + 2
    assert region[2] > 0


@pytest.mark.evidence
def test_sold_out_cell_is_not_confused_by_the_card_background():
    """**核心回归**：已售完格的卡片底色也是深色，不能把它当成价格框。

    实测这一格的商品美术下方有一段长达 28px 的深色底，能骗过「高度合理」判据；
    靠「上沿紧接亮分隔条」才能排除。若排除失败，`found` 会变成 True 且框落在美工上。
    """
    screen = load(SOLD_OUT)
    layout = detect_layout(screen)
    cell = cell_at(layout, 1, 0)
    bar = find_price_bar(screen, cell)  # 不给锚点，逼它走单格自查
    assert not bar.found, bar.box


@pytest.mark.evidence
def test_available_neighbour_of_a_sold_out_cell_still_works():
    """同一行里已售完格旁边的正常格必须照常命中（一行至多 2~3 格售完）。"""
    screen = load(SOLD_OUT)
    layout = detect_layout(screen)
    anchor = layout.row_price_top(1)
    for col in (1, 2, 3):
        bar = find_price_bar(screen, cell_at(layout, 1, col), price_top=anchor)
        assert bar.found, col
        assert abs(bar.box[1] - PRICE_TOPS[1]) <= 3, bar.box


@pytest.mark.evidence
def test_blue_pixels_use_the_price_region_not_a_height_ratio():
    """币种判据（无蓝 = 金币）落在价格区域上。

    实测：钻石格的蓝像素 12~34，金币格 0；第 3 行（末尾 3 格金币）必须全为 0。

    **通道序**：`blue_pixels` 的判据是 BGR（与 `cv2.imread` 一致，`icon[:, :, 0]` 是蓝），
    所以这里显式翻转通道；价格框定位本身不区分通道序，上面的用例用 RGB 即可。
    """
    screen = load(TRAINING)[..., ::-1].copy()
    layout = detect_layout(screen)
    counts = [
        blue_pixels(screen, cell, price_top=layout.row_price_top(cell.row))
        for cell in layout.cells
    ]
    assert counts[-3:] == [0, 0, 0], counts
    assert all(value >= 5 for value in counts[:-3]), counts


# ---------------------------------------------------------------------------
# 徽标（免费 / 打折）的归属与缩放
# ---------------------------------------------------------------------------

# 真值（训练图，按格子序号 1..6）：1 免费、2/3 五折、4/5/6 八折
BADGE_TRUTH = {
    1: "free",
    2: "discount:50",
    3: "discount:50",
    4: "discount:20",
    5: "discount:20",
    6: "discount:20",
}


def badge_environment(path: Path):
    """BGR 画面 + 布局 + 母版（模板匹配与蓝像素判据都用 BGR）。"""
    screen = load(path)[..., ::-1].copy()
    layout = detect_layout(screen)
    templates = load_badge_templates(ROOT / "assets" / "resource" / "base" / "image")
    return screen, layout, templates


@pytest.mark.evidence
def test_badges_are_attributed_to_the_right_cell():
    """**核心回归**：徽标必须归属到**它挂着的那一格**，不能错开一列。

    旧实现用「格子矩形 + 8% 容差、先匹配先赢」：徽标挂在卡左上角、有一半探出格子，
    容差让相邻两格的判定范围重叠，于是每个徽标都被判给**左边那一格**。
    端到端脚本只数「打折 50% 有几个」，错位之后计数照样对得上，所以一直没暴露——
    但购买规则是按格的，错一列就会把折扣算到隔壁商品头上。
    """
    screen, layout, templates = badge_environment(TRAINING)
    found = find_badges(screen, layout, templates)
    for index, want in BADGE_TRUTH.items():
        cell_index = index - 1
        assert cell_index in found, (TRAINING.name, index, sorted(found))
        key, score, _box = found[cell_index]
        assert key == want, (TRAINING.name, index, key, want, score)
        assert score >= BADGE_THRESHOLD, (TRAINING.name, index, score)


@pytest.mark.evidence
@pytest.mark.parametrize("short_side", (720, 900, 1080))
def test_bar_geometry_scales_with_the_short_side(short_side: int):
    """跨设备：价格框上沿与格顶都按 `短边 / 720` 成比例。"""
    source = Image.open(TRAINING).convert("RGB")
    ratio = short_side / min(source.size)
    screen = np.array(source.resize((round(source.size[0] * ratio), round(source.size[1] * ratio))))
    layout = detect_layout(screen)
    assert (layout.rows, layout.cols) == (3, 5), layout.summary()
    scale = short_side / 720
    for row, want in enumerate(PRICE_TOPS):
        assert abs(layout.price_tops[row] - want * scale) <= 5 * scale, (row, layout.price_tops)
        cell = layout.row_cells(row)[0]
        bar = find_price_bar(screen, cell, price_top=layout.row_price_top(row))
        assert bar.found
        assert abs(bar.box[1] - want * scale) <= 5 * scale, bar.box


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("0", True),
        (" 0 ", True),
        ("1,000", False),
        ("0,000", False),
        ("10,000", False),
        ("", False),
        ("已售完", False),
    ],
)
def test_is_free_price(text: str, want: bool):
    """免费判据是**单个 0**（价格文本去掉千分位后只剩一个 0）。"""
    assert is_free_price(text) is want


# 模板匹配得到的逐格分区（对 market-grid-live.png / market-grid-training.png 目视核对）：
# 第 1 行 `FREE!` / 50% / 50% / 20% / 20%，第 2 行第 1 格 20%。键是 `layout.cells` 下标。
TEMPLATE_ZONE_TRUTH = {
    0: "free",
    1: "discount:50",
    2: "discount:50",
    3: "discount:20",
    4: "discount:20",
    5: "discount:20",
}
# 用户定稿的搜索区：整个商品区（即 `DailyMarketConfig.attach.badge_roi`）
BADGE_SEARCH_ROI = (0, 410, 720, 716)


@pytest.mark.evidence
@pytest.mark.parametrize(
    "name", ("market-grid-live.png", "market-grid-training.png"), ids=["live", "training"]
)
def test_template_matching_reads_every_badge(name: str):
    """**用户定稿的判据**：徽标是**图**，用三张母版做模板匹配，归属到商品框定出的格子。

    实测两套布局、两张证据图都是 **6/6 全中**（分数 0.93~1.00）。比起 OCR 读徽标文字
    还多一条好处：**折扣百分比直接来自命中的是哪张母版**；而 OCR 会把 `%` 读丢
    （`50%` → `50`），百分比就报不出来。
    """
    screen, layout, templates = badge_environment(EVIDENCE / name)
    zones = find_badges(screen, layout, templates, BADGE_SEARCH_ROI)
    got = {index: key for index, (key, _score, _box) in zones.items()}
    assert got == TEMPLATE_ZONE_TRUTH, got
    assert all(score >= BADGE_THRESHOLD for _key, score, _box in zones.values())


@pytest.mark.evidence
def test_badge_search_roi_clips_the_search_area():
    """`find_badges` 的 `roi` 是**搜索区**（用户给的整个商品区），不是「徽标那一小条」。

    给了它就在它与格子并集的交集里找；给一个把商品区排除在外的 ROI 就什么都找不到。
    这条要的是「用户可以按需收窄搜索范围」这件事本身——比如只在某一行找徽标。

    ROI 的高度要**装得下最高的那张母版**（FREE 是 44×44）：给 60px 高会把第 1 格的
    FREE 徽标切掉（它在格顶上方 12px 处），于是只剩 4 格命中。
    """
    screen, layout, templates = badge_environment(EVIDENCE / "market-grid-training.png")
    assert find_badges(screen, layout, templates, BADGE_SEARCH_ROI)  # 用户给的商品区
    assert find_badges(screen, layout, templates)  # 不给就按格子并集 + 留边
    row0 = layout.row_cells(0)[0]
    row_only = (0, row0.y - 40, 720, 120)
    zones = find_badges(screen, layout, templates, row_only)
    assert set(zones) == {0, 1, 2, 3, 4}, sorted(zones)
    # 商品区之外：什么都不该命中
    assert find_badges(screen, layout, templates, (0, 1150, 720, 60)) == {}


# 逐格 OCR 的固件：每条 token 都带**绝对框**，假 OCR 按「框与本次 ROI 相交」返回。
# 旧替身不管 ROI、一律把全部 token 返回，于是「读到就是这一格的」这条主张根本没被走到。
CELL_NAMES = ("碎片重洗牌", "困难模式入场券", "征得广告", "健身中心入场券", "银酒铃")
POOL = list(CELL_NAMES)


def overlaps(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def cell_ocr_fixture(screen: np.ndarray, layout) -> list[Token]:
    """给每一格造 OCR 固件：第 1 行给商品名（该行实测的名字），每格给一个**各不相同**的价格。

    价格的位置按该格真实的价格框算（`cell_regions`），所以「价格只认价格框里的那个数字」
    也在同一条路径上走了一遍；价格逐格不同，是为了「读串了立刻看得出来」。
    """
    tokens: list[Token] = []
    for position, cell in enumerate(layout.cells):
        _roi, price_box = cell_regions(screen, layout, cell)
        if cell.row == 0:
            # 商品名实测在价格框上沿往上 33px、高 22（三行一致，见 `market.items` 的说明）
            name = CELL_NAMES[cell.col]
            tokens.append(Token(name, (cell.x + 20, layout.row_price_top(cell.row) - 33, 80, 22)))
        x = price_box[0] + round(cell.w * 0.20) + 10
        tokens.append(Token(f"{1000 + position * 137:,}", (x, price_box[1] + 5, 40, 20)))
    return tokens


@pytest.mark.evidence
def test_template_zones_are_mapped_onto_the_items():
    """模板匹配给的是**格子下标**，`read_items` 按「格子下标 = 序号 − 1」把徽标配到该格的商品上。

    （重构后 `ItemCandidate` / `attach_template_zones` 已删：归属不再需要「按商品名框去找格子」
    那一步——徽标在 `read_items` 里直接用格子下标取，没有可配错的地方。判据不变，
    所以这条改成断在 `MarketItem` 上：6 个徽标各归自己那一格。）
    """
    screen, layout, templates = badge_environment(TRAINING)
    tokens = cell_ocr_fixture(screen, layout)

    def fake_ocr(roi, _expected, _threshold):
        return [token for token in tokens if overlaps(roi, token.box)]

    items = read_items(
        screen, layout, ocr=fake_ocr, pool=POOL, templates=templates, badge_roi=BADGE_SEARCH_ROI
    )
    assert len(items) == len(layout.cells) == 15, [item.summary() for item in items]
    by_cell: dict[tuple[int, int], MarketItem] = {
        (item.cell.row, item.cell.col): item for item in items
    }

    # 逐格归属：价格每格各不同，读串了立刻看得出来
    for position, cell in enumerate(layout.cells):
        item = by_cell[(cell.row, cell.col)]
        assert item.price == 1000 + position * 137, (position, item.summary())
    # 名称来自训练图中的真实美术，不再由上方注入的 OCR 名称决定。
    assert [by_cell[(0, col)].display for col in range(5)] == [
        "符纹墨水", "银酒铃", "碎片重洗牌", "金酒铃", "碎片重洗牌"
    ]

    # 徽标：6 个（第 1 行 5 个 + 第 2 行第 1 格），各归自己那一格
    for index, key in TEMPLATE_ZONE_TRUTH.items():
        cell = layout.cells[index]
        item = by_cell[(cell.row, cell.col)]
        want = (ZONE_FREE, None) if key == ZONE_FREE else (ZONE_DISCOUNT, int(key.split(":")[1]))
        assert (item.zone, item.discount) == want, (index, key, item.summary())
        assert item.badge_score >= BADGE_THRESHOLD, (index, item.badge_score)
    marked = [item for item in items if item.badge_score >= BADGE_THRESHOLD]
    assert len(marked) == 6, [item.summary() for item in marked]

    # 第 2 行第 2 格没有徽标：必须还停在原价（实测这一格价格区有蓝像素 34 ⇒ 不是金币格）
    assert by_cell[(1, 1)].zone == ZONE_FULL_PRICE, by_cell[(1, 1)].summary()


@pytest.mark.evidence
@pytest.mark.parametrize(
    "name",
    ("market-grid-training.png", "market-grid-live.png"),
    ids=["training", "live"],
)
def test_badge_center_must_be_inside_the_complete_frame(name: str):
    """**归属判据**：徽标中心落在哪一格的**完整商品框**里，就归哪一格。

    完整商品框 = 检出框向上延伸 `COMPLETE_FRAME_UP`（36px × 列周期，`grid.complete_frame`
    给 `(x, y − up, w, h + up)`）——徽标有一半探出卡片上缘，向上延伸之后「这一格有没有徽标」
    才在这一格自己的范围里成立。

    这条把 `find_badges` 的两样输出**锁在一起**：报告的格子必须真的装着命中框的中心。
    实测（三张图各 6 个徽标）命中框的中心都在自己那一格的横向范围内，而框本身**探出本格
    左缘 10~19px**——旧实现「格矩形 + 8% 容差、先匹配先赢」正是被这十几像素骗到，把第 2~5
    格的徽标判给了**左边那一格**（第 1~4 格）。所以这里还把「旧规则的答案确实是左格」
    一并断言出来：这条用例不是恒真的。
    """
    screen, layout, templates = badge_environment(EVIDENCE / name)
    found = find_badges(screen, layout, templates, BADGE_SEARCH_ROI)
    assert found, name

    up = complete_frame_up(layout.card_scale)
    checked = 0
    for index, (_key, _score, box) in sorted(found.items()):
        cell = layout.cells[index]
        frame = complete_frame(cell, layout.card_scale)
        assert frame == (cell.x, cell.y - up, cell.w, cell.h + up), (frame, cell, up)
        center_x, center_y = box[0] + box[2] // 2, box[1] + box[3] // 2
        assert cell.x <= center_x < cell.x + cell.w, (name, index, box, cell)
        assert frame[1] <= center_y <= frame[1] + frame[3], (name, index, box, frame)
        # 徽标确实探出了本格左缘——旧实现的容差判据就是在这里与左格重叠的
        assert box[0] < cell.x, (name, index, box, cell)

        if cell.col == 0:
            continue
        # 旧规则（左格矩形 + 8% 容差）也装得下这个中心 ⇒ 它一定会答左格，与现在不同
        previous = cell_at(layout, cell.row, cell.col - 1)
        tolerance = round(previous.w * 0.08)
        assert previous.x <= center_x <= previous.x + previous.w + tolerance, (
            name,
            index,
            center_x,
            previous,
            tolerance,
        )
        checked += 1
    # 每张图 6 个徽标里有 4 个存在左邻格（第 1 行后 4 格 + 第 2 行第 2 格），
    # 这 4 个都必须能证明「旧规则会答左格」——少了就说明这条用例的判别力掉了
    assert checked == 4, (name, checked)


@pytest.mark.evidence
def test_badge_is_never_attributed_to_the_left_cell():
    """**核心回归**：徽标挂在卡左上角、有一半探出格子，不能因此判给**左边那一格**。

    老 bug 的形状就是这个：端到端只数「打折 50% 有几个」，错开一列之后计数照样对得上，
    所以藏了很久；而购买规则是按格的，错一列就把折扣算到隔壁商品头上。

    做法：把实机裁出的 20% 母版（`assets/resource/base/image/daily/daily_market_20off_item.png`）
    贴到训练图**第 3 行**（实测这一行没有徽标）两格的交界处，两次只挪 16px，**中心在谁那一格
    就归谁**——母版 34px 宽，所以中心离交界 ±8px 时命中框都横跨两格（正是「一半探出格子」）。
    贴上去的那一小块像素是合成的，用到的几何（格位、行锚点、缩放）全是 `detect_layout` 从
    实机图上量出来的。
    """
    screen, layout, templates = badge_environment(TRAINING)
    template = templates["discount:20"][0]
    left, right = cell_at(layout, 2, 0), cell_at(layout, 2, 1)
    boundary = right.x  # 相邻格紧密相接，右格左缘就是两格的分界
    assert left.x + left.w == boundary, (left, right)

    # 中心在右格内 8px：命中框的左缘探进左格 9px
    found = find_badges(
        paste_badge(screen, template, (boundary + 8, right.y - 8)),
        layout,
        templates,
        BADGE_SEARCH_ROI,
    )
    assert index_of(layout, left) not in found, sorted(found)
    key, score, box = found[index_of(layout, right)]
    assert key == "discount:20" and score >= BADGE_THRESHOLD, (key, score)
    assert box[0] < boundary <= box[0] + box[2], (box, boundary)  # 框确实横跨分界

    # 镜像：中心在左格内 8px，同一枚徽标归左格，右格不许抢
    found = find_badges(
        paste_badge(screen, template, (boundary - 8, right.y - 8)),
        layout,
        templates,
        BADGE_SEARCH_ROI,
    )
    assert index_of(layout, right) not in found, sorted(found)
    assert found[index_of(layout, left)][0] == "discount:20", found[index_of(layout, left)]

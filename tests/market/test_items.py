"""逐格识别（`market.items`）：ROI 边界、价格归属、已售完、空位剔除。

这一份是**用户 2026-09-20 定稿的识别顺序**的回归：先在商品区定出商品框，再逐商品框识别
详细信息。它取代了原来的 `test_market_scan.py`——那份测的是「整屏一遍 OCR + 按坐标把文字
配到格子」，而那条路上的 bug 全部是归属错配（徽标跨行、错开一列、价格落进下一行）；
逐格识别之后那些函数连同它们的常量一起删掉了。

固件 `tests/fixtures/daily-cell-ocr.json` 是**对证据图 `market-grid-14items-checked.png`
同一帧**做的逐格 OCR（`tools/measure/cell_rois.py --fixture`），所以这里的断言同时钉住了
两件事：几何（格子与 ROI 的位置）和文本（每一格读到了什么）。当天这一帧有 **14 件商品**
——第 3 行只排了 4 张卡，第 15 格是空位，正好用来测「空位不能当成商品」。
"""

from __future__ import annotations

import json

import numpy as np
import pytest
from PIL import Image

from tests import DAILY_MARKET as EVIDENCE, FIXTURES
from tests import ROOT
from market.infra.badge import load_badge_templates
from market.infra.grid import COMPLETE_FRAME_UP, CellRect, complete_frame, complete_frame_up
from market.infra.layout import DAILY_ITEM_TOTAL, detect_layout
from market.infra.price import is_free_price
from market.infra.text import (
    SOLDOUT_MARK,
    ZONE_COIN,
    ZONE_DISCOUNT,
    ZONE_FREE,
    ZONE_FULL_PRICE,
    Token,
    is_sold_out,
    price_value,
    resolve_name,
    resolve_names,
)
from market.items import (
    TEXT_BAND_ABOVE,
    MarketItem,
    cell_text_roi,
    price_number_min_x,
    read_cell,
    read_items,
)

IMAGE_DIR = ROOT / "assets" / "resource" / "base" / "image"
PIPELINE = ROOT / "assets" / "resource" / "base" / "pipeline" / "market" / "daily.json"

FRAME = "market-grid-14items-checked.png"
FIXTURE = FIXTURES / "daily-cell-ocr.json"
BADGE_ROI = (0, 410, 720, 716)

# 逐帧真实状态（对着 `market-grid-14items-checked.png` 逐格核对过）。
# 当天 14 件：1 免费、2 个 50%、3 个 20%、2 个金币、6 个原价；第 15 格是空位。
TRUTH = [
    ("碎片重洗牌", ZONE_FREE, 0),
    ("困难模式入场券", ZONE_DISCOUNT, 5),
    ("征才广告", ZONE_DISCOUNT, 5),
    ("健身中心入场券", ZONE_DISCOUNT, 16),
    ("银酒铃", ZONE_DISCOUNT, 16),
    ("困难模式入场券", ZONE_DISCOUNT, 8),
    ("能量饮料", ZONE_FULL_PRICE, 3),
    ("健身中心入场券", ZONE_FULL_PRICE, 20),
    ("能量大满罐", ZONE_FULL_PRICE, 15),
    ("征才广告", ZONE_FULL_PRICE, 10),
    ("速通票", ZONE_FULL_PRICE, 20),
    ("金酒铃", ZONE_FULL_PRICE, 30),
    ("能量饮料", ZONE_COIN, 80000),
    ("速通票", ZONE_COIN, 200000),
]


def load_bgr(name: str) -> np.ndarray:
    image = Image.open(EVIDENCE / name).convert("RGB")
    return np.asarray(image)[:, :, ::-1].copy()


@pytest.fixture(scope="module")
def frame() -> np.ndarray:
    return load_bgr(FRAME)


@pytest.fixture(scope="module")
def layout(frame):
    return detect_layout(frame)


@pytest.fixture(scope="module")
def fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def pool() -> list[str]:
    data = json.loads(PIPELINE.read_text(encoding="utf-8"))
    return list(data["DailyMarketConfig"]["attach"]["pool"])


def fake_ocr_from_fixture(fixture: dict):
    """把固件里「ROI → token」的表变成 `read_items` 要的 `ocr` 可调用对象。

    固件里的 ROI 就是 `cell_regions` 算出来的那两个，所以按 ROI 精确查表即可——
    这也顺带钉住了「ROI 没被改动」：几何一改，查表就会落空。
    """
    table: dict[tuple, list[Token]] = {}
    for cell in fixture["cells"]:
        for label, tokens in cell["tokens"].items():
            table[tuple(cell["rois"][label])] = [Token(text, tuple(box)) for text, box in tokens]

    def ocr(roi, expected, threshold):
        key = tuple(int(v) for v in roi)
        assert key in table, f"固件里没有这个 ROI：{key}（几何改过？重跑 measure_cell_rois.py）"
        return table[key]

    return ocr


def read_frame(frame, layout, fixture, pool) -> list[MarketItem]:
    return read_items(
        frame,
        layout,
        ocr=fake_ocr_from_fixture(fixture),
        pool=pool,
        templates=load_badge_templates(IMAGE_DIR),
        badge_roi=BADGE_ROI,
    )


# ---------------------------------------------------------------------------
# 1. 整帧逐格识别：与截图逐格核对
# ---------------------------------------------------------------------------


@pytest.mark.evidence
def test_reads_every_item_on_the_frame(frame, layout, fixture, pool):
    items = read_frame(frame, layout, fixture, pool)
    assert len(items) == len(TRUTH)
    assert [(item.name, item.zone, item.price) for item in items] == TRUTH


@pytest.mark.evidence
def test_discount_percent_comes_from_the_template_that_hit(frame, layout, fixture, pool):
    items = read_frame(frame, layout, fixture, pool)
    percents = [item.discount for item in items if item.zone == ZONE_DISCOUNT]
    assert sorted(percents) == [20, 20, 20, 50, 50]


@pytest.mark.evidence
def test_free_item_is_both_badge_and_price(frame, layout, fixture, pool):
    """免费有两条互相印证的判据：FREE 徽标（模板）与价格 `0`（文字）。"""
    item = read_frame(frame, layout, fixture, pool)[0]
    assert item.zone == ZONE_FREE
    assert item.price == 0
    assert item.badge_score > 0.9


@pytest.mark.evidence
def test_coin_items_have_no_blue_in_the_price_box(frame, layout, fixture, pool):
    items = read_frame(frame, layout, fixture, pool)
    coin = [item for item in items if item.zone == ZONE_COIN]
    assert [item.name for item in coin] == ["能量饮料", "速通票"]
    assert all(item.blue_pixels < 5 for item in coin)
    # 反例：钻石结算的原价格子必须真的数得到蓝像素，否则「无蓝 = 金币」这条判据没有区分力
    diamonds = [item for item in items if item.zone == ZONE_FULL_PRICE]
    assert all(item.blue_pixels >= 5 for item in diamonds)


@pytest.mark.evidence
def test_numbering_skips_the_empty_slot(frame, layout, fixture, pool):
    """第 3 行只有 4 张卡，第 15 格是空位——它不能算成一件商品。"""
    assert len(layout.cells) == DAILY_ITEM_TOTAL
    items = read_frame(frame, layout, fixture, pool)
    assert [item.index for item in items] == list(range(1, len(TRUTH) + 1))
    empty = layout.cells[14]
    assert (empty.row, empty.col) == (2, 4)


@pytest.mark.evidence
def test_empty_slot_has_no_content_and_is_dropped(frame, layout, fixture, pool):
    """空位的判据是**内容**，不是「有没有商品框描边」。

    实测（`checkbox-unchecked.png`，2026-09-20）：**「已售完」的卡片描边会变暗**——
    格内亮饱和像素占比掉到 0.013~0.062，而正常卡片是 0.15~0.39。用描边当「有没有商品」
    的判据会把已售完的格子整批丢掉，而「已售完」恰恰是要用 OCR 读出来的东西。
    所以这里只按内容判，且已售完本身就是内容。
    """
    items = read_frame(frame, layout, fixture, pool)
    assert all(item.name or item.raw_text or item.price is not None for item in items)
    # 空位那一格在固件里一个 token 都没有
    assert fixture["cells"][14]["tokens"]["文本带"] == []


@pytest.mark.evidence
def test_keep_blank_returns_the_whole_geometric_grid(frame, layout, fixture, pool):
    """分区统计（不需要 OCR）时要看得到完整几何网格，所以留一个显式的开关。"""
    items = read_items(
        frame,
        layout,
        ocr=fake_ocr_from_fixture(fixture),
        pool=pool,
        templates=load_badge_templates(IMAGE_DIR),
        badge_roi=BADGE_ROI,
        keep_blank=True,
    )
    assert len(items) == len(layout.cells)


def test_sold_out_cell_is_kept_because_sold_out_is_content():
    """只有一条「已售完」的格子必须留下——它既不是空位，也正是判定「买不了」的依据。"""
    tokens = [Token("已售完", (60, 578, 60, 22))]
    parsed = read_cell(tokens, [])
    assert parsed["sold_out"] is True
    assert parsed["name"] == "" and parsed["price"] is None


@pytest.mark.evidence
def test_click_point_falls_inside_the_cell(frame, layout, fixture, pool):
    for item in read_frame(frame, layout, fixture, pool):
        x, y = item.click
        assert item.cell.x - 12 <= x <= item.cell.x + item.cell.w + 12
        assert item.cell.y - 12 <= y <= item.cell.y + item.cell.h + 12


# ---------------------------------------------------------------------------
# 2. 文本带：不跨行（用户对「已售完」特别点出的风险）
# ---------------------------------------------------------------------------


@pytest.mark.evidence
def test_text_band_never_bleeds_into_a_neighbouring_row(frame, layout):
    """逐格 ROI 的上下界都必须落在本行内——否则「已售完」会读到别行的内容。"""
    for cell in layout.cells:
        x, y, w, h = cell_text_roi(frame, layout, cell)
        assert cell.x <= x and x + w <= cell.x + cell.w
        assert y >= cell.y - TEXT_BAND_ABOVE
        assert y + h <= cell.y + cell.h, "文本带不得越过本格下沿（向下溢出）"
        if cell.row > 0:
            above = layout.row_cells(cell.row - 1)[0]
            assert y > above.y + above.h, "文本带不得碰到上一行的卡片"
        if cell.row + 1 < layout.rows:
            below = layout.row_cells(cell.row + 1)[0]
            assert y + h < below.y, "文本带不得碰到下一行的卡片"


@pytest.mark.evidence
def test_text_band_contains_the_name_and_the_price(frame, layout, fixture):
    """名字与价格都必须整块落在这条带里（空位那格两边都是空的）。"""
    band_tokens = {tuple(cell["rois"]["文本带"]): cell["tokens"]["文本带"] for cell in fixture["cells"]}
    checked = 0
    for cell in layout.cells:
        band = cell_text_roi(frame, layout, cell)
        x, y, w, h = band
        for text, box in band_tokens[band]:
            bx, by, bw, bh = box
            assert y <= by and by + bh <= y + h + 6, (
                f"token「{text}」{box} 超出了文本带 {band}"
            )
            checked += 1
    assert checked > 20, "这条断言必须真的覆盖到名字与价格"


@pytest.mark.evidence
def test_measurements_that_justify_the_band(frame, layout):
    """把「为什么是 50」的数字钉住。

    实测（本帧 15 格）：商品名框上沿 = 格顶 +99~102，价格框上沿 = 格顶 +134，
    所以上界取「价格框上沿 − 50」既有 15px 余量、又不会碰到上一行的卡片。
    """
    rows = {cell.row: cell for cell in layout.cells}
    assert sorted(rows) == [0, 1, 2]
    for row in (0, 1, 2):
        top = layout.row_price_top(row)
        assert top is not None
        assert 130 <= top - rows[row].y <= 138, f"第 {row + 1} 行「价格框上沿 − 格顶」实测 134"
    # 行距 > 格高：本格下沿与下一格上沿之间有空隙，这是「不会向下溢出」的几何前提
    assert rows[1].y - (rows[0].y + rows[0].h) > 0
    assert rows[2].y - (rows[1].y + rows[1].h) > 0


# ---------------------------------------------------------------------------
# 3. 价格只认价格框里的那个数字（错一次就可能把收费商品当免费的买）
# ---------------------------------------------------------------------------


def test_price_outside_the_price_box_is_ignored():
    """实测格内 dy≈81 处另有一个数字（商品美术下方的小圆牌），dy≈133 才是价格。"""
    tokens = [
        Token("10", (91, 894, 25, 16)),  # 小圆牌，center y = 902
        Token("20", (96, 943, 36, 26)),  # 真价格，center y = 956
    ]
    parsed = read_cell(tokens, [], price_box=(90, 944, 110, 25), price_min_x=110)
    assert parsed["price"] == 20


def test_currency_icon_token_is_not_taken_as_price():
    """币种图标会被 OCR 读成 `0`/`5`/`国`/`à`；它必须被「价格数字区左界」挡掉。"""
    cell = CellRect(x=16, y=438, w=142, h=166, row=0, col=0)
    price_box = (20, 572, 110, 25)
    min_x = price_number_min_x(price_box, cell)
    tokens = [
        Token("0", (20, 572, 26, 24)),  # 图标被读成 0，center x = 33
        Token("5", (112, 575, 14, 17)),  # 真价格，center x = 119
    ]
    parsed = read_cell(tokens, [], price_box=price_box, price_min_x=min_x)
    assert parsed["price"] == 5, "图标那个 0 不能被当成价格（否则会被判成免费）"


def test_six_digit_price_merged_with_the_icon_is_still_read():
    """6 位价格会与图标并成一个 token（实测 `200,000` 宽 120，从价格框左端起）；
    判据用的是 token 中心而不是左缘，所以照样收得进来。"""
    cell = CellRect(x=442, y=810, w=142, h=166, row=2, col=3)
    price_box = (447, 943, 112, 26)
    tokens = [Token("200,000", (444, 940, 120, 29))]
    parsed = read_cell(
        tokens, [], price_box=price_box, price_min_x=price_number_min_x(price_box, cell)
    )
    assert parsed["price"] == 200000


def test_without_price_box_it_falls_back_to_first_number():
    """没有价格框信息时退回旧行为（调用方给了框才收边界）。"""
    tokens = [Token("3", (254, 760, 18, 18))]
    assert read_cell(tokens, [])["price"] == 3


# ---------------------------------------------------------------------------
# 4. 已售完（用户定稿：改用「已售完」的 OCR，不再看限购 0/N）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["已售完", "已 售 完", "己售完", "巳售完", "已集完", "已售芜"])
def test_sold_out_variants_are_recognised(text):
    assert is_sold_out(text)


@pytest.mark.parametrize("text", ["限购：0/1", "售", "已", "完", "200,000", "空白碎片惊喜包"])
def test_not_sold_out(text):
    """三个字里只留一个容错位：全容错会把杂字读成已售完，那是**少买**（静默失败）。"""
    assert not is_sold_out(text)


def test_sold_out_mark_has_exactly_one_loose_position():
    assert SOLDOUT_MARK.pattern.count("[") == 3
    assert "[售集]" in SOLDOUT_MARK.pattern, "中间那个字必须命中，才挡得住价格行里的杂字"


def test_sold_out_cell_is_not_buyable():
    item = MarketItem(
        index=1, cell=CellRect(0, 0, 142, 166, 0, 0), name="速通票", sold_out=True, price=20
    )
    assert not item.buyable_now
    assert item.price_text() == "已售完"
    assert item.signature_key() == (0, "速通票")


def test_limit_zero_is_a_redundant_sold_out_guard():
    """「已售完」是主判据，限购 0 只作冗余保险。"""
    tokens = [Token("限购：0/1", (55, 817, 69, 23))]
    assert read_cell(tokens, [])["limit"] == 0


# ---------------------------------------------------------------------------
# 5. 名称：只在池内认，且取最长匹配
# ---------------------------------------------------------------------------


def test_resolve_name_only_accepts_pool_names():
    pool = ["金酒铃", "金酒铃小福袋"]
    assert resolve_name("金酒铃小福袋", pool) == "金酒铃小福袋"
    assert resolve_name("金酒铃", pool) == "金酒铃"
    assert resolve_name("不存在的商品", pool) is None


def test_resolve_names_scans_all_tokens_in_the_cell():
    tokens = [Token("限购：1/1", (0, 0, 10, 10)), Token("速通票", (0, 0, 10, 10))]
    assert resolve_names(tokens, ["速通票"]) == "速通票"


def test_price_value_strips_thousands_separators():
    assert price_value("200,000") == 200000
    assert price_value("80 000") == 80000
    assert price_value("à") is None
    assert is_free_price("0")


# ---------------------------------------------------------------------------
# 6. 完整商品框：徽标归属的边界（用户 2026-09-20 的复合判据）
# ---------------------------------------------------------------------------


@pytest.mark.evidence
def test_complete_frame_extends_upward_by_36px(layout):
    cell = layout.cells[0]
    x, y, w, h = complete_frame(cell, layout.card_scale)
    assert (x, w) == (cell.x, cell.w)
    assert cell.y - y == complete_frame_up(layout.card_scale)
    assert cell.y - y == COMPLETE_FRAME_UP, "基线（列周期≈143）上应当就是 36px"


@pytest.mark.evidence
def test_badge_lands_in_the_complete_frame_of_its_own_cell(frame, layout, fixture, pool):
    """徽标挂在卡片左上角、有一半探出上缘；完整框要把它整块收进来。"""
    items = read_frame(frame, layout, fixture, pool)
    marked = [item for item in items if item.badge_score > 0]
    assert len(marked) == 6, "本帧 1 免费 + 2 个 50% + 3 个 20%"
    for item in marked:
        _x, y, _w, h = complete_frame(item.cell, layout.card_scale)
        assert y < item.cell.y, "完整框必须比检出框高"
        assert h > item.cell.h


@pytest.mark.evidence
def test_price_top_offsets_are_stable_across_rows(layout):
    tops = [layout.row_price_top(row) for row in range(layout.rows)]
    assert len(tops) == 3
    deltas = [b - a for a, b in zip(tops, tops[1:])]
    assert all(180 <= d <= 190 for d in deltas), f"行距实测 185~186，得到 {deltas}"

"""市集支付与打工市集的失败保护。只读已保存的截图。"""

import json
import subprocess
import sys
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from tests import ROOT
from market.actions import confirmed_payment
from market.catalog import Catalog
from market.currency import COIN, DIAMOND, WORK, list_currency, panel_currency
from market.daily import pick
from market.infra.grid import visible_layout
from market.infra.layout import detect_layout, has_unread_row, visible_grid
from market.infra.text import Token, ZONE_COIN, ZONE_DISCOUNT, ZONE_FREE, ZONE_WORK
from market.items import MarketItem, cell_regions, describe_sold_item
from market.payment import Order, parse_amount, parse_quantity
from market.rules import rules_from_attach
from market.work import describe_work_item
from tools.pipeline_nodes import load_pipeline
from utils.params import as_bool
from utils.session import Session, session_of
from utils.status import Status


EVIDENCE = ROOT / "DevDocs/evidence"
WORK_ROOT = EVIDENCE / "work-market-20261226"
GRAPH = load_pipeline(ROOT / "assets/resource/base/pipeline/market")


@pytest.mark.evidence
def test_buy_button_is_caption_independent_and_zero_is_still_mandatory():
    result = subprocess.run(
        [sys.executable, "-m", "tools.measure.market_payments", "--buttons"],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=90,
    )
    assert result.returncode == 0, result.stderr
    rows = json.loads(result.stdout)
    assert {k for k, v in rows.items() if v["DailyMarketBuyFreeClick"]} == {
        "free", "free_archive", "no_caption",
    }
    assert rows["paid"]["DailyMarketBuyButton"] and not rows["paid"]["DailyMarketZeroText"]
    assert rows["no_price"]["DailyMarketBuyButton"] and not rows["no_price"]["DailyMarketZeroText"]
    for key in ("no_left", "no_right", "no_fill", "list"):
        assert not rows[key]["DailyMarketBuyButton"]
    assert rows["no_caption"]["target"] == rows["free"]["target"] == [383, 786, 153, 46]


@pytest.mark.parametrize("lines,expected", [
    (["15000"], 15000), (["15,000"], 15000), (["15，000"], 15000), ([], None),
    (["0"], None), (["-1"], None), (["10O"], None), (["15,00"], None),
    (["15", "000"], None), (["2.0"], None), (["100", "100"], None),
])
def test_amount_is_one_positive_integer(lines, expected):
    assert parse_amount(lines) == expected


@pytest.mark.parametrize("lines", [
    ["购物 5/5"], ["0/1"], ["2/1"], ["1/0"], ["1/1", "3/3"], ["51/51x"], [],
])
def test_quantity_rejects_inconsistent_or_ambiguous_lines(lines):
    assert parse_quantity(lines) == (None, None)


@pytest.mark.evidence
@pytest.mark.parametrize("file,counts,price", [
    ("04-bell-failed.png", (4, 5), 15000),
    ("05-gems-failed.png", (1, 10), 5000),
    ("13-bell-max.png", (5, 5), 15000),
])
def test_work_rechecks_split_label_and_sticker_price(file, counts, price):
    from market.payment import price_matches, read_quantity
    from tools.device import DEFAULT_RESOURCE, _run_reco, load_bundle
    from tools.probe_pipeline import OfflineController, Tasker, read_frame

    path = EVIDENCE / "market-guild-20261231" / file
    controller, tasker = OfflineController(), Tasker()
    controller.frame = image = read_frame(path)
    assert controller.post_connection().wait().succeeded and tasker.bind(load_bundle(DEFAULT_RESOURCE), controller)

    def recognize(kind, param, frame):
        return _run_reco(tasker, kind, dict(roi=param.roi, expected=param.expected, threshold=param.threshold), frame)

    context = SimpleNamespace(run_recognition_direct=recognize)
    assert read_quantity(context, image) == counts
    order = Order("虹石" if price == 5000 else "金酒铃", WORK, price, "WorkMarketBuyClick")
    assert price_matches(context, image, order, counts[0])
    assert not price_matches(context, image, order, counts[0] + 1)


@pytest.mark.evidence
def test_no_blue_pixels_are_not_enough_to_authorize_coin_payment():
    image = cv2.imread(str(EVIDENCE / "navigation-20261226/02-market.png"))
    layout = detect_layout(image)
    def currency(cell):
        return list_currency(image, layout, cell, cell_regions(image, layout, cell)[1])

    assert [currency(cell) for cell in layout.cells] == [DIAMOND] * 12 + [COIN] * 3
    first = layout.cells[0]
    image[572:597, first.x:first.x + 36] = (35, 35, 35)
    assert not currency(first)


@pytest.mark.evidence
def test_work_purchase_requires_boolean_switch_and_individual_opt_in():
    config = GRAPH["WorkMarketConfig"]["attach"]
    assert config["buy_work"] is True
    image = cv2.imread(str(WORK_ROOT / "historical-work.png"))
    layout = detect_layout(image)
    assert len(layout.cells) == 15
    for cell in layout.cells:
        assert list_currency(image, layout, cell, cell_regions(image, layout, cell)[1]) == WORK
    target = MarketItem(2, layout.cells[1], name="金酒铃", currency=WORK, zone=ZONE_WORK, price=35000)
    def rules(**fields):
        return rules_from_attach({**config, **fields}, as_bool=as_bool)

    assert not rules().wants(target)
    assert not rules(buy_work=True).wants(target)
    assert rules(pick_work_金酒铃=True).wants(target)
    assert not rules(buy_work=False, pick_work_金酒铃=True).wants(target)
    assert not rules(buy_work="true", pick_work_金酒铃=True).wants(target)
    permitted = rules(buy_work=True, pick_work_金酒铃=True)
    assert permitted.wants(target)
    for zone, currency in ((ZONE_WORK, COIN), (ZONE_FREE, WORK), (ZONE_DISCOUNT, DIAMOND), (ZONE_COIN, COIN)):
        target.zone, target.currency = zone, currency
        assert not permitted.wants(target)


@pytest.mark.evidence
@pytest.mark.parametrize("unit,currency,quantity,node,title,expected", [
    (15000, WORK, 5, "WorkMarketBuyClick", "金酒铃", True),
    (35000, WORK, 5, "WorkMarketBuyClick", "金酒铃", False),
    (15000, COIN, 5, "WorkMarketBuyClick", "金酒铃", False),
    (15000, WORK, 1, "WorkMarketBuyClick", "金酒铃", False),
    (15000, WORK, 5, "DailyMarketBuyClick", "金酒铃", False),
    (15000, WORK, 5, "WorkMarketBuyClick", "金酒铃小福袋", False),
])
def test_final_guard_rechecks_one_frame(monkeypatch, unit, currency, quantity, node, title, expected):
    from utils import session as sessions
    monkeypatch.setattr(sessions, "_SESSIONS", {})
    session = session_of(3001)
    session.pending_item = "金酒铃"
    session.catalog = Catalog()
    session.catalog.order = Order("金酒铃", currency, unit, "WorkMarketBuyClick", quantity)
    frame = cv2.imread(str(WORK_ROOT / "historical-work-5of5.png"))
    assert panel_currency(frame).name == WORK
    args = SimpleNamespace(task_detail=SimpleNamespace(task_id=3001), node_name=node, image=frame)

    class Context:
        def run_recognition(self, name, image):
            assert image is frame
            assert name in {"MarketPurchaseDialog", "DailyMarketBuyButton"}
            return SimpleNamespace(hit=True, box=(439, 795, 45, 29))

        def run_recognition_direct(self, kind, param, image):
            assert kind == "OCR" and np.shares_memory(image, frame)
            assert param.roi == (0, 0, image.shape[1], image.shape[0])
            top = (image.ctypes.data - frame.ctypes.data) // frame.strides[0]
            text = {355: title, 655: "购买数量 5/5", 750: "75,000"}[top]
            return SimpleNamespace(hit=True, filtered_results=[SimpleNamespace(text=text)])

    assert bool(confirmed_payment(Context(), args)) is expected


def test_work_preview_does_not_assume_fifteen_items_means_complete():
    catalog = Catalog(total=None)
    image = cv2.imread(str(WORK_ROOT / "historical-work.png"))
    layout = detect_layout(image)
    catalog.absorb(layout, [MarketItem(i, cell) for i, cell in enumerate(layout.cells, start=1)])
    assert not catalog.complete
    assert GRAPH["WorkMarketBuyClick"]["recognition"]["param"]["custom_recognition"] == "Market.PaymentGuard"
    assert GRAPH["WorkMarketBuyClick"]["on_error"] == [
        "MarketCancelUnconfirmed", "WorkMarketFailureCleanup",
    ]


@pytest.mark.evidence
def test_work_scroll_rejects_a_stalled_first_page_and_drops_the_clipped_row():
    top = cv2.imread(str(EVIDENCE / "assistant-20261226/62-work-top.png"))
    bottom = cv2.imread(str(EVIDENCE / "assistant-20261226/63-work-bottom.png"))
    first = visible_layout(detect_layout(top))
    last = visible_layout(detect_layout(bottom))
    assert has_unread_row(top, first) and not has_unread_row(bottom, last)
    assert first.price_tops == [572, 758, 944]
    assert last.price_tops == [672, 858, 1038]
    assert [c.y for c in last.cells if c.col == 0] == [538, 724, 904]
    assert [c.row for c in last.cells if c.col == 0] == [0, 1, 2]
    context = SimpleNamespace(
        get_node_data=GRAPH.get,
        run_recognition=lambda *_: SimpleNamespace(hit=True),
    )
    for frame, layout, stalled in ((top, first, True), (bottom, last, False)):
        catalog = Catalog(total=None)
        items = [MarketItem(i, c, raw_text=f"格{i}") for i, c in enumerate(layout.cells, 1)]
        screen = catalog.absorb(layout, items)
        for _ in range(2):
            catalog.before_swipe(screen)
            catalog.absorb(layout, items)
        outcome = pick(
            context, node_name="WorkMarketPick", image=frame,
            session=Session(catalog=catalog), status=Status(None, "WorkMarketPick"),
        )
        assert outcome.failed == stalled and outcome.done != stalled
        assert not outcome.item and not outcome.scroll


@pytest.mark.evidence
def test_daily_pass_clipped_row_and_discount_stability():
    from tools.measure.market import pass_samples

    regular, top, bottom, same = pass_samples()
    assert [s["unread"] for s in (regular, top, bottom, same)] == [False, True, False, False]
    assert [entry[2] for entry in regular["items"] if entry[2]] == [50]*2 + [20]*3
    assert [entry[2] for entry in top["items"] if entry[2]] == [50]*3 + [20]*5
    assert len(top["items"]) == 15 and len(bottom["items"]) == 13
    assert top["items"][5:] == bottom["items"][:10] == same["items"][:10]
    assert bottom["items"][10:] == [
        ["初级营养惊喜包", ZONE_COIN, None], ["特卖型录", ZONE_COIN, None], ["入门营养惊喜包", ZONE_COIN, None],
    ]
    image = cv2.imread(str(EVIDENCE / "gacha-skip-20261229/11-market.png"))
    grid = visible_grid(image)
    named = describe_sold_item(image, grid, MarketItem(1, grid.cells[0], sold_out=True))
    assert named.raw_text == "能量饮料" and not named.name and not named.buyable_now
    assert bottom["prices_y"] == [672, 858, 1040]
    assert bottom["digits"][1]["discount:20"] > .90 > bottom["digits"][1]["discount:50"]


@pytest.mark.evidence
@pytest.mark.parametrize("remaining", range(3))
def test_last_gold_row_with_only_one_visible_price(remaining):
    # 只在内存遮暗两列，验证余下任意一列的单格价格仍能定位。
    image = cv2.imread(str(EVIDENCE / "gacha-skip-20261229/12-market-bottom.png"))
    for col in range(3):
        if col != remaining:
            block = image[905:1079, 143*col:143*(col+1)]
            block[:] = block * .36
    layout = visible_grid(image)
    assert layout.rows == 3 and not has_unread_row(image, layout)
    assert abs(layout.price_tops[-1] - 1040) <= 4
    cell = layout.row_cells(2)[remaining]
    assert list_currency(image, layout, cell, cell_regions(image, layout, cell)[1]) == COIN


@pytest.mark.evidence
def test_preview_only_amount_and_dimmed_art_cannot_authorize_an_order():
    top = cv2.imread(str(EVIDENCE / "assistant-20261226/62-work-top.png"))
    bottom = cv2.imread(str(EVIDENCE / "assistant-20261226/63-work-bottom.png"))
    layout = visible_layout(detect_layout(top))
    config = GRAPH["WorkMarketConfig"]["attach"]
    rules = rules_from_attach({**config, "buy_work": True, "pick_work_金酒铃": True}, as_bool=as_bool)

    def retry(roi, expected, threshold):
        assert roi == (22, 1043, 113, 26)
        return [Token("12,500", (65, 1045, 64, 18))]

    sold = MarketItem(2, layout.cells[1], sold_out=True)
    named = describe_sold_item(top, layout, sold)
    assert named.raw_text == "金酒铃" and not named.name and not rules.wants(named)
    layout = visible_layout(detect_layout(bottom))
    # 即使原本是授权商品，补读价也不能变成购买单价。
    item = MarketItem(11, layout.cells[10], name="金酒铃", currency=WORK, zone=ZONE_WORK)
    display = describe_work_item(bottom, layout, item, preview=True, ocr=retry, threshold=0.7)
    assert display.preview_price == 12500 and display.price is None
    assert not rules.wants(display)
    assert describe_work_item(bottom, layout, item, preview=False, ocr=retry, threshold=0.7) is item

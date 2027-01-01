"""市集的提速不能改变货位、授权范围或点击点。仅使用合成像素。"""

from threading import get_ident
from types import SimpleNamespace

import numpy as np
import pytest

from market import art, items
from market.infra.art import ArtMatch
from market.infra.grid import CellRect, GridLayout
from market.infra.text import Token
from market.ocr import read_lines, read_tokens


@pytest.mark.parametrize("pitch", [142, 143])
def test_quick_path_keeps_all_competitors_and_refines_the_winner(monkeypatch, pitch):
    templates = (("A", tuple(art.ART_SIZES)), ("B", tuple(art.ART_SIZES)))
    monkeypatch.setattr(art, "art_templates", lambda scale: templates)
    calls = []

    def rank(crop, options):
        calls.append(tuple(options))
        if len(calls) == 1:
            return ArtMatch("B", .95, .80, (9, 6, 8, 7))
        return ArtMatch("B", .98, -1, (8, 5, 10, 9))

    monkeypatch.setattr(art, "rank_templates", rank)
    match = art._match_art.__wrapped__(bytes(20 * 20 * 3), 20, 20, round(pitch / 143, 3))
    assert calls == [(("A", (76,)), ("B", (76,))), (templates[1],)]
    assert match == ArtMatch("B", .95, .80, (8, 5, 10, 9))


@pytest.mark.parametrize("pitch,score,runner", [(142, .91, .6), (142, .94, .88), (160, .99, .2)])
def test_uncertain_matches_and_unknown_scales_require_full_comparison(monkeypatch, pitch, score, runner):
    templates = (("A", tuple(art.ART_SIZES)), ("B", tuple(art.ART_SIZES)))
    monkeypatch.setattr(art, "art_templates", lambda scale: templates)
    calls = []

    def rank(crop, options):
        calls.append(tuple(options))
        if calls[-1] == templates:
            return ArtMatch("A", .98, .96)
        return ArtMatch("B", score, runner)

    monkeypatch.setattr(art, "rank_templates", rank)
    match = art._match_art.__wrapped__(bytes(20 * 20 * 3), 20, 20, round(pitch / 143, 3))
    assert not match.name and calls[-1] == templates
    assert len(calls) == (1 if pitch == 160 else 2)


@pytest.mark.parametrize("fragments", [False, True])
def test_artwork_preserves_slot_order_and_keeps_ocr_on_the_calling_thread(monkeypatch, fragments):
    image = np.zeros((220, 720, 3), np.uint8)
    cells = [CellRect(5 + 142 * n, 10, 142, 166, 0, n) for n in range(5)]
    layout = GridLayout(cells=cells, col_pitch=142, price_tops=[144])
    caller = get_ident()
    labels = [str(i) for i in range(5)]
    reads = []
    threads = {}

    def recognize(screen, grid, cell):
        threads[cell.col] = get_ident()
        assert screen is image and grid is layout
        return ArtMatch(labels[cell.col], .95, .80, (cell.x + 8, cell.y + 5, 10, 9))

    def ocr(roi, expected, threshold):
        assert get_ident() == caller
        x, y, w, h = roi
        n = len(reads)
        reads.append(roi)
        assert cells[n].x <= x < cells[n].x + cells[n].w
        return [Token(str(100 + n), (x + w // 2, y, 22, h))]

    monkeypatch.setattr(items, "match_fragment" if fragments else "match_cell_art", recognize)
    shelf = items.read_items(image, layout, pool=labels, ocr=ocr, fragments=fragments)
    assert [item.name for item in shelf] == labels
    assert [item.price for item in shelf] == list(range(100, 105))
    assert [item.click for item in shelf] == [(cell.x + 13, cell.y + 9) for cell in cells]
    assert len(set(reads)) == len(cells)
    assert threads[0] == caller
    assert all(threads[n] != caller for n in range(1, len(cells)))
    assert len(set(threads.values()) - {caller}) <= 3


def test_ocr_crops_only_the_requested_box_and_translates_results():
    image = np.zeros((1280, 720, 3), np.uint8)
    image[431:456, 68:190] = 42
    box = (68, 431, 122, 25)

    def recognize(kind, params, pixels):
        assert kind == "OCR" and pixels.shape == (25, 122, 3) and np.all(pixels == 42)
        assert params.roi == (0, 0, 122, 25)
        assert params.model == "other" and params.expected == [".+"] and params.threshold == .90
        return SimpleNamespace(hit=True, filtered_results=[
            SimpleNamespace(text="0", box=(2, 3, 17, 18)),
            SimpleNamespace(text="12,500", box=(30, 3, 66, 18)),
        ])

    context = SimpleNamespace(run_recognition_direct=recognize)
    tokens = read_tokens(context, image, box, [".+"], .90, model="other")
    assert tokens == [Token("0", (70, 434, 17, 18)), Token("12,500", (98, 434, 66, 18))]
    assert items.read_price(tokens, price_box=box, price_min_x=93) == 12500
    assert read_lines(context, image, box, model="other") == ["0", "12,500"]


@pytest.mark.parametrize("box", [(-1, 68, 2, 5), (0, 0, 0, 2), (714, 10, 7, 8), (14, 1279, 3, 2)])
def test_empty_or_clipped_regions_do_not_read_another_price(box):
    image = np.zeros((1280, 720, 3), np.uint8)
    assert read_tokens(None, image, box, [".+"], .9) == []
    assert read_lines(None, image, box) == []


@pytest.mark.parametrize("state,expected", [
    ("sold", "done"), ("processed", "done"), ("pending", "item"),
    ("preview", "scroll"), ("disabled", "scroll"), ("missing", "scroll"),
    ("wrong-currency", "scroll"), ("wrong-price", "scroll"), ("last-row", "scroll"),
])
def test_work_market_skips_a_page_only_after_handling_all_selected_packs(monkeypatch, state, expected):
    from market import daily
    from market.catalog import Catalog
    from market.currency import WORK
    from market.infra.text import ZONE_WORK
    from utils.session import Session

    config = {
        "market": "work", "pool": ["金酒铃", "虹石", "符纹墨水"],
        "buy_work": state != "disabled", "preview_only": state == "preview",
        "pick_work_金酒铃": True, "pick_work_虹石": True, "pick_work_符纹墨水": state == "last-row",
    }
    cells = [CellRect(5 + 142 * n, 10, 142, 166, 0, n) for n in range(3)]
    layout = GridLayout(cells=cells, col_pitch=142, price_tops=[144])
    shelf = [
        items.MarketItem(1, cells[0], raw_text="金酒铃", sold_out=True),
        items.MarketItem(2, cells[1], raw_text="虹石", sold_out=True),
        items.MarketItem(3, cells[2], name="金酒铃", price=15000, zone=ZONE_WORK, currency=WORK),
    ]
    if state == "missing":
        shelf.pop()
    elif state == "wrong-currency":
        shelf[-1].currency = ""
    elif state == "wrong-price":
        shelf[-1].price = None
    elif state == "sold":
        shelf[-1].sold_out = True

    catalog = Catalog(total=None)
    screen = catalog.absorb(layout, shelf)
    if state not in ("pending", "missing", "sold"):
        catalog.mark_done(screen, shelf[-1])
    monkeypatch.setattr(daily, "read_attach", lambda *_: config)
    monkeypatch.setattr(daily, "page_ok", lambda *_: True)
    monkeypatch.setattr(daily, "has_unread_row", lambda *_: True)
    monkeypatch.setattr(daily, "cell_still_matches", lambda *_: True)
    context = SimpleNamespace(get_node_data=lambda _: {},
                              run_recognition=lambda name, _: SimpleNamespace(hit=name == "DailyMarketUncheckedBox"))
    status = SimpleNamespace(note=lambda _: None, debug=lambda _: None)
    result = daily.pick(context, node_name="WorkMarketPick", image=None, session=Session(catalog=catalog), status=status)
    assert not result.failed and getattr(result, expected)
    assert catalog.swipes == int(expected == "scroll")
    if result.item:
        assert result.item is shelf[-1]

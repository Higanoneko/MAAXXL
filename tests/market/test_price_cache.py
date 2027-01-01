"""市集报价只按同任务内明确的货架格复用，购买与刷新有独立核价。"""
from types import SimpleNamespace

import numpy as np
import pytest

from market import items
from market.catalog import Catalog
from market.currency import ESSENCE, WORK
from market.infra.grid import CellRect, GridLayout
from market.infra.text import Token
from market.work import unselected_singles


def test_only_identical_non_target_positive_text_can_move_with_a_column():
    cache = items.OverlapPrices(frozenset({"勾选"}))
    calls = []
    image = np.zeros((120, 120, 3), np.uint8)
    cell = CellRect(0, 0, 100, 50, 0, 0)

    def read(name, y):
        def ocr(roi, expected, threshold):
            calls.append(name)
            return [Token("0" if name == "零" else "120", (46, y, 30, 14))]
        return cache.read(image, (0, y, 100, 20), cell, name, ocr, .7)

    assert read("正价", 60)[0].text == "120"
    assert read("正价", 10)[0].box == (46, 10, 30, 14)
    assert calls == ["正价"] and cache.hits == 1
    image[11, 55] = 255
    read("正价", 10)
    assert len(calls) == 2
    for name in ("", "零", "勾选"):
        read(name, 60)
        read(name, 60)
    assert len(calls) == 8 and cache.hits == 1
    catalog = Catalog()
    catalog.overlap_prices = cache
    catalog.invalidate()
    assert catalog.overlap_prices is None


@pytest.mark.parametrize("market,coin,skipped", [
    ("work", WORK, True), ("essence", ESSENCE, True), ("daily", WORK, False),
    ("work", ESSENCE, False), ("essence", "", False),
])
def test_only_unselected_confirmed_non_daily_slots_can_defer(monkeypatch, market, coin, skipped):
    calls = []
    name = "征才广告"
    cell = CellRect(0, 0, 100, 50, 0, 0)
    layout = GridLayout(cells=[cell], price_tops=[30])
    image = np.zeros((60, 100, 3), np.uint8)
    monkeypatch.setattr(items, "_shelf_art", lambda *args: [SimpleNamespace(name=name, box=(1, 2, 20, 30))])
    monkeypatch.setattr(items, "cell_regions", lambda *args: (None, (0, 30, 100, 25)))
    monkeypatch.setattr(items, "list_currency", lambda *args: coin)

    def ocr(box, expected, threshold):
        calls.append(box)
        return [Token("0" if market == "daily" else "5,000", (47, 32, 43, 16))]

    item, = items.read_items(image, layout, ocr=ocr, pool=[name], work=market == "work",
                             fragments=market == "essence", free_by_price=market == "daily",
                             defer_names=frozenset({name}))
    assert item.price_deferred == skipped and bool(calls) != skipped
    if skipped:
        assert not item.buyable_now and item.price is None
        if market == "work":
            filled = items.complete_work_price(image, layout, item, ocr, .7)
            assert filled.price == 5000 and filled.buyable_now and len(calls) == 1
    elif market == "daily":
        assert item.zone == items.ZONE_FREE


def test_mixed_pack_and_selected_work_items_are_always_quoted():
    unused = unselected_singles(("虹石",))
    assert "征才广告" in unused
    assert not {"虹石", "金酒铃", "银酒铃", "培欲房卡"} & unused

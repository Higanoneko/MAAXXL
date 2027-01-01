"""真实截图回归：名称只由美术决定，包括形似营养包、池外商品与空格。"""
import json

import cv2
import numpy as np
import pytest

from tests import ROOT
from market.art import ART_THRESHOLD, ART_MARGIN, match_cell_art, template_by_name
from market.infra.art import rank_templates
from market.infra.layout import detect_layout
from market.items import read_items
from market.infra.text import Token, ZONE_COIN, ZONE_FULL_PRICE
from market.rules import rules_from_attach
from utils.params import as_bool

EVIDENCE = ROOT / "DevDocs/evidence/daily-market"


@pytest.mark.evidence
@pytest.mark.parametrize("name,filename,position", [
    ("特卖型录", "market-grid-live.png", 5),
    ("能量大满罐", "ticket-live-buy-20261018-before.png", 2),
    ("速通票", "market-grid-14items-checked.png", 11),
    ("培欲房卡", "market-grid-new-items.png", 12),
    ("银酒铃", "market-grid-training.png", 14),
    ("金酒铃", "market-grid-live.png", 11),
    ("困难模式入场券", "market-grid-live.png", 6),
    ("观光工坊入场券", "market-grid-live.png", 7),
    ("健身中心入场券", "market-grid-training.png", 12),
    ("能量饮料", "market-grid-live.png", 1),
    ("征才广告", "market-grid-live.png", 14),
    ("碎片重洗牌", "market-grid-14items-checked.png", 1),
    ("入门营养惊喜包", "market-grid-training.png", 15),
    ("初级营养惊喜包", "market-grid-live.png", 15),
    ("空白碎片惊喜包", "market-grid-new-items.png", 13),
    ("心得兑换券", "ticket-live-buy-20261018-before.png", 14),
])
def test_every_selectable_item_has_a_visually_checked_real_screenshot(name, filename, position):
    image = cv2.imread(str(EVIDENCE / filename))
    layout = detect_layout(image)
    assert match_cell_art(image, layout, layout.cells[position - 1]).name == name


@pytest.mark.evidence
def test_daily_market_nutrition_grades_are_distinct_on_current_device():
    image = cv2.imread(str(EVIDENCE.parent / "navigation-20261226/02-market.png"))
    layout = detect_layout(image)
    for index, name in ((12, "入门营养惊喜包"), (14, "进阶营养惊喜包")):
        match = match_cell_art(image, layout, layout.cells[index])
        assert match.name == name
        assert match.score >= ART_THRESHOLD and match.score - match.runner_up >= ART_MARGIN


@pytest.mark.evidence
@pytest.mark.parametrize("filename,expected", [
    ("market-grid-live.png", [
        "能量饮料", "特卖型录", "培欲房卡", "征才广告", "特卖型录",
        "困难模式入场券", "观光工坊入场券", "健身中心入场券", "培欲房卡", "困难模式入场券",
        "金酒铃", "能量饮料", "银酒铃", "征才广告", "初级营养惊喜包",
    ]),
    ("market-grid-14items-checked.png", [
        "碎片重洗牌", "困难模式入场券", "征才广告", "健身中心入场券", "银酒铃",
        "困难模式入场券", "能量饮料", "健身中心入场券", "能量大满罐", "征才广告",
        "速通票", "金酒铃", "能量饮料", "速通票", "",
    ]),
    ("market-grid-template-live-20261018.png", [
        "符纹墨水", "能量大满罐", "速通票", "观光工坊入场券", "困难模式入场券",
        "速通票", "速通票", "碎片重洗牌", "能量饮料", "观光工坊入场券",
        "能量大满罐", "困难模式入场券", "初级营养惊喜包", "银酒铃", "速通票",
    ]),
])
def test_saved_frames_identify_every_art_without_reading_names(filename, expected):
    image = cv2.imread(str(EVIDENCE / filename))
    layout = detect_layout(image)
    actual = [match_cell_art(image, layout, cell) for cell in layout.cells]
    assert [match.name for match in actual] == expected
    assert all(match.score >= ART_THRESHOLD and match.score - match.runner_up >= ART_MARGIN
               for match in actual if match.name)


@pytest.mark.evidence
def test_nutrition_grade_outside_pool_does_not_become_a_selected_lower_grade():
    image = cv2.imread(str(EVIDENCE / "market-grid-live.png"))
    layout = detect_layout(image)
    item = read_items(image, layout, pool=["入门营养惊喜包"],
                      ocr=lambda roi, expected, threshold: [Token("入门营养惊喜包", tuple(roi))])[-1]
    assert item.raw_text == "初级营养惊喜包"
    assert item.name == ""


def test_near_identical_candidates_preserve_the_competition_score():
    pixels = np.full((8, 8, 3), 120, dtype=np.uint8)
    template = pixels[:4, :4].copy()
    mask = np.full((4, 4), 255, dtype=np.uint8)
    match = rank_templates(pixels, [("A", [(template, mask)]), ("B", [(template, mask)])])
    assert match.score - match.runner_up < ART_MARGIN


def test_ticket_name_and_coin_selection_are_wired_without_changing_defaults():
    import jsonc
    interface = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
    attach = json.loads((ROOT / "assets/resource/base/pipeline/market/daily.json").read_text(encoding="utf-8"))["DailyMarketConfig"]["attach"]
    option = interface["option"]["金币商品"]
    case = next(case for case in option["cases"] if case["name"] == "心得兑换券")
    assert template_by_name()[case["name"]] == "skill_card_ticket"
    assert case["name"] not in option["default_case"]
    override = case["pipeline_override"]["DailyMarketConfig"]["attach"]
    rules = rules_from_attach({**attach, **override}, as_bool=as_bool)
    from market.items import MarketItem
    from market.infra.grid import CellRect
    item = MarketItem(1, CellRect(0, 0, 100, 100, 0, 0), name="心得兑换券", zone=ZONE_COIN,
                      currency="coin", price=100000)
    assert not rules_from_attach(attach, as_bool=as_bool).wants(item)
    assert rules.wants(item)
    item.zone = ZONE_FULL_PRICE
    assert not rules.wants(item)


@pytest.mark.evidence
def test_ticket_transparent_art_is_identified_in_a_synthetic_cell():
    # 合成图只验证素材接线；不冒充上架截图或真实兑换证据。
    image = cv2.imread(str(EVIDENCE / "market-grid-live.png"))
    layout = detect_layout(image)
    cell = layout.cells[0]
    image[cell.y:572, cell.x:cell.x + cell.w] = (40, 40, 40)
    raw = cv2.imread(str(ROOT / "assets/resource/base/image/market/items/skill_card_ticket.png"), -1)
    rgba = cv2.resize(raw, (76, 76), interpolation=cv2.INTER_AREA)
    x, y = cell.x + 30, cell.y + 18
    alpha = rgba[:, :, 3:4] / 255.0
    destination = image[y:y + 76, x:x + 76]
    destination[:] = np.round(rgba[:, :, :3] * alpha + destination * (1 - alpha)).astype(np.uint8)
    assert match_cell_art(image, layout, cell).name == "心得兑换券"


@pytest.mark.evidence
def test_cache_verification_rejects_changed_art_despite_an_old_ocr_name():
    from market.daily import cell_still_matches
    from market.items import MarketItem
    image = cv2.imread(str(EVIDENCE / "market-grid-live.png"))
    layout = detect_layout(image)
    cell = layout.cells[0]
    item = MarketItem(1, cell, name="能量饮料", currency="diamond")
    ocr = lambda roi, expected, threshold: [Token("能量饮料", tuple(roi))]
    assert cell_still_matches(image, layout, item, ocr, ["能量饮料"], 0.7)
    other = layout.cells[2]
    image[cell.y:537, cell.x:cell.x + cell.w] = image[other.y:537, other.x:other.x + other.w]
    assert not cell_still_matches(image, layout, item, ocr, ["能量饮料"], 0.7)

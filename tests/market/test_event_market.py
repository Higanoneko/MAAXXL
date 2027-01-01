"""活动市集的公开规则、授权与滚动测试，以及本机实拍回放。"""
from __future__ import annotations

import csv
from dataclasses import replace
import json
import subprocess
import sys

import jsonc
import numpy as np
import pytest

from tests import ROOT
from market.event import Order, Policy, Shopping, choose, matching_offsets, special_indices, validate
from market.event_vision import FORWARD, OTHER, PRODUCTS, PRODUCT_TIERS, REVERSE, Offer, Page, SeekTop
from market.infra.grid import CellRect

E = ROOT / "DevDocs/evidence/event-market-20261231"
DEFAULT = PRODUCTS[:7] + ("高级营养自选包", "入门营养自选包")
ICONS = tuple(np.random.default_rng(i).integers(0, 256, (22, 22, 3), dtype=np.uint8) for i in (1, 2))


def offer(name, slot=1, cost=100, units=1, *, seed=1, red=False):
    art = np.random.default_rng(seed).integers(0, 256, (50, 62, 3), dtype=np.uint8)
    return Offer(name, slot, cost, CellRect(13, 436, 122, 168, 0, 0), art, units, red)


def shelf(*middle, sold=True):
    special = offer(OTHER, -1, 0) if sold else offer(OTHER, 0, 30)
    return (offer(REVERSE, 1, 2800), offer(FORWARD, 0, 1, 2000), special, *middle,
            offer("金币", cost=8), offer("经验果冻", cost=12), offer("回忆的古币", 0, 2))


def view(offers, balances=(None, None)):
    items = tuple(replace(item, cell=CellRect(13 + i % 5 * 143, 436 + i // 5 * 186, 122, 168,
                                             i // 5, i % 5)) for i, item in enumerate(offers))
    return Page(items, balances, ICONS)


def policy_settings():
    pi = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
    task = next(t for t in pi["task"] if t["entry"] == "EventMarket")
    event = json.loads((ROOT / "assets/resource/base/pipeline/market/event.json").read_text(encoding="utf-8"))
    data = event["EventMarketPolicy"]["attach"].copy()
    for key in task["option"]:
        definition = pi["option"][key]
        defaults = definition["default_case"]
        if definition["type"] == "switch":
            defaults = [defaults]
        for case in definition["cases"]:
            if case["name"] in defaults:
                data.update(case["pipeline_override"]["EventMarketPolicy"]["attach"])
    return data


def test_default_policy_only_uses_its_own_flags_in_catalog_order():
    data = policy_settings()
    assert Policy.from_attach(data) == Policy(True, True, DEFAULT)
    assert PRODUCTS[:12] == ("金酒铃", "银酒铃", "虹石", "能量大满罐", "符纹钥匙", "好宝宝贴纸",
                             "心得兑换券", "速通票", "高级营养自选包", "入门营养自选包", "精华", "符纹墨水")
    assert PRODUCTS[-3:] == ("金币", "经验果冻", "回忆的古币")
    assert Policy.from_attach({"pool": PRODUCTS, "pick_discount_金酒铃": True, "pick_event_金币": 1,
                               "buy_special": "true", "exchange_surplus": 1}) == Policy(False, False, ())
    with pytest.raises(ValueError, match="图鉴"):
        Policy.from_attach({**data, "pool": list(reversed(PRODUCTS))})


def test_tier_boundaries_and_order_agree_with_the_checkbox_groups():
    pi = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
    groups = next(t for t in pi["task"] if t["entry"] == "EventMarket")["option"][2:]
    assert tuple(("活动" + name, keys) for name, keys in PRODUCT_TIERS) == tuple(
        (group, tuple(c["name"] for c in pi["option"][group]["cases"])) for group in groups)


def test_event_panel_titles_distinguish_same_icon_different_products_in_all_languages():
    from market.art import EVENT_TABLE, NAME_TABLE, TITLE_COLUMNS
    from market import panel

    def rows(path):
        with path.open(encoding="utf-8-sig", newline="") as source:
            return {row["renamed_filename"]: row for row in csv.DictReader(source)}

    standard = rows(NAME_TABLE)
    event = rows(EVENT_TABLE)
    assert len(set(standard) & set(event)) == 5
    for icon, row in event.items():
        for column in TITLE_COLUMNS:
            title, key = row[column], row["name_cn"]
            assert panel.match_unique([title], key) == title
            assert not panel.match_unique([title + " 2"], key)
            if icon in standard:
                surprise = standard[icon][column]
                assert not panel.match_unique([surprise], key)
                assert not panel.match_unique([title, surprise], key)


def test_order_does_not_depend_on_checkbox_order_or_shelf_position():
    policy = Policy(False, True, tuple(reversed(PRODUCTS)))
    items = shelf(*[offer(key) for key in reversed(PRODUCTS[:-3])], offer("银酒铃", cost=50))
    selected = []
    done = set()
    while (index := choose(items, policy, done)) is not None:
        selected.append(index)
        done.add(index)
        # 付款不等于买完，原货位确认售罄才能解锁下一档。
        if items[index].key not in PRODUCTS[-3:]:
            items = (*items[:index], replace(items[index], slot=-1, cost=0), *items[index+1:])
    assert [items[i].key for i in selected] == [*PRODUCTS[:2], "银酒铃", *PRODUCTS[2:]]
    assert selected[1] < selected[2]
    assert choose(items, Policy(False, True, ())) is None


def test_unfinished_specials_block_exchange_and_lower_tiers_unless_disabled():
    policy = Policy(True, True, ("金酒铃", "银酒铃"))
    items = shelf(offer(OTHER, 0, 50, red=True), offer("金酒铃", red=True), offer("银酒铃"), sold=False)
    assert list(special_indices(items)) == [2, 3]
    assert choose(items, policy) == 2
    assert choose(items, policy, {2}) is None
    partial = (*items[:2], replace(items[2], red=True), *items[3:])
    assert choose(partial, policy) is None
    assert choose(partial, policy, {5}) is None
    assert choose(items, Policy(False, True, ("银酒铃",))) == 5


@pytest.mark.parametrize("upper,lower", [
    ("银酒铃", "速通票"), ("虹石", "金币"), ("速通票", "初级营养自选包"),
    ("精华", "回忆的古币"), ("中级营养自选包", "经验果冻"),
])
def test_red_or_partially_paid_items_hold_the_tier_until_sold(upper, lower):
    policy = Policy(False, True, (lower, upper))
    extra = () if lower in PRODUCTS[-3:] else (offer(lower),)
    items = shelf(*extra, offer(upper, cost=0, red=True))
    index = len(items) - 4
    next_index = next(i for i, o in enumerate(items) if o.key == lower)
    assert choose(items, policy) is None
    assert choose(items, policy, {index}) is None
    assert choose(items, replace(policy, selected=(lower,))) == next_index
    available = shelf(*extra, offer(upper))
    assert choose(available, policy) == index
    assert choose(available, policy, {index}) is None
    assert choose(shelf(*extra, offer(upper, -1, 0)), policy, {index}) == next_index
    absent = shelf(*extra)
    assert absent[choose(absent, policy)].key == lower


def test_all_price_points_must_sell_out_but_other_items_in_tier_are_still_eligible():
    policy = Policy(False, False, ("精华", "虹石", "银酒铃"))
    items = shelf(offer("精华"), offer("虹石"), offer("银酒铃", red=True), offer("银酒铃", cost=10))
    assert choose(items, policy) == 6
    assert choose(items, policy, {6}) == 4
    assert choose(items, policy, {4, 6}) is None
    items = shelf(offer("精华"), offer("虹石", -1, 0), offer("银酒铃", red=True), offer("银酒铃", -1, 0))
    assert choose(items, policy) is None
    assert choose(shelf(offer("精华"), offer("银酒铃", -1, 0)), policy) == 3


@pytest.mark.parametrize("sold", [True, False])
def test_after_payment_only_a_sold_out_receipt_unlocks_next_tier(sold):
    items = shelf(offer("精华"), offer("银酒铃"))
    state, route = Shopping(Policy(False, False, ("精华", "银酒铃"))).inspect(view(items))
    assert route == "open" and state.order.index == 4
    paid = replace(state, submitted=True, order=replace(state.order, limit=2))
    after = replace(items[4], slot=-1, cost=0) if sold else replace(items[4], red=True)
    state, route = paid.inspect(view((*items[:4], after, *items[5:])))
    assert state.done == {4}
    if sold:
        assert route == "open" and state.order.index == 3
    else:
        assert route == "finish" and state.order is None
        assert "高价值" in state.finish_reason() and "银酒铃" in state.finish_reason()


@pytest.mark.parametrize("reversed_slots", [True, False])
def test_only_forward_quote_after_all_specials_sold(reversed_slots):
    items = shelf(offer("金酒铃", red=True))
    if reversed_slots:
        items = (items[1], items[0], *items[2:])
    policy = Policy(True, True, ("金酒铃",))
    i = choose(items, policy)
    assert i == (0 if reversed_slots else 1) and items[i].key == FORWARD
    assert choose(items, replace(policy, exchange=False)) is None
    assert choose(items, replace(policy, selected=("回忆的古币",))) == len(items) - 1
    all_red = tuple(replace(o, red=True) if o.key == FORWARD else o for o in items)
    assert choose(all_red, policy) is None
    assert choose(shelf(offer("金酒铃", -1, 0)), policy) is None
    reverse = next(o for o in items if o.key == REVERSE)
    with pytest.raises(ValueError, match="授权"):
        Order(0, view(items), reverse, 1).check()


@pytest.mark.parametrize("changes", [{"cost": 10}, {"slot": 1}, {"units": 1}, {"key": REVERSE}])
def test_untrusted_quotes_stop_without_falling_back_to_the_top_bar(changes):
    items = list(shelf(offer("银酒铃")))
    items[1] = replace(items[1], **changes)
    with pytest.raises(ValueError):
        choose(tuple(items), Policy(True, True, PRODUCTS))


def test_middle_extras_and_tail_are_not_specials():
    items = shelf(offer("银酒铃"), offer(OTHER, 0, 10), offer(OTHER, 1, 10), offer("虹石"))
    assert list(special_indices(items)) == [2]
    assert choose(items, Policy(True, True, ("虹石",))) == 6
    assert choose(items, Policy(True, True, ())) is None
    with pytest.raises(ValueError, match="底部"):
        validate(items[:-1])
    with pytest.raises(ValueError, match="资源币"):
        validate(shelf(offer("银酒铃", 0, 20)))


def test_seek_top_and_unique_overlap_on_more_than_eight_scrolls():
    policy = Policy(False, False, ("金酒铃",))
    state = Shopping(policy)
    seek = SeekTop(536, tuple(o.art for o in shelf()[:5]))
    state, route = state.inspect(seek)
    assert route == "top"
    with pytest.raises(ValueError, match="未移动"):
        state.inspect(seek)
    items = shelf(offer("金酒铃"), *[offer(OTHER, seed=i + 3) for i in range(62)])
    views = [view(items[i:i+15]) for i in range(0, len(items) - 10, 5)]
    for page in views[:-1]:
        state, route = state.inspect(page)
        assert route == "down" and state.order is None
    for page in reversed(views):
        state, route = state.inspect(page)
        if route == "open":
            break
        assert route == "top"
    assert len(state.offers) == len(items) and state.order.index == 3
    assert state.confirmed_target(views[0]).key == "金酒铃"
    changed = view([*items[:3], replace(items[3], red=True), *items[4:15]])
    assert state.confirmed_target(changed) is None


def test_missing_row_ambiguous_row_and_lost_swipe_never_become_end_of_list():
    group = tuple(offer(OTHER, seed=i) for i in range(5))
    items = shelf(offer("银酒铃"), offer("精华"), *group, *group, *group)
    state, route = Shopping(Policy(True, True, PRODUCTS)).inspect(view(items[:15]))
    assert route == "down"
    assert len(list(matching_offsets(state.offers, view(items[10:]), extend=True))) == 2
    with pytest.raises(ValueError, match="唯一"):
        state.inspect(view(items[10:]))
    with pytest.raises(ValueError, match="唯一"):
        state.inspect(view(items[-3:]))
    with pytest.raises(ValueError, match="滚动"):
        state.inspect(view(items[:15]))


def test_price_is_primary_and_receipt_is_required_before_reselection():
    items = shelf(offer("银酒铃"), offer("虹石"))
    first = view(items, balances=(99999, 0))
    state, route = Shopping(Policy(False, False, ("银酒铃", "虹石"))).inspect(first)
    assert route == "open" and state.order.index == 3
    assert state.confirmed_target(replace(first, balances=(None, None))) == first.offers[3]
    with pytest.raises(ValueError, match="提交记录"):
        state.inspect(first)
    paid = replace(state, submitted=True, order=replace(state.order, limit=3))
    assert paid.confirmed_target(first) is None
    with pytest.raises(ValueError, match="未售罄"):
        paid.inspect(first)
    after = view([replace(o, red=True) if o.key in ("虹石", "银酒铃") else o for o in items])
    state, route = paid.inspect(after)
    assert route == "finish" and state.done == {3}


@pytest.mark.evidence
def test_all_checkbox_combinations_respect_the_first_unfinished_pi_group():
    """按 PI 独立计算预期货位，在两屏实拍上遍历所有勾选组合。"""
    from itertools import product
    from market.event_vision import read_page
    from tools.measure.event_replay import sample

    pi = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
    groups = next(t["option"] for t in pi["task"] if t["entry"] == "EventMarket")[2:]
    rank = {case["name"]: i for i, group in enumerate(groups) for case in pi["option"][group]["cases"]}
    first = read_page(sample("top", red=(6, 8, 10, 12)))
    last = read_page(sample("bottom", red=(0, 2, 5, 11)), first.icons)
    # 加一格同名白价银酒铃，另有三格买到可购上限，但尚未确认售罄。
    items = first.offers[:10] + last.offers[:-3] + (replace(first.offers[6], red=False, cost=50),) + last.offers[-3:]
    done = {i for i, o in enumerate(items) if o.key in ("能量大满罐", "入门营养自选包", "中级营养自选包")}
    live = {k: [i for i, o in enumerate(items) if o.key == k and not o.sold] for k in rank}
    eligible = {k: [i for i in live[k] if i not in done and not items[i].red] for k in rank}
    for mask in product((False, True), repeat=len(rank)):
        selected = tuple(k for k, yes in zip(rank, mask) if yes)
        tier = min((rank[k] for k in selected if live[k]), default=None)
        expected = next((i for k in selected if rank[k] == tier for i in eligible[k]), None)
        assert choose(items, Policy(False, True, selected[::-1]), done) == expected, selected


@pytest.mark.evidence
def test_recorded_quotes_panels_and_real_red_digits():
    from tools.measure.event_market import build, verify
    build()
    report = verify()
    assert len(report["panels"]) == 14 and len(report["red"]) == 3
    assert all(pixels > 300 for _, _, _, pixels in report["red"])


@pytest.mark.evidence
def test_swapped_quotes_third_token_hidden_balances_and_panel_guards():
    from tools.measure.event_market import frame
    from market import event_vision as v
    image = frame("top")
    image[436:604, 13:135], image[436:604, 156:278] = (
        image[436:604, 156:278].copy(), image[436:604, 13:135].copy())
    image[80:126, 258:402] = image[80:126, 408:552]
    image[83:124, 258:301] = image[475:516, 335:378]
    page = v.read_page(image)
    assert (page.offers[0].key, page.offers[1].key) == (FORWARD, REVERSE)
    assert page.balances == (57, 191959)
    image[79:129] = 0
    page = v.read_page(image)
    assert page.balances == (None, None) and page.top
    assert v.panel_matches(frame("exchange-max"), page, page.offers[0], 57)
    assert not v.panel_matches(frame("exchange-max"), page, page.offers[1], 57)
    assert not v.panel_matches(frame("silver-max"), page, page.offers[0], 10)
    image[446:521, 20:126] = 0
    assert isinstance(v.read_page(image), SeekTop)


@pytest.mark.evidence
def test_next_event_relearns_both_symbols_without_using_the_old_header():
    import cv2
    from market import event_vision as v
    from utils.paths import IMAGE_DIR
    from tools.measure.event_market import frame

    # 用另外两幅素材代表下一期。首两格、价签和面板同步更换，故意保留旧顶栏。
    image = frame("top")
    original = v.read_page(image)
    icons = tuple(cv2.resize(cv2.imread(str(IMAGE_DIR / f"market/items/{name}.png")),
                             (22, 22), interpolation=cv2.INTER_AREA) for name in ("rainbow_gem", "gold"))
    for index, item in enumerate(original.offers):
        if item.sold:
            continue
        tile = v._tile(image, item.cell)
        if index < 2:
            units = tile[86:103, 68:116].copy()
            tile[29:93, 25:89] = cv2.resize(icons[1 - item.slot], (64, 64))
            tile[86:103, 68:116] = units
        tile[137:159, 7:29] = icons[item.slot]
    fresh = v.read_page(image)
    assert fresh.top and fresh.balances == (None, None)
    assert all(np.array_equal(a, b) for a, b in zip(fresh.icons, icons))
    assert not v.panel_matches(frame("silver"), fresh, fresh.offers[6], 1)
    panel = frame("silver")
    panel[755:779, 413:437] = cv2.resize(icons[1], (24, 24))
    assert v.panel_matches(panel, fresh, fresh.offers[6], 1)
    shopping, _ = Shopping(Policy(True, True, DEFAULT)).inspect(original)
    with pytest.raises(ValueError, match="图标改变"):
        shopping.inspect(fresh)


@pytest.mark.evidence
def test_both_red_quotes_still_identify_currencies_and_cannot_authorize_payment():
    from tools.measure.event_market import frame
    from tools.measure.event_replay import sample
    from market import event_vision as v

    first = v.read_page(sample("top", sold=(2, 3, 5), red=(0, 1, 6)))
    assert first.top and [(o.cost, o.red) for o in first.offers[:2]] == [(2800, True), (1, True)]
    assert first.balances == (57, 191959)
    state, route = Shopping(Policy(True, True, ("银酒铃",))).inspect(first)
    assert route == "down"
    state, route = state.inspect(v.read_page(frame("bottom"), first.icons))
    assert route == "finish" and not state.order


@pytest.mark.evidence
def test_faded_edge_rows_are_read_when_clear_on_the_next_scroll():
    from tools.measure.event_market import frame, scroll_samples
    from market import event_vision as v

    first = v.read_page(frame("top"))
    last = v.read_page(frame("bottom"), first.icons)
    state, route = Shopping(Policy(False, False, ("银酒铃",))).inspect(first)
    assert route == "down"
    offsets = (16, 30, 55, 60, 65, 85, 186, 215, 244, 269)
    for offset, image in zip(offsets, scroll_samples(offsets)):
        page = v.read_page(image, first.icons)
        assert page and not page.bottom, offset
        if offset == 60:
            # 下排上沿在 935，边框可见但价签已暗，不能把它当作完整行。
            assert [o.cell.y for o in page.offers[::5]] == [562, 748]
        state, route = state.inspect(page)
        assert route == "down" and not state.order
    state, route = state.inspect(last)
    assert route == "top" and state.complete
    assert [(o.key, o.slot, o.cost) for o in state.offers] == [
        (o.key, o.slot, o.cost) for o in first.offers[:10] + last.offers]
    page = v.read_page(next(scroll_samples([60])), first.icons)
    state, route = state.inspect(page)
    assert route == "open" and state.order.index == 6 and state.order.item.cell.y == 562


@pytest.mark.evidence
def test_partial_rows_and_unlimited_items_crossing_a_row_boundary():
    from tools.measure.event_market import frame
    from market import event_vision as v

    first, bottom = frame("top"), frame("bottom")
    top = v.read_page(first)
    last = v.read_page(bottom, top.icons)
    cards = ([v._tile(first, o.cell) for o in top.offers[:10]] +
             [v._tile(bottom, o.cell) for o in last.offers])
    extras = []
    for i in range(8):
        extra = cards[(6, 8, 9)[i % 3]].copy()
        extra[30:85, 24:99] = cards[i % 6][30:85, 24:99]
        extras.append(extra)

    for count in (1, 2, 3, 4, 8):
        sequence = cards[:15] + extras[:count] + cards[15:]
        state = Shopping(Policy(False, False, ("金币", "好宝宝贴纸")))
        for start in range(0, len(sequence) - 10, 5):
            image = first.copy()
            image[410:1125] = 30
            y0 = 536 if start + 15 >= len(sequence) else 436
            for j, card in enumerate(sequence[start:start + 15]):
                x, y = 13 + 143 * (j % 5), y0 + 186 * (j // 5)
                image[y:y+168, x:x+122] = card
            page = v.read_page(image, state.page.icons if state.page else None)
            assert page
            state, route = state.inspect(page)
            if not state.complete:
                assert route == "down" and state.order is None
        assert route == "open" and len(state.offers) == 24 + count
        assert state.order.index == 20 + count and state.order.item.key == "好宝宝贴纸"
        assert list(special_indices(state.offers)) == [2, 3, 4, 5]
        assert all(o.key == OTHER for o in state.offers[15:15+count])


@pytest.mark.evidence
@pytest.mark.parametrize("case,count", [
    ("entry", 4), ("orders", 3), ("locks", 7), ("safety", 6), ("panels", 4), ("languages", 5),
])
def test_offline_native_market(case, count):
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "tools.measure.event_replay", "--case", case],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=240 * count,
    )
    assert result.returncode == 0, (result.stdout + result.stderr)[-4500:]
    cases = [json.loads(line) for line in result.stdout.splitlines() if line.startswith('{"label":')]
    assert len(cases) == count and all(row["unused"] == 0 for row in cases)

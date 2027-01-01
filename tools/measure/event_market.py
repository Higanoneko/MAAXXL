"""复核活动市集。--write 只输出无账号信息的识别模板和古币商品图。"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))
from utils.paths import IMAGE_DIR
from market.wallet import normalize

S = ROOT / "DevDocs/evidence/event-market-20261231"
OUT = IMAGE_DIR / "market/event"
# (画面, 格子左上 x, y)。仅用于采样，运行时不按格序指认商品。
GOODS = {
    "金酒铃": ("top", 299, 622), "银酒铃": ("top", 156, 622),
    "虹石": ("bottom", 299, 536), "能量大满罐": ("bottom", 156, 536),
    "符纹钥匙": ("bottom", 442, 536), "好宝宝贴纸": ("bottom", 13, 908),
    "心得兑换券": ("bottom", 585, 722), "速通票": ("top", 442, 622),
    "高级营养自选包": ("bottom", 442, 722), "入门营养自选包": ("bottom", 585, 536),
    "精华": ("top", 585, 622), "符纹墨水": ("bottom", 13, 536),
    "初级营养自选包": ("bottom", 13, 722), "中级营养自选包": ("bottom", 156, 722),
    "进阶营养自选包": ("bottom", 299, 722), "金币": ("bottom", 156, 908),
    "经验果冻": ("bottom", 299, 908), "回忆的古币": ("bottom", 442, 908),
}
# 数量栏字形比货币价格细。标注右侧数字串，排除语言标签。
PANELS = {
    "special": "1/1", "exchange": "1/57", "exchange-max": "57/57",
    "silver": "1/10", "silver-max": "10/10", "essence": "1/47", "essence-max": "47/47",
    "gold": "1/23994", "gold-max": "23994/23994", "memory": "1/28",
    "memory-max": "28/28", "memory-26": "26/28", "memory-27": "27/28",
}


def frame(name):
    image = cv2.imread(str(S / f"{name}.png"))
    assert image is not None and image.shape == (1280, 720, 3), name
    return image


def edge_brightness(first, last):
    """首末屏共同一排从 808 移至 536。比较同一批亮像素，复算上下遮罩。"""
    shift = 808 - 536
    levels = {}
    for y in (*range(410, 423), *range(1060, 1122)):
        shaded, clear = (last[y], first[y+shift]) if y < 536 else (first[y], last[y-shift])
        bright = clear.max(axis=1) > 140
        ratio = shaded.max(axis=1)[bright] / clear.max(axis=1)[bright]
        levels[y] = round(float(np.median(ratio)), 4)
    return levels


def scroll_samples(offsets):
    """用两张实拍拼合货架，按测得的亮度重现短滑中间帧。只用于内存回放。"""
    first, last = frame("top"), frame("bottom")
    shift = 808 - 536
    # 在第三排下方的空隙拼接，边缘渐变仅作用于与两张原图重叠的部分。
    shelf = np.concatenate([first[410:985], last[985-shift:1126]])
    levels = edge_brightness(first, last)
    for offset in offsets:
        assert 0 < offset < shift
        image = first.copy()
        image[410:1126] = shelf[offset:offset+716]
        for y, ratio in levels.items():
            original_y = y + offset if y < 536 else y + offset - shift
            original = levels.get(original_y, 1.0)
            image[y] = np.clip(image[y] * (ratio / original), 0, 255)
        yield image


def sweep():
    """逐像素检查两实拍之间所有滚动落点，逐页核对唯一行、币种、价格和红价。"""
    from market import event_vision as v
    from market.event import matching_offsets

    top = v.read_page(frame("top"))
    bottom = v.read_page(frame("bottom"), top.icons)
    offers = top.offers[:10] + bottom.offers
    windows = {}
    for dy, image in enumerate(scroll_samples(range(1, 808 - 536)), 1):
        page = v.read_page(image, top.icons)
        assert isinstance(page, v.Page), dy
        offsets = list(matching_offsets(offers, page))
        assert len(offsets) == 1, (dy, offsets)
        start = offsets[0]
        assert all(a.red == b.red for a, b in zip(offers[start:], page.offers)), dy
        windows.setdefault((start, len(page.offers)), []).append(dy)
    return [{"first": start, "count": size, "min_dy": min(values), "max_dy": max(values),
             "samples": len(values)} for (start, size), values in windows.items()]


def samples():
    from market.event_vision import quantity_parts

    top, bottom = frame("top"), frame("bottom")
    yield "tab", top[1156:1209, 215:265]
    # 购买面板的完整图标不受下方货架数量角标遮挡。只取明亮外轮廓并去除背景网点。
    coin = frame("memory")[465:541, 141:217]
    edge = np.uint8(coin.max(axis=2) > 74)
    shapes, _ = cv2.findContours(edge, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    alpha = np.zeros_like(edge)
    cv2.drawContours(alpha, [c for c in shapes if cv2.contourArea(c) > 30], -1, 255, -1)
    yield "memory_coin", np.dstack([coin, alpha])
    icons = {r["name_cn"]: r["renamed_filename"] for r in csv.DictReader(
        (OUT / "items.multilingual.filtered.csv").read_text(encoding="utf-8-sig").splitlines())}
    atlas = []
    for key, (source, x, y) in GOODS.items():
        image = top if source == "top" else bottom
        # 避开上方限购和下方叠加数量。灰掉的金酒铃仍保留颜色关系。
        atlas.append(image[y+33:y+82, x+30:x+92])
        if key in icons and key.endswith("营养自选包"):
            # 同级自选包与惊喜包共用图标，PI 复用透明原图。付款还要逐字确认完整标题。
            raw = cv2.imread(str(OUT.parent / "items" / (icons[key] + ".png")), -1)
            ref = cv2.resize(raw, (76, 76), interpolation=cv2.INTER_AREA)
            scores = cv2.matchTemplate(image[y+28:y+87, x+15:x+108], ref[17:63, 3:62, :3],
                                       cv2.TM_CCOEFF_NORMED)
            assert scores.max() > 0.89, key
    yield "offers", np.vstack(atlas)
    digits = [[] for _ in range(10)]
    for name, expected in PANELS.items():
        parts = quantity_parts(frame(name))
        assert len(parts) == len(expected), (name, len(parts))
        for (_, glyph), char in zip(parts, expected):
            if char != "/":
                digits[int(char)].append(normalize(glyph))
    # 每个数字占一列。同字重复首个样本补齐行数，不插入空白字形。
    height = max(map(len, digits))
    yield "quantity", np.hstack([np.vstack(row + [row[0]] * (height - len(row))) for row in digits])


def build(write=False):
    for stem, tile in samples():
        target = OUT / f"{stem}.png"
        if write:
            target.write_bytes(cv2.imencode(".png", tile)[1].tobytes())
        else:
            assert np.array_equal(cv2.imread(str(target), -1), tile), stem


def scores(tile, icons, size):
    from market.event_vision import correlation
    return [round(correlation(tile, cv2.resize(icon, (size, size))), 4) for icon in icons]


def verify():
    from market import event_vision as v
    from market.event import same_art, special_indices, validate
    from market.infra.page import panel_quantity_green

    assert tuple(GOODS) == v.PRODUCTS
    image = frame("top")
    top = v.read_page(image)
    bottom = v.read_page(frame("bottom"), top.icons)
    assert top.top and bottom.bottom and isinstance(v.read_page(frame("bottom")), v.SeekTop)
    assert [(o.key, o.slot, o.cost, o.units) for o in top.offers[:2]] == [
        (v.REVERSE, 1, 2800, 1), (v.FORWARD, 0, 1, 2000)]
    assert all(same_art(a.art, b.art) for a, b in zip(top.offers[10:], bottom.offers))
    merged = top.offers[:10] + bottom.offers
    validate(merged)
    assert len(merged) == 24 and list(special_indices(merged)) == [2, 3, 4, 5]
    assert sorted(o.key for o in merged[6:]) == sorted(GOODS)
    levels = edge_brightness(image, frame("bottom"))
    assert levels[v.FIRST_CARD_Y] >= 0.99 > levels[410]
    assert levels[v.LAST_CARD_Y + 161] > 0.85 > levels[1090]
    result = {"pages": {}, "panels": {}, "cross": [], "red": [], "edge_brightness": levels}
    # 活动实拍里的金酒铃已售罄。独立核对同一美术在售时和有蒙层时都能识别。
    live = cv2.imread(str(S.parent / "daily-market/market-grid-live.png"))
    result["active_bell"] = v.art_name(live[808:976, 13:135])
    assert result["active_bell"] == merged[7].key == "金酒铃" and merged[7].sold
    for item in top.offers[:2]:
        tile = v._tile(image, item.cell)
        values = scores(tile[12:95, 7:114], top.icons, 64)
        assert values[1 - item.slot] > 0.80 and values[item.slot] < 0.50
        result["cross"].append(values)
    for name in ("top", "bottom", "entered", "returned", "unhidden", "back-exchange", "back-gold"):
        img = frame(name)
        view = v.read_page(img, top.icons)
        assert view and view.balances == (57, 191959), name
        result["pages"][name] = details = []
        for item in view.offers:
            tile = v._tile(img, item.cell)
            values = scores(tile[131:166, 1:38], top.icons, 22)
            if not item.sold:
                assert values[item.slot] > 0.82 and values[1 - item.slot] < 0.50 and not item.red
            details.append((item.key, item.cell.x, item.cell.y, item.slot, item.cost, item.units, values))
    matches = {"special": (top, 2), "exchange": (top, 1), "silver": (top, 6), "essence": (top, 9),
               "gold": (bottom, 11), "memory": (bottom, 13), "tickets": (top, 8)}
    for name, expected in {**PANELS, "tickets": "1/10"}.items():
        img = frame(name)
        values = v.quantity(img)
        assert values == tuple(map(int, expected.split("/"))), (name, values)
        page, index = matches[name.split("-")[0]]
        offer = page.offers[index]
        assert v.panel_matches(img, page, offer, values[0]), name
        assert not v.panel_matches(img, page, offer, values[0] + 1)
        result["panels"][name] = {"count": values, "total": values[0] * offer.cost,
                                  "scores": scores(img[749:784, 378:542], top.icons, 24),
                                  "green": panel_quantity_green(img)}
    red = cv2.imread(str(S.parent / "essence-market-5col-a.png"))
    for x, y, expected in ((299, 436, 3000), (13, 622, 6000), (13, 808, 6000)):
        tile = red[y:y+168, x:x+122]
        assert v.price(tile) == (expected, True)
        pixels = np.count_nonzero(v.red_digits(tile[136:161, 36:116]))
        result["red"].append((x, y, expected, int(pixels)))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--sweep", action="store_true", help="逐像素复核货架短滑和上下边缘渐暗")
    args = parser.parse_args()
    build(args.write)
    if not args.write:
        print(json.dumps(sweep() if args.sweep else verify(), ensure_ascii=False, indent=2))

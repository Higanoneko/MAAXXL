"""复核市集页签、券图标、单次消耗、余额字形与碎片分差。实拍只留在 DevDocs。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))
from utils.paths import IMAGE_DIR

E = ROOT / "DevDocs/evidence"
S = E / "market-20261230"
DAILY = S / "02-daily.png"
SHARDS = S / "06-essence-list.png"
SALE = S / "03-daily-refresh.png"
SHUFFLE = S / "09-essence-refresh.png"
PANEL = S / "07-essence-panel.png"
# 无文字的菜单图标、刷新按钮与弹窗边角，避免把其它确认框当刷新框。
CROPS = {
    "daily/market_currency_essence": (SHARDS, (22, 574, 20, 20)),
    "daily/market_currency_essence_panel": (PANEL, (419, 757, 22, 22)),
    "market/anchors/shard_tab_off": (DAILY, (312, 1159, 51, 48)),
    "market/anchors/shard_tab_on": (SHARDS, (312, 1159, 51, 48)),
    "market/anchors/refresh": (DAILY, (647, 360, 42, 41)),
    "market/anchors/converted": (S / "05-essence.png", (344, 720, 31, 57)),
    "market/anchors/converted_ok": (S / "05-essence.png", (282, 839, 32, 51)),
    "market/anchors/refresh_frame": (SALE, (524, 445, 52, 65)),
    "market/anchors/refresh_cancel": (SALE, (179, 695, 39, 56)),
    "market/anchors/refresh_yes": (SALE, (504, 695, 38, 56)),
    "market/anchors/essence": (SHARDS, (562, 86, 36, 36)),
    "market/anchors/diamond": (DAILY, (562, 86, 36, 36)),
    "market/anchors/essence_shuffle": (SHUFFLE, (562, 86, 36, 36)),
    "market/anchors/sale_catalog": (SALE, (562, 86, 36, 36)),
    "market/anchors/essence_shuffle_cost": (SHUFFLE, (441, 666, 26, 29)),
    "market/anchors/sale_catalog_cost": (SALE, (441, 666, 26, 29)),
    "market/anchors/ticket_one": (SALE, (467, 666, 28, 29)),
}
# 上栏共用字体。只裁数字，不把用户信息、完整余额或头像存进资源。
FONTS = {
    DAILY: "1338", SALE: "366", SHARDS: "600294", SHUFFLE: "53",
    S / "11-work-list.png": "229084", E / "navigation-20261226/02-market.png": "957",
    E / "daily-market/market-grid-20260918.png": "1770",
    E / "daily-market/market-grid-14items-checked.png": "1442",
    E / "daily-market/market-grid-live.png": "1724",
    E / "essence-market-5col-a.png": "881",
    E / "work-market-20261226/historical-work.png": "224399",
}


def load(path):
    image = cv2.imread(str(path))
    if image is None or image.shape != (1280, 720, 3):
        raise ValueError(path)
    return image


def samples():
    from market.wallet import glyphs, normalize

    for name, (file, (x, y, w, h)) in CROPS.items():
        yield name, load(file)[y:y+h, x:x+w]
    bank = [[] for _ in range(10)]
    for file, expected in FONTS.items():
        shapes = [shape for _, _, shape in glyphs(load(file)) if shape.shape[0] >= 9]
        for d, mask in zip(expected, shapes, strict=True):
            bank[int(d)].append(normalize(mask))
    for value, entries in enumerate(bank):
        yield f"market/anchors/digit_{value}", np.vstack(entries)


def build(write=False):
    for name, data in samples():
        dest = IMAGE_DIR / (name + ".png")
        if write:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not cv2.imwrite(str(dest), data):
                raise OSError(dest)
        if not np.array_equal(cv2.imread(str(dest), -1), data):
            raise ValueError(f"素材和实拍不一致 {dest}")


def captured(index, series="20-one-shuffle"):
    file, = (S / f"{series}-frames").glob(f"{index:03d}-*.png")
    return file


def verify_wallet():
    from market.wallet import amount, balance, glyphs, recognize_digit, score, tickets

    # 审核数字取自原图。付款前列表及付款面板都必须读到同一个可用余额。
    cases = {DAILY: ("diamond", 1338), SALE: ("sale_catalog", 366), SHARDS: ("essence", 600294),
             SHUFFLE: ("essence_shuffle", 53), PANEL: ("essence", 600294)}
    for source, count in (("market-grid-20260920-live-featurematch.png", 1408),
                          ("all-selected-live-buy-20261018-before.png", 2504),
                          ("after-second-buy.png", 1754), ("zone-model-run1.png", 1698)):
        cases[E / "daily-market" / source] = ("diamond", count)
    cases[E / "essence-market-5col-a.png"] = ("essence", 881)
    cases[E / "stability-20261230/13-market-free-frames/008-DailyMarketPick.png"] = ("diamond", 462)
    for n in (10, 16, 21, 24, 30, 31, 34, 37, 38, 41, 44):
        cases[captured(n)] = ("essence", 546294 if n < 37 else 543294 if n < 44 else 537294)
    for n in (12, 18, 26):
        cases[captured(n)] = ("essence_shuffle", 50 if n < 26 else 49)
    report = []
    for file, (kind, expected) in cases.items():
        img = load(file)
        parts = []
        for _, _, mat in glyphs(img):
            if mat.shape[0] > 8:
                (err, digit), (second, _), *_ = recognize_digit(mat)
                parts.append((digit, round(err, 6), round(second - err, 6)))
        assert amount(img) == expected, file
        for alt in ("diamond", "essence", "sale_catalog", "essence_shuffle"):
            assert balance(img, alt) == (expected if alt == kind else None), (file, alt)
        for alt in ("sale_catalog", "essence_shuffle"):
            assert tickets(img, alt) == (expected if alt == kind else None), (file, alt)
        report.append(dict(path=file.relative_to(E).as_posix(), count=expected, kind=kind,
                           icon=round(score(img, kind, (556, 80, 48, 48)), 6), digits=parts))
    # 在两种窗口上分别遮住单张、加一位、换错券种、挡住余额或弹窗边角。
    invalid = {}
    for file, other, kind in [(SALE, SHUFFLE, "sale_catalog"), (SHUFFLE, SALE, "essence_shuffle")]:
        for case, (x, y, w, h) in {
            "no_count": (467, 666, 28, 29), "extra_digit": (488, 673, 4, 11),
            "wrong_fee": (441, 666, 26, 29), "wrong_header": (562, 86, 36, 36),
            "no_amount": (603, 89, 85, 28), "hide_cancel": (179, 695, 39, 56),
            "hide_confirm": (504, 695, 38, 56), "other_dialog": (524, 445, 52, 65),
        }.items():
            img = load(file)
            rect = img[y:y+h, x:x+w]
            if case.startswith("wrong"):
                rect[:] = load(other)[y:y+h, x:x+w]
            else:
                rect[:] = 255 if case == "extra_digit" else 0
            assert tickets(img, kind) is None, (kind, case)
            invalid[kind + "/" + case] = "rejected"
    # 真实样本位置误差和第二候选差值均需留余量。
    parts = [d for row in report for d in row["digits"]]
    return dict(reads=report, worst_error=max(p[1] for p in parts),
                min_margin=min(p[2] for p in parts), negatives=invalid)


def verify_shards():
    from market.fragments import fragments, match_fragment, panel_fragment
    from market.infra.layout import visible_grid

    ids = {f.name: int(f.id) for f in fragments()}
    # 从格子标题独立抄录的角色编号末两位。负数为已售罄。
    before = [-45, 2, 49, 21, -39, 32, 36, -46, -46, -25, 38, 13]
    after = [48, 38, 37, 19, 47, 19, 13, 25, 32, 46, 33, 42]
    cases = {SHARDS: [32, 47, 29, 49, 36, 35, 41, 2, 25, 42, 32, 38],
             captured(16): before, captured(30): after,
             captured(37): [-n if n == 25 else n for n in after],
             captured(44): [-n if n in (25, 46) else n for n in after]}
    results = []
    for path, expected in cases.items():
        image = load(path)
        grid = visible_grid(image)
        assert len(grid.cells) >= len(expected)
        for pos, cell in enumerate(grid.cells):
            number = expected[pos] if pos < len(expected) else 0
            match = match_fragment(image, grid, cell, sold_out=number < 0)
            assert ids.get(match.name) == (10400 + abs(number) if number else None), (path, pos, match)
            if number < 0:
                assert not match_fragment(image, grid, cell).name
            results.append(dict(path=path.name, slot=pos + 1, id=ids.get(match.name), sold=number < 0,
                                score=round(match.score, 5), margin=round(match.score - match.runner_up, 5)))
    for path, ident in ((PANEL, 10447), (captured(31), 10425), (captured(38), 10446)):
        match = panel_fragment(load(path))
        assert ids.get(match.name) == ident
        results.append(dict(path=path.name, id=ident, slot="panel", score=round(match.score, 5),
                            margin=round(match.score - match.runner_up, 5)))
    return results


def verify_work_prices():
    """对比完整价格框与左图标、右边线之外的数字区域。只在离线控制器运行。"""
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from tools.device import DEFAULT_RESOURCE, _run_reco, load_bundle
    from tools.probe_pipeline import OfflineController
    from market.infra.layout import visible_grid
    from market.infra.text import Token
    from market.items import cell_regions, price_number_min_x, read_price
    from market.work import offers

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    ctrl, tasker = OfflineController(), Tasker()
    resource = load_bundle(DEFAULT_RESOURCE)
    ctrl.frame = load(DAILY)
    assert ctrl.post_connection().wait().succeeded and tasker.bind(resource, ctrl)
    table = list(offers())
    report = []
    for path, first in [(S / "11-work-list.png", 0), (S / "12-work-bottom.png", 5),
                        (E / "assistant-20261226/63-work-bottom.png", 5)]:
        img = ctrl.frame = load(path)
        layout = visible_grid(img)
        for j, cell in enumerate(layout.cells[:len(table) - first]):
            name, expected = table[j + first]
            x, y, w, h = cell_regions(img, layout, cell)[1]
            row = {"image": path.name, "item": name, "price": expected}
            for desc, roi in [("original", (x, y, w, h)), ("trimmed", (x, y, w - 4, h))]:
                hit = _run_reco(tasker, "OCR", dict(roi=roi, expected=[".+"], threshold=0.70), img)
                words = [Token(x.text, tuple(x.box)) for x in hit.filtered_results] if hit else []
                actual = read_price(words, price_box=roi, price_min_x=price_number_min_x(roi, cell))
                row[desc] = {"box": list(roi), "words": [t.text for t in words], "amount": actual}
            report.append(row)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="重新导出图标和字形")
    parser.add_argument("--prices", action="store_true", help="另用本机 Maa OCR 复核打工代币价格")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.out is not None and args.out.exists():
        parser.error("不能覆盖之前的量取结果")
    build(args.write)
    report = {"wallet": verify_wallet(), "fragments": verify_shards()}
    if args.prices:
        report["work_prices"] = verify_work_prices()
    if args.out is not None:
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    hits = [p for p in report["fragments"] if p["id"]]
    print(f"金额 {len(report['wallet']['reads'])}，拒绝 {len(report['wallet']['negatives'])}，"
          f"碎片 {len(hits)}，最低匹配 {min(x['score'] for x in hits):.4f}，"
          f"最小分差 {min(x['margin'] for x in hits):.4f}")


if __name__ == "__main__":
    main()

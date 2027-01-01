"""用同一批本地图片比较市集全尺寸识别和单尺寸初筛，保留拒识及相近候选。"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
import time
from pathlib import Path

from tools.measure.market_cycles import E, S, captured, load
from market.art import ART_MARGIN, ART_SIZES, ART_THRESHOLD, art_templates, match_cell_art
from market.infra.art import rank_templates
from market.infra.layout import visible_grid


def cases():
    for name in ("11-work-list", "12-work-bottom", "02-daily"):
        yield S / (name + ".png")
    for i in (8, 10):
        yield captured(i, "23-work-fast")
    for name in ("assistant-20261226/62-work-top", "assistant-20261226/63-work-bottom",
                 "navigation-20261226/31-free-sold", "gacha-skip-20261229/11-market",
                 "gacha-skip-20261229/12-market-bottom", "work-market-20261226/historical-work"):
        yield E / (name + ".png")


def regression_cases():
    yield from cases()
    for name in ("market-grid-live", "market-grid-14items-checked", "market-grid-template-live-20261018",
                 "market-grid-training", "market-grid-new-items", "ticket-live-buy-20261018-before"):
        yield E / "daily-market" / (name + ".png")
    yield E / "navigation-20261226/02-market.png"
    yield from sorted((E / "languages-20261227").glob("*-market.png"))


def measure(file: Path, size: int, *, verify=False):
    image = load(file)
    layout = visible_grid(image)
    scale = round(layout.card_scale, 3)
    variants = [(name, [icons[ART_SIZES.index(size)]]) for name, icons in art_templates(scale)]
    for k, cell in enumerate(layout.cells):
        x, y, w = cell.x, cell.y, cell.w
        end = layout.row_price_top(cell.row) - round(35 * scale)
        tile = image[max(0, y):end, max(0, x):x+w]
        start = time.perf_counter()
        trial = rank_templates(tile, variants)
        after = time.perf_counter()
        full = rank_templates(tile, art_templates(scale))
        name = full.name if full.score >= ART_THRESHOLD and full.score - full.runner_up >= ART_MARGIN else ""
        done = time.perf_counter()
        check = {}
        if verify:
            actual = match_cell_art(image, layout, cell)
            left, top, width, height = full.box if name else (0, 0, 0, 0)
            expected_box = (max(0, x) + left, max(0, y) + top, width, height)
            if (actual.name, actual.box) != (name, expected_box):
                raise AssertionError((file, k+1, name, expected_box, actual))
            check = dict(verified=True, pitch=layout.col_pitch, name=actual.name, box=actual.box)
        yield dict(image=file.name, slot=k+1, full=name, score=round(full.score, 5), **check,
                   margin=round(full.score - full.runner_up, 5), duration=round(done-after, 5),
                   single=trial.name, single_score=round(trial.score, 5), single_box=trial.box,
                   single_margin=round(trial.score - trial.runner_up, 5), cost=round(after-start, 5))


def check_prices():
    """同一帧和同一 OCR 参数，逐次比较全图调用与运行代码裁图后的文字、顺序及屏幕坐标。"""
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from market.daily import make_ocr
    from market.items import DEFAULT_THRESHOLD, OCR_EXPECTED, cell_regions, price_text_box
    from tools.device import DEFAULT_RESOURCE, _run_reco, load_bundle
    from tools.measure.market_cycles import SHARDS
    from tools.measure.startup import bind

    class Compare:
        def run_recognition_direct(self, kind, spec, crop):
            x, y, w, h = roi
            params = asdict(spec)
            assert tuple(params["roi"]) == (0, 0, w, h)
            start = time.perf_counter()
            full = _run_reco(tasker, kind, dict(params, roi=roi), image)
            middle = time.perf_counter()
            actual = _run_reco(tasker, kind, params, crop)
            done = time.perf_counter()

            def tokens(result, dx, dy):
                if not result or not result.hit:
                    return []
                return [(t.text, int(t.box[0]) + dx, int(t.box[1]) + dy, *map(int, t.box[2:]))
                        for t in result.filtered_results]

            expected, observed = tokens(full, 0, 0), tokens(actual, x, y)
            if expected != observed:
                raise AssertionError((file, slot, roi, expected, observed))
            calls.append(dict(model=spec.model, full_bytes=image.nbytes, crop_bytes=crop.nbytes, tokens=observed,
                              full_ms=round((middle - start) * 1000, 2), crop_ms=round((done - middle) * 1000, 2)))
            return actual

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    files = (*regression_cases(), SHARDS)
    controller, tasker = bind(load_bundle(DEFAULT_RESOURCE), [load(files[0])])
    for file in files:
        image = load(file)
        layout = visible_grid(image)
        work = "work" in file.name.lower()
        ocr = make_ocr(Compare(), image)
        for slot, cell in enumerate(layout.cells, 1):
            name = match_cell_art(image, layout, cell).name if work else ""
            roi = price_text_box(cell_regions(image, layout, cell)[1], name, work=work)
            calls = []
            result = ocr(roi, OCR_EXPECTED, DEFAULT_THRESHOLD)
            assert calls
            yield dict(image=file.name, slot=slot, roi=roi, calls=calls, tokens=[asdict(t) for t in result],
                       verified=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--size", type=int, default=76, choices=ART_SIZES)
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument("--prices", action="store_true", help="核对价格 OCR 的整图与局部调用")
    checks.add_argument("--verify", action="store_true", help="在扩展样本中比较运行时与全量匹配的商品名及点击框")
    args = parser.parse_args()
    with args.out.open("x", encoding="utf8") as dest:
        if args.prices:
            for row in check_prices():
                print(json.dumps(row, ensure_ascii=False), file=dest, flush=True)
            return
        for file in regression_cases() if args.verify else cases():
            for row in measure(file, args.size, verify=args.verify):
                print(json.dumps(row, ensure_ascii=False), file=dest, flush=True)
            print(file.name, flush=True)


if __name__ == "__main__":
    main()

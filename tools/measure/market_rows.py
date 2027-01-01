"""对比原格、同排、排列成小图的 OCR。只测量，不能发起购买。"""
from __future__ import annotations

from dataclasses import asdict
from itertools import groupby
import json
from time import perf_counter

from maa.define import LoggingLevelEnum
from maa.tasker import Tasker
import numpy as np

from tools.measure.market_speed import load, match_cell_art, regression_cases, visible_grid
from tools.device import DEFAULT_RESOURCE, _run_reco, load_bundle
from tools.measure.startup import bind
from market.infra.badge import find_badges
from market.infra.text import Token
from market.items import DEFAULT_THRESHOLD, OCR_EXPECTED, cell_regions, price_number_min_x, read_price
from market.ocr import read_tokens


def compact(image, boxes, columns):
    """价格框保持原始尺寸，间隔取最高一格的一半。合成图用于离线比较。"""
    gap = max(h for _, _, _, h in boxes) // 2
    dx = max(w for _, _, w, _ in boxes) + gap
    dy = max(h for _, _, _, h in boxes) + gap
    rows = (len(boxes) + columns - 1) // columns
    out = np.zeros((rows * dy + gap, columns * dx + gap, 3), dtype=image.dtype)
    tiles = []
    for i, (x, y, w, h) in enumerate(boxes):
        left, top = (i % columns) * dx + gap, (i // columns) * dy + gap
        out[top:top+h, left:left+w] = image[y:y+h, x:x+w]
        tiles.append((left, top, w, h))
    return out, tiles


def scan(ocr, image, boxes, columns):
    if columns:
        image, tiles = compact(image, boxes, columns)
        roi = (0, 0, image.shape[1], image.shape[0])
    else:
        x, y = min(b[0] for b in boxes), min(b[1] for b in boxes)
        roi = (x, y, max(a+w for a, b, w, h in boxes) - x, max(b+h for a, b, w, h in boxes) - y)
        tiles = boxes
    tokens = read_tokens(ocr, image, roi, OCR_EXPECTED, DEFAULT_THRESHOLD)
    for (x, y, w, h), (a, b, _, _) in zip(tiles, boxes, strict=True):
        found = []
        for token in tokens:
            tx, ty, tw, th = token.box
            if x <= tx and tx+tw <= x+w and y <= ty and ty+th <= y+h:
                found.append(Token(token.text, (tx - x + a, ty - y + b, tw, th)))
        yield found


def measure(ocr, file, image, layout, rules):
    from market.daily import DEFAULT_BADGE_ROI, badge_templates, make_ocr

    boxes = [cell_regions(image, layout, cell)[1] for cell in layout.cells]
    groups = [list(g) for _, g in groupby(range(len(boxes)), key=lambda i: layout.cells[i].row)]
    badges = find_badges(image, layout, badge_templates(), DEFAULT_BADGE_ROI)
    excluded = set(rules.discount_names) | set(rules.coin_names)
    eligible = set()
    for i, cell in enumerate(layout.cells):
        if i not in badges:
            name = match_cell_art(image, layout, cell).name
            if name in rules.pool and name not in excluded:
                eligible.add(i)
    read = make_ocr(ocr, image)
    old, durations = [], []

    def price(i, tokens):
        box = boxes[i]
        return read_price(tokens, price_box=box, price_min_x=price_number_min_x(box, layout.cells[i]))

    for i, box in enumerate(boxes):
        start = perf_counter()
        old.append(price(i, read(box, OCR_EXPECTED, DEFAULT_THRESHOLD)))
        durations.append(perf_counter() - start)
    for columns in (0, 1, 3, 5):
        start = perf_counter()
        if not columns:
            result = [v for g in groups for v in scan(ocr, image, [boxes[i] for i in g], 0)]
        else:
            result = list(scan(ocr, image, boxes, columns))
        elapsed = perf_counter() - start
        fast, mismatches = [], []
        for i, (tokens, expected) in enumerate(zip(result, old, strict=True)):
            value = price(i, tokens)
            if not value or len(tokens) != 1:
                continue
            fast.append(i)
            if value != expected:
                mismatches.append([i+1, expected, value])
        yield dict(file=file.name, columns=columns, slots=len(boxes), fast=len(fast), mismatch=mismatches,
                   unselected=len(eligible.intersection(fast)),
                   unselected_ms=round(sum(durations[i] for i in eligible.intersection(fast)) * 1000, 2),
                   old_ms=round(sum(durations) * 1000, 2), combined_ms=round(elapsed * 1000, 2),
                   fallback_ms=round(sum(v for i, v in enumerate(durations) if i not in fast) * 1000, 2))


def main():
    from market.rules import rules_from_attach
    from utils.params import as_bool

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    sources = [p for p in regression_cases() if "work" not in str(p).lower()]
    resource = load_bundle(DEFAULT_RESOURCE)
    controller, tasker = bind(resource, [load(sources[0])])
    rules = rules_from_attach(resource.get_node_data("DailyMarketConfig")["attach"], as_bool=as_bool)

    class Local:
        def run_recognition_direct(self, kind, spec, crop):
            return _run_reco(tasker, kind, asdict(spec), crop)

    for file in sources:
        image = load(file)
        for row in measure(Local(), file, image, visible_grid(image), rules):
            print(json.dumps(row, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

"""在归档截图逐格量取透明商品素材的缩放模板匹配分数。"""
from __future__ import annotations

import argparse
import json
import sys
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))
from market.infra.layout import detect_layout
from market.art import template_by_name

cv2.setNumThreads(1)


@lru_cache(maxsize=64)
def raw_template(stem):
    return cv2.imread(str(ROOT / "assets/resource/base/image/market/items" / f"{stem}.png"), -1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("images", nargs="+")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    records = []
    for filename in args.images:
        screen = cv2.imread(filename)
        layout = detect_layout(screen)
        cells = []
        for cell in layout.cells:
            # 商品名文字在价格条上方 33px；只搜索美术区，排除名称与价格。
            top = layout.row_price_top(cell.row)
            crop = screen[cell.y:max(cell.y + 1, top - 35), cell.x:cell.x + cell.w]
            scores = []
            for name, stem in template_by_name().items():
                raw = raw_template(stem)
                best = (-1., 0)
                for size in range(72, 83, 2):
                    size = round(size * layout.card_scale)
                    template = cv2.resize(raw, (size, size), interpolation=cv2.INTER_AREA)
                    yy, xx = np.where(template[:, :, 3] > 240)
                    template = template[yy.min():yy.max()+1, xx.min():xx.max()+1]
                    if template.shape[0] > crop.shape[0] or template.shape[1] > crop.shape[1]:
                        continue
                    mask = (template[:, :, 3] > 240).astype(np.uint8) * 255
                    result = cv2.matchTemplate(crop, template[:, :, :3], cv2.TM_SQDIFF_NORMED, mask=mask)
                    score = 1 - float(np.nanmin(result))
                    if score > best[0]:
                        best = (score, size)
                scores.append((name, *best))
            scores.sort(key=lambda value: value[1], reverse=True)
            cells.append({"row": cell.row, "col": cell.col, "best": scores[:3]})
        records.append({"image": filename, "cells": cells})
    encoded = json.dumps(records, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded)


if __name__ == "__main__":
    main()

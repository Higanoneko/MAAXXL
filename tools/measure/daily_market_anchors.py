"""从存档原帧复核市集入口、页面与选中页签。--write 仅导出模板。"""

import argparse
import sys
from pathlib import Path

import cv2

from tools.paths import EVIDENCE, ROOT

OUTPUT = ROOT / "assets/resource/base/image/daily"
HOME = EVIDENCE / "navigation-20261226/01-start.png"
MARKET = EVIDENCE / "daily-market/ticket-live-buy-20261018-before.png"
FREE = HOME.parent / "03-free-panel.png"
GRID = HOME.parent / "02-market.png"
WORK = EVIDENCE / "work-market-20261226/historical-work.png"

# 只取图案，避开页签文字、活动红点和余额。局部搜索区留出边距。
# 每行是文件名、原始截图、裁剪框和搜索区，均为基线 x,y,w,h。
ANCHORS = (
    ("market_entry.png", HOME, (88, 973, 40, 36), (66, 950, 90, 80)),
    ("market_bag.png", MARKET, (8, 53, 62, 56), (0, 35, 90, 95)),
    ("market_daily_tab.png", MARKET, (113, 1160, 54, 43), (80, 1130, 130, 100)),
    ("market_free_price.png", FREE, (439, 754, 47, 27), (437, 752, 51, 31)),
    ("market_currency_diamond.png", GRID, (23, 574, 20, 20), (18, 572, 36, 25)),
    ("market_currency_coin.png", GRID, (308, 946, 20, 20), (302, 944, 36, 25)),
    ("market_currency_work.png", WORK, (23, 574, 20, 20), (18, 572, 36, 25)),
    ("work_tab_off.png", GRID, (504, 1158, 54, 46), (483, 1146, 100, 65)),
    ("work_tab_on.png", WORK, (504, 1158, 54, 46), (483, 1146, 100, 65)),
    ("work_balance.png", WORK, (561, 86, 38, 37), (545, 70, 72, 70)),
    ("market_quantity_active.png", WORK.parent / "historical-work-1of5.png",
     (514, 693, 88, 39), (497, 672, 125, 82)),
)


def crop(image, rect):
    x, y, w, h = rect
    return image[y : y + h, x : x + w]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="按原始像素导出模板")
    parser.add_argument("--art", action="store_true", help="复核第 13 格商品加入 77px 模板前后的分数")
    parser.add_argument("images", nargs="*", type=Path)
    args = parser.parse_args()
    templates = []
    for name, source, box, roi in ANCHORS:
        template = crop(cv2.imread(str(source)), box)
        if args.write and not cv2.imwrite(str(OUTPUT / name), template):
            raise OSError(OUTPUT / name)
        templates.append((template, roi))
    images = args.images or [
        *sorted(HOME.parent.glob("*.png")),
        *sorted(EVIDENCE.glob("*.png")),
        *sorted(MARKET.parent.glob("*.png")),
        *sorted(WORK.parent.glob("*.png")),
    ]
    print("entry   bag     tab     free    diamond coin    work    inactive active  balance plus    image")
    for path in images:
        image = cv2.imread(str(path))
        if image is None:
            raise ValueError(f"无法读取 {path}")
        if image.shape[:2] != (1280, 720):
            print(f"跳过非基线 {path.name} {image.shape[:2]}")
            continue
        scores = [
            1 - cv2.matchTemplate(crop(image, roi), template, cv2.TM_SQDIFF_NORMED).min()
            for template, roi in templates
        ]
        print(*(f"{score:.4f}" for score in scores), path.name, sep="  ")
    if args.art:
        measure_nutrition_pack()


def measure_nutrition_pack():
    sys.path.insert(0, str(ROOT / "agent"))
    from market.art import ART_SIZES, art_templates
    from market.infra.art import rank_templates
    from market.infra.layout import detect_layout

    image = cv2.imread(str(HOME.parent / "02-market.png"))
    layout = detect_layout(image)
    cell = layout.cells[12]
    scale = round(layout.card_scale, 3)
    area = image[cell.y:layout.row_price_top(cell.row) - round(35 * layout.card_scale), cell.x:cell.x + cell.w]
    all_sizes = sorted({round(size * scale) for size in ART_SIZES})
    for sizes in (tuple(range(72, 83, 2)), ART_SIZES):
        allowed = {round(size * scale) for size in sizes}
        templates = [
            (key, [v for size, v in zip(all_sizes, variants) if size in allowed])
            for key, variants in art_templates(scale)
        ]
        best = rank_templates(area, templates)
        print(sizes, best.name, best.score, best.runner_up, "margin", best.score - best.runner_up)


if __name__ == "__main__":
    main()

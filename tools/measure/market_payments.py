"""用存档截图量取两类市集的币种分数、金额与数量。只用内存控制器。"""

import argparse
import json
from pathlib import Path
import sys

import jsonc

from tools.paths import EVIDENCE as EVIDENCE_DIR, ROOT

sys.path.insert(0, str(ROOT / "agent"))

from maa.define import LoggingLevelEnum
from maa.tasker import Tasker
from tools.device import DEFAULT_RESOURCE, _run_reco, load_bundle
from tools.measure.local import measure
from tools.probe_pipeline import OfflineController, read_frame
from market.currency import PANEL_PRICE, candidates, panel_currency
from market.infra.layout import detect_layout
from market.items import cell_regions
from market.payment import QUANTITY_ROI, light_digit_pixels


def score_text(scores):
    return " ".join(f"{hit.name}={hit.score:.4f}" for hit in scores)


def ocr(tasker, image, roi):
    detail = _run_reco(tasker, "OCR", dict(roi=roi, expected=[".+"], threshold=0.3), image)
    return [(word.text, round(word.score, 4)) for word in detail.filtered_results]


def button_samples():
    """按钮的观测值和零价动作分开记录。对照帧只在内存中修改。"""
    evidence = EVIDENCE_DIR
    image = read_frame(evidence / "refresh-20261227/02-morning-frames/05-DailyMarket/012-DailyMarketBuyFreeClick.png")
    yield "free", image
    yield "free_archive", read_frame(evidence / "navigation-20261226/03-free-panel.png")
    yield "paid", read_frame(evidence / "daily-market/panel-quantity-5of5.png")
    yield "list", read_frame(evidence / "daily-market/panel-quantity-1of5.png")
    # 中央两字 x=439..480，y=800..819。换成同一按钮中不含字的背景列。
    masked = image.copy()
    masked[795:824, 418:502] = image[795:824, 415:416]
    yield "no_caption", masked
    for name, roi in {
        "no_price": (437, 752, 51, 31),
        "no_left": (370, 774, 56, 74),
        "no_right": (495, 774, 56, 74),
        "no_fill": (415, 786, 92, 46),
    }.items():
        x, y, w, h = roi
        masked = image.copy()
        masked[y:y+h, x:x+w] = 0
        yield name, masked


def button_report(resource, controller, tasker):
    metrics = ("DailyMarketBuyLeft", "DailyMarketBuyRight", "DailyMarketBuyFill", "DailyMarketFreePrice")
    source = ROOT / "assets/resource/base/pipeline/market/daily.json"
    data = jsonc.loads(source.read_text(encoding="utf-8"))
    nodes = {name: data[name] for name in metrics}
    report = {}
    for name, image in button_samples():
        controller.frame = image
        row = measure(image, nodes)
        for node in ("DailyMarketBuyButton", "DailyMarketZeroText", "DailyMarketBuyFreeClick"):
            reco = resource.get_node_data(node)["recognition"]
            result = _run_reco(tasker, reco["type"], reco["param"], image)
            row[node] = result.hit
            if node == "DailyMarketBuyFreeClick" and result.hit:
                row["target"] = list(result.box)
        report[name] = row
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--buttons", action="store_true", help="按实拍、遮字、缺边、收费和列表帧复核免费按钮")
    parser.add_argument("images", type=Path, nargs="*")
    args = parser.parse_args()
    evidence = EVIDENCE_DIR
    images = args.images or [
        evidence / "navigation-20261226/02-market.png",
        evidence / "navigation-20261226/03-free-panel.png",
        evidence / "daily-market/panel-quantity-5of5.png",
        *sorted((evidence / "work-market-20261226").glob("*.png")),
    ]
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    controller, tasker = OfflineController(), Tasker()
    controller.frame = read_frame(images[0])
    if not controller.post_connection().wait().succeeded or not tasker.bind(resource, controller):
        raise RuntimeError("离线控制器绑定失败")
    if args.buttons:
        print(json.dumps(button_report(resource, controller, tasker), ensure_ascii=False, indent=2))
        return
    dialog = resource.get_node_data("MarketPurchaseDialog")["recognition"]
    for path in images:
        controller.frame = image = read_frame(path)
        print(path.name)
        icon = panel_currency(image)
        if _run_reco(tasker, dialog["type"], dialog["param"], image).hit:
            print(score_text(candidates(image, PANEL_PRICE, 22)))
            if not icon:
                print("无法确认面板币种")
                continue
            x, y, w, h = PANEL_PRICE
            start = icon.right + 1
            area = (start, y, x + w - start, h)
            print("数量", ocr(tasker, image, QUANTITY_ROI), "金额", area, ocr(tasker, image, area),
                  "浅色像素", light_digit_pixels(image, area))
            continue
        if path.name == "02-market.png":
            for x in (333, 476, 620):
                area = (x, 945, 78, 23)
                print("价格对照", area, "浅色像素", light_digit_pixels(image, area))
        layout = detect_layout(image)
        for cell in layout.cells:
            _, y, _, h = cell_regions(image, layout, cell)[1]
            roi = (cell.x, y, round(cell.w / 4), h)
            print(roi, score_text(candidates(image, roi, round(20 * layout.card_scale))))


if __name__ == "__main__":
    main()

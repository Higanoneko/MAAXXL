#!/usr/bin/env python3
"""逐格识别 ROI 的标定：一格里到底有哪些文本、落在格内什么位置。

用户定稿的识别顺序是「**先在商品区定出商品框，再逐商品框识别详细信息**」。因此需要知道
两件事，而它们都只能实机量：

1. 把 OCR 的 ROI 收到单格时，商品名 / 价格 / 已售完 / 限购分别落在格内哪个位置；
2. 哪种 ROI 形状读得最干净——整格（含商品美术）/ 完整框（上延 36px，含徽标）/
   文本带（只有名字与价格）/ 价格区（只有价格）。

    .venv\\Scripts\\python.exe -m tools.measure.cell_rois --address 127.0.0.1:16384
    .venv\\Scripts\\python.exe -m tools.measure.cell_rois --fixture tests/fixtures/...json

`--fixture` 把这一帧的**逐格 OCR 原始结果**存下来，测试就能脱离设备跑（与
`-m tools.capture.fixture` 同一个思路：截图与 OCR 取自同一帧，两者必然对应）。

**必须在同一帧上比较四种 ROI**，所以脚本先截图、再对这张图逐格跑；`--image` 复核一张已归档
截图需要把图喂进框架的识别接口，maafw-cli 做不到，这里用 `post_recognition(..., image)`
的 Python 绑定实现。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tools.paths import ROOT
sys.path.insert(0, str(ROOT / "agent"))

from tools.device import capture, make_tasker, save_image  # noqa: E402

from market.infra.layout import COMPLETE_FRAME_UP, detect_layout  # noqa: E402
from market.infra.price import is_free_price, price_region  # noqa: E402
from market.infra.text import SOLDOUT_MARK  # noqa: E402
from market.items import TEXT_BAND_ABOVE, cell_text_roi  # noqa: E402

THRESHOLD = 0.3


def ocr(tasker, image, roi):
    from maa.pipeline import JOCR

    job = tasker.post_recognition(
        "OCR", JOCR(expected=[".+"], roi=[int(v) for v in roi], threshold=THRESHOLD), image
    )
    detail = job.wait().get()
    if detail is None or not detail.nodes:
        return []
    reco = tasker.get_recognition_detail(detail.nodes[0].recognition.reco_id)
    if reco is None or not reco.hit:
        return []
    out = []
    for result in reco.filtered_results:
        box = getattr(result, "box", None)
        text = getattr(result, "text", None)
        if text and box is not None:
            out.append((str(text), tuple(int(v) for v in box)))
    return out


def classify(text: str) -> str:
    if SOLDOUT_MARK.search(text):
        return "已售完"
    if "购" in text or "/" in text:
        return "限购"
    if is_free_price(text) or any(ch.isdigit() for ch in text):
        return "价格"
    return "名字"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--address", default=None)
    parser.add_argument("--device", default="XXL")
    parser.add_argument("--fixture", default=None, help="把逐格 OCR 结果写成 JSON 固件")
    parser.add_argument("--save", default=None, help="把这一帧存成证据图")
    args = parser.parse_args()

    _controller, tasker, address, _names = make_tasker(
        args.address, ROOT / "assets" / "resource" / "base", args.device
    )
    image = capture(_controller)
    print(f"设备 {address}；画面 {image.shape[1]}x{image.shape[0]}")
    if args.save:
        save_image(image, Path(args.save))

    layout = detect_layout(image)
    print(f"\n[1] {layout.summary()}")
    if not layout.cells:
        return 1

    offsets: dict[str, list[tuple[int, int]]] = {}
    fixture = {"cells": [], "threshold": THRESHOLD}
    print("\n[2] 逐格 token（偏移 = 相对该格左上角）")
    for index, cell in enumerate(layout.cells):
        price_top = layout.row_price_top(cell.row)
        anchor = price_top if price_top is not None else cell.y
        band = cell_text_roi(image, layout, cell)
        variants = {
            "整格": (cell.x, cell.y, cell.w, cell.h),
            "完整框": (cell.x, max(0, cell.y - COMPLETE_FRAME_UP), cell.w, cell.h + COMPLETE_FRAME_UP),
            "文本带": band,
            "价格区": price_region(image, cell, price_top=price_top),
        }
        print(
            f"\n  #{index + 1:<3} 格 ({cell.x},{cell.y},{cell.w},{cell.h}) row={cell.row} "
            f"price_top={price_top} 文本带上界=价格框上沿-{TEXT_BAND_ABOVE}"
        )
        entry = {
            "index": index + 1,
            "cell": [cell.x, cell.y, cell.w, cell.h],
            "row": cell.row,
            "col": cell.col,
            "price_top": price_top,
            "rois": {name: list(roi) for name, roi in variants.items()},
            "tokens": {},
        }
        for label, roi in variants.items():
            tokens = ocr(tasker, image, roi)
            entry["tokens"][label] = [[text, list(box)] for text, box in tokens]
            shown = "；".join(f"{text}@{box}" for text, box in tokens) or "（空）"
            print(f"      {label:<5} roi={tuple(int(v) for v in roi)} → {len(tokens)} 条：{shown}")
            if label in ("整格", "文本带"):
                for text, box in tokens:
                    offsets.setdefault(classify(text), []).append((box[1] - cell.y, box[0] - cell.x))
        fixture["cells"].append(entry)

    print("\n[3] 偏移汇总（dy, dx；只用「整格」与「文本带」两种 ROI 的并集）")
    for kind, values in sorted(offsets.items()):
        ys = sorted(v[0] for v in values)
        xs = sorted(v[1] for v in values)
        print(
            f"    {kind:<5} n={len(values):<3} dy 中位 {ys[len(ys) // 2]:>4} 范围 {ys[0]}..{ys[-1]}"
            f"   dx 中位 {xs[len(xs) // 2]:>4} 范围 {xs[0]}..{xs[-1]}"
        )

    if args.fixture:
        out = Path(args.fixture)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(fixture, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
        try:
            shown = out.resolve().relative_to(ROOT)
        except ValueError:
            shown = out
        print(f"\n固件已写出：{shown}（{len(fixture['cells'])} 格）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

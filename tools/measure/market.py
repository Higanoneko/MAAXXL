#!/usr/bin/env python3
"""市集几何与颜色的量取工具（开发期，不连设备）。

根据市集实拍复算 `agent/market/infra/` 的识别参数，修改前后使用相同素材核对。

    uv run python -m tools.measure.market grid          # 商品格：偏移、图标质心、限购解析
    uv run python -m tools.measure.market pass          # 商务护照加成、折扣首位与金币尾行
    uv run python -m tools.measure.market tokens        # 打印 OCR 固件的 token（供 tests/fixtures 更新）
    uv run python -m tools.measure.market panel         # 购买面板：数量条、最大键、面板底的像素数
    uv run python -m tools.measure.market checkbox      # 「隐藏已售完商品」复选框的绿色像素

截图来自本机 daily-market 和 gacha-skip-20261229 证据目录。
"""

from __future__ import annotations

import argparse
import json
import sys

import numpy as np
from PIL import Image

from tools.paths import EVIDENCE as EVIDENCE_DIR, ROOT

sys.path.insert(0, str(ROOT / "agent"))

from market.infra.badge import discount_digits, find_badges, load_badge_templates  # noqa: E402
from market.infra.click import cell_center_from_name, refine_by_icon  # noqa: E402
from market.infra.layout import detect_layout, has_unread_row, trailing_border_width, visible_grid  # noqa: E402
from market.infra.text import Token  # noqa: E402
from market.items import read_items  # noqa: E402

EVIDENCE = EVIDENCE_DIR / "daily-market"
GRID_IMAGE = EVIDENCE / "market-grid-20260918.png"
FIXTURE = ROOT / "tests" / "fixtures" / "market-grid-ocr.json"
IMAGE_DIR = ROOT / "assets" / "resource" / "base" / "image"

# 商品名 OCR 框（720 基准），来自对 GRID_IMAGE 的一次全量 OCR。
NAME_BOXES = [
    ("特卖型录 r1c1", (39, 541, 65, 19)),
    ("能量大满罐 r1c2", (176, 541, 79, 19)),
    ("速通票 r1c3", (333, 540, 48, 21)),
    ("培欲房卡 r1c4", (469, 541, 68, 21)),
    ("特卖型录 r1c5", (612, 541, 65, 20)),
    ("银酒铃 r2c1", (47, 726, 50, 20)),
    ("金酒铃 r2c2", (190, 726, 50, 20)),
    ("观光工坊入场券 r2c3", (301, 724, 113, 25)),
    ("能量饮料 r2c4", (468, 725, 66, 23)),
    ("征才广告 r2c5", (612, 726, 64, 20)),
    ("培欲房卡 r3c1", (41, 912, 64, 20)),
    ("速通票 r3c2", (190, 912, 50, 18)),
    ("征才广告 r3c3", (326, 912, 64, 20)),
    ("入门营养惊喜包 r3c4", (447, 913, 110, 19)),
    ("初级营养惊喜包 r3c5", (590, 913, 110, 19)),
]

# (说明, 图, ROI, RGB 下界, RGB 上界)
COLOR_PROBES = [
    ("数量条 1/5（灰）", "DevDocs/evidence/daily-market/panel-quantity-1of5.png", (200, 700, 320, 20), (0, 200, 120), (90, 255, 200)),
    ("数量条 5/5（绿）", "DevDocs/evidence/daily-market/panel-quantity-5of5.png", (200, 700, 320, 20), (0, 200, 120), (90, 255, 200)),
    ("一键最大键 1/5（可点，米白）", "DevDocs/evidence/daily-market/panel-quantity-1of5.png", (556, 693, 40, 40), (100, 97, 95), (160, 155, 152)),
    ("一键最大键 5/5（到上限，灰）", "DevDocs/evidence/daily-market/panel-quantity-5of5.png", (556, 693, 40, 40), (100, 97, 95), (160, 155, 152)),
    ("复选框 勾选态", "DevDocs/evidence/daily-market/checkbox-checked.png", (40, 302, 36, 36), (0, 200, 120), (90, 255, 200)),
    ("复选框 未勾选", "DevDocs/evidence/daily-market/checkbox-unchecked.png", (40, 302, 36, 36), (0, 200, 120), (90, 255, 200)),
    ("商品网格 无面板（对照）", "DevDocs/evidence/daily-market/checkbox-unchecked.png", (200, 700, 320, 20), (0, 200, 120), (90, 255, 200)),
]


def load(relative: str) -> np.ndarray | None:
    """读一张证据图（**RGB**；要用 `market.items` 的地方自己转 BGR，见 cmd_tokens）。"""
    path = ROOT / relative
    if not path.is_file():
        return None
    return np.array(Image.open(path).convert("RGB"))


def load_pool() -> list[str]:
    """商品池**从 Pipeline 读**，不在这里抄一份。

    抄一份就会漂：早期这里少写了「困难模式入场券」与「健身中心入场券」，于是那两件商品
    在这张工具里被静默判成「池外」、显示成商品美术上的杂字——而识别本身是对的。
    """
    pipeline = json.loads(
        (ROOT / "assets" / "resource" / "base" / "pipeline" / "market" / "daily.json").read_text(
            encoding="utf-8"
        )
    )
    return list(pipeline["DailyMarketConfig"]["attach"]["pool"])


def pass_samples():
    """首屏与滑动后实拍共用生产判据。这里只量取几何、折扣与币种，价格用原生回放。"""
    templates = load_badge_templates(IMAGE_DIR)
    directory = EVIDENCE_DIR / "gacha-skip-20261229"
    for path in (EVIDENCE / "market-grid-live.png", *sorted(directory.glob("1[123]-*.png"))):
        frame = load(path)[:, :, ::-1].copy()
        layout = visible_grid(frame)
        badges = find_badges(frame, layout, templates, (0, 410, 720, 716))
        digits = {i+1: {key: round(value, 5) for key, value in discount_digits(frame, templates, box).items()}
                  for i, (label, _, box) in sorted(badges.items()) if label.startswith("discount:")}
        items = read_items(frame, layout, ocr=lambda *_: [], pool=load_pool(),
                           templates=templates, badge_roi=(0, 410, 720, 716))
        yield {"image": path.name, "prices_y": layout.price_tops, "digits": digits,
               "tail_border": trailing_border_width(frame, layout), "unread": has_unread_row(frame, layout),
               "items": [[item.raw_text, item.zone, item.discount] for item in items]}


def count_rgb(image: np.ndarray, roi: tuple[int, int, int, int], lower, upper) -> int:
    x, y, w, h = roi
    region = image[y : y + h, x : x + w].astype(np.int16)
    mask = np.all((region >= np.array(lower)) & (region <= np.array(upper)), axis=-1)
    return int(mask.sum())


def cmd_grid() -> int:
    image = load("DevDocs/evidence/daily-market/market-grid-20260918.png")
    if image is None:
        raise SystemExit(f"缺少证据截图：{GRID_IMAGE}")
    print(f"{'格子':<24} {'商品名框':<22} {'偏移估算':<14} {'图标质心':<14}")
    for label, box in NAME_BOXES:
        print(f"{label:<24} {str(box):<22} {str(cell_center_from_name(box)):<14} {str(refine_by_icon(image, box)):<14}")
    return 0


def cmd_tokens() -> int:
    """用**逐格识别**（生产路径）复算固件里的那一屏。

    固件是对整屏做过一次 OCR 的结果，而生产路径是逐格各读一次；这里把固件按 ROI 交叠
    喂给 `read_items` 当替身，复算的是**归属与分区**，不是 OCR 本身（OCR 的差异只有实机
    能验，见 `tools/verify_daily_pick.py`）。
    """
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    rgb = load(f"DevDocs/evidence/daily-market/{data['image']}")
    if rgb is None:
        raise SystemExit(f"固件指向的证据图不在了：{data['image']}")
    # **必须转成 BGR**：`market.items.read_items` 的币种判据只看蓝通道、徽标模板又是
    # `cv2.imread` 读进来的 BGR，喂 RGB 会让这两条判据静默失效（分区全变「原价」）。
    image = rgb[:, :, ::-1].copy()
    layout = detect_layout(image)
    rows = [(text, tuple(box)) for text, box in data["tokens"]]

    def ocr(roi, _expected, _threshold):
        x, y, w, h = roi
        return [
            Token(text, box)
            for text, box in rows
            if x <= box[0] + box[2] // 2 <= x + w and y <= box[1] + box[3] // 2 <= y + h
        ]

    items = read_items(
        image,
        layout,
        ocr=ocr,
        pool=load_pool(),
        templates=load_badge_templates(IMAGE_DIR),
        badge_roi=(0, 410, 720, 716),
    )
    print(f"固件 {FIXTURE.relative_to(ROOT)}：{len(rows)} 个 token → 逐格读出 {len(items)} 件")
    for item in items:
        print(f"   {item.summary():<40} 格 {item.cell.x},{item.cell.y} 点 {item.click}")
    return 0


def cmd_panel() -> int:
    for label, relative, roi, lower, upper in COLOR_PROBES:
        image = load(relative)
        if image is None:
            print(f"{label:<28} 跳过（缺少 {relative}）")
            continue
        print(f"{label:<28} {count_rgb(image, roi, lower, upper):>6} 像素  {relative}")
    return 0


def cmd_checkbox() -> int:
    for relative in (
        "DevDocs/evidence/daily-market/checkbox-checked.png",
        "DevDocs/evidence/daily-market/checkbox-unchecked.png",
        "DevDocs/evidence/daily-market/market-grid-20260918.png",
    ):
        image = load(relative)
        if image is None:
            print(f"跳过（缺少 {relative}）")
            continue
        count = count_rgb(image, (40, 302, 36, 36), (0, 200, 120), (90, 255, 200))
        print(f"复选框绿色像素 {count:>4}  {relative}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="市集几何与颜色的量取工具")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("pass", help="普通与商务护照市集的折扣和金币尾行")
    sub.add_parser("grid", help="商品格偏移与图标质心")
    sub.add_parser("tokens", help="按 OCR 固件复算候选与限购")
    sub.add_parser("panel", help="购买面板相关色块的像素数")
    sub.add_parser("checkbox", help="复选框勾选态判据")
    args = parser.parse_args()

    if args.command == "pass":
        for sample in pass_samples():
            print(json.dumps(sample, ensure_ascii=False))
        return 0
    if args.command == "grid":
        return cmd_grid()
    if args.command == "tokens":
        return cmd_tokens()
    if args.command == "panel":
        return cmd_panel()
    return cmd_checkbox()


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""用 MaaFramework 的 FeatureMatch 评估市集商品美术识别（不点设备）。

这是生产接入前的量取工具：对一张已保存的市集截图，把每一张商品美术逐一交给
MaaFramework 的 ``FeatureMatch``，再将返回框归属到 ``detect_layout`` 的商品格。
它刻意调用框架绑定而非 OpenCV 自己模拟，以便记录真实的 SIFT 数量阈值与耗时。

默认输入是 2026-09-20 的 14 件商品证据图。匹配只读取归档图；连接设备只为创建
MaaFramework Tasker，绝不截屏、点击或滑动。

    .venv\\Scripts\\python.exe tools\\probe_market_featurematch.py
    .venv\\Scripts\\python.exe tools\\probe_market_featurematch.py --count 6
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
sys.path.insert(0, str(ROOT / "tools"))

from device import _run_reco, make_tasker  # noqa: E402
from market.infra.layout import CellRect, detect_layout  # noqa: E402

IMAGE_ROOT = ROOT / "assets" / "resource" / "base" / "image"
ITEMS_DIR = IMAGE_ROOT / "market" / "items"
DEFAULT_SCREEN = ROOT / "DevDocs" / "evidence" / "daily-market" / "market-grid-14items-checked.png"
DEFAULT_ROI = (0, 410, 720, 716)

# 已逐格人工核对过的 16:9 基准帧。它不覆盖全部商品池；作用是把「FeatureMatch 对角标与
# 重复上架的表现」固定为可复跑的验收，而不是凭一次控制台输出下结论。
EXPECTED_BY_SCREEN = {
    "market-grid-14items-checked.png": (
        "essence_shuffle", "hard_stage_ticket", "recruit_flyer", "gym_ticket", "silver_bell",
        "hard_stage_ticket", "energy_drink", "gym_ticket", "mega_energy_drink", "recruit_flyer",
        "fast_pass", "golden_bell", "energy_drink", "fast_pass",
    ),
}


def names_by_filename() -> dict[str, str]:
    """读取用户提供的「图片文件名 → 中文名」表。"""
    # 文件带 UTF-8 BOM；用 ``utf-8-sig`` 保证首列名不是 ``\ufeffrenamed_filename``。
    with (ITEMS_DIR / "items.multilingual.filtered.csv").open(encoding="utf-8-sig", newline="") as file:
        return {row["renamed_filename"]: row["name_cn"] for row in csv.DictReader(file)}


def cell_at(cells: tuple[CellRect, ...], box) -> int | None:
    """把特征匹配框中心归属到一个已检出的商品格。"""
    x, y, width, height = (int(value) for value in box)
    cx, cy = x + width // 2, y + height // 2
    for position, cell in enumerate(cells, start=1):
        if cell.x <= cx < cell.x + cell.w and cell.y <= cy < cell.y + cell.h:
            return position
    return None


def feature_boxes(
    tasker,
    screen,
    template: str,
    *,
    template_dir: str,
    roi: tuple[int, int, int, int],
    count: int,
    ratio: float,
    green_mask: bool,
):
    detail = _run_reco(
        tasker,
        "FeatureMatch",
        {
            "template": f"{template_dir}/{template}.png",
            "roi": list(roi),
            "count": count,
            "ratio": ratio,
            "detector": "SIFT",
            "green_mask": green_mask,
        },
        screen,
    )
    if detail is None or not detail.hit:
        return []
    return [tuple(result.box) for result in detail.filtered_results if getattr(result, "box", None)]


def main() -> int:
    # Windows 控制台默认代码页不是 UTF-8；不显式设置时中文名称表会变成乱码，基准结果也无法
    # 直接审阅。Agent 运行时已有同样的 stdout UTF-8 约定。
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="在保存的市集截图上评估 MaaFramework FeatureMatch")
    parser.add_argument("--image", type=Path, default=DEFAULT_SCREEN)
    parser.add_argument("--address", required=True, help="仅用于创建只读 Tasker")
    parser.add_argument("--device", default="XXL")
    parser.add_argument("--count", type=int, default=5, help="SIFT 匹配点最低数量")
    parser.add_argument("--ratio", type=float, default=0.6, help="KNN 距离比（越大越宽松）")
    parser.add_argument("--roi", default="0,410,720,716")
    parser.add_argument(
        "--template-dir",
        default="market/items",
        help="相对 image 根的素材目录（默认原始商品图）",
    )
    parser.add_argument(
        "--green-mask",
        action="store_true",
        help="启用 MaaFramework 对 RGB(0,255,0) 的掩膜；须配合绿色掩膜素材目录",
    )
    args = parser.parse_args()

    roi = tuple(int(value) for value in args.roi.split(","))
    if len(roi) != 4:
        raise SystemExit("--roi 必须是 x,y,w,h")
    screen = cv2.imread(str(args.image), cv2.IMREAD_COLOR)
    if screen is None:
        raise SystemExit(f"读不到截图：{args.image}")
    layout = detect_layout(screen)
    if not layout.cells:
        raise SystemExit(f"没有检出商品格：{layout.note}")

    _controller, tasker, address, _names = make_tasker(
        args.address, ROOT / "assets" / "resource" / "base", args.device
    )
    labels = names_by_filename()
    started = time.perf_counter()
    matched = 0
    candidates: dict[int, set[str]] = {position: set() for position in range(1, len(layout.cells) + 1)}
    print(f"截图 {args.image.name}；{layout.summary()}；设备 {address}")
    print(
        f"SIFT：count ≥ {args.count}，ratio={args.ratio:.2f}，"
        f"green_mask={args.green_mask}；逐图全商品区搜索\n"
    )
    print(f"{'素材':<24}{'中文名':<12}{'命中格':<12}{'特征框'}")

    for template in sorted(labels):
        boxes = feature_boxes(
            tasker,
            screen,
            template,
            template_dir=args.template_dir,
            roi=roi,
            count=args.count,
            ratio=args.ratio,
            green_mask=args.green_mask,
        )
        cells = sorted({position for box in boxes if (position := cell_at(layout.cells, box)) is not None})
        for position in cells:
            candidates[position].add(template)
        if cells:
            matched += 1
        text = ", ".join(str(position) for position in cells) or "—"
        print(f"{template:<24}{labels[template]:<12}{text:<12}{boxes}")

    elapsed = time.perf_counter() - started
    print(f"\n命中素材 {matched}/{len(labels)}；实际框架 FeatureMatch 耗时 {elapsed:.2f}s")

    expected = EXPECTED_BY_SCREEN.get(args.image.name)
    if expected is not None:
        correct = [
            position
            for position, template in enumerate(expected, start=1)
            if template in candidates[position]
        ]
        unique = [
            position
            for position, template in enumerate(expected, start=1)
            if candidates[position] == {template}
        ]
        wrong = {
            position: sorted(found)
            for position, found in candidates.items()
            if found and (position > len(expected) or found != {expected[position - 1]})
        }
        print(f"已知实例命中 {len(correct)}/{len(expected)}；唯一且正确 {len(unique)}/{len(expected)}")
        if wrong:
            print(f"非唯一/错误候选（不可用于购买）：{wrong}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

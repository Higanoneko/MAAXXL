#!/usr/bin/env python3
"""把商品 PNG 的透明区改为 MaaFramework ``green_mask`` 可忽略的纯绿。

这是 FeatureMatch 的量取辅助工具，不会改写原始 ``market/items`` 素材。输出目录必须在
资源 ``image`` 根目录之下，才能由 MaaFramework 的 Resource 按相对路径加载。

示例（只生成当前实机漏检的五张）：

    .venv\\Scripts\\python.exe tools\\render_feature_mask_templates.py \
        --only mega_energy_drink playroom_card silver_bell golden_bell shard_pack
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "assets" / "resource" / "base" / "image" / "market" / "items"
DEFAULT_OUTPUT = ROOT / "assets" / "resource" / "base" / "image" / "market" / "items_feature"
GREEN_BGR = np.array((0, 255, 0), dtype=np.uint8)


def green_masked(image: np.ndarray) -> np.ndarray:
    """以纯绿替换完全透明像素，保留不透明商品美术的 BGR 像素。"""
    if image.ndim != 3 or image.shape[2] != 4:
        raise ValueError("商品素材必须是带 alpha 的 BGRA PNG")
    result = image[:, :, :3].copy()
    result[image[:, :, 3] == 0] = GREEN_BGR
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="为 Maa FeatureMatch 生成透明区绿色掩膜素材")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--only", nargs="*", help="只处理这些不带 .png 后缀的素材名")
    args = parser.parse_args()

    names = args.only or [path.stem for path in sorted(SOURCE.glob("*.png"))]
    args.output.mkdir(parents=True, exist_ok=True)
    for name in names:
        source = SOURCE / f"{name}.png"
        image = cv2.imread(str(source), cv2.IMREAD_UNCHANGED)
        if image is None:
            raise SystemExit(f"读不到素材：{source}")
        target = args.output / source.name
        if not cv2.imwrite(str(target), green_masked(image)):
            raise SystemExit(f"写不出素材：{target}")
        print(target.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

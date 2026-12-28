"""透明商品美术转 MaaFramework 绿色掩膜素材的纯函数回归。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tools" / "render_feature_mask_templates.py"
SPEC = importlib.util.spec_from_file_location("render_feature_mask_templates", SOURCE)
assert SPEC is not None and SPEC.loader is not None
mask_templates = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mask_templates)


def test_only_fully_transparent_pixels_become_maa_green_mask():
    image = np.array(
        [
            [[1, 2, 3, 0], [4, 5, 6, 1]],
            [[7, 8, 9, 255], [10, 11, 12, 0]],
        ],
        dtype=np.uint8,
    )

    actual = mask_templates.green_masked(image)

    assert actual.tolist() == [[[0, 255, 0], [4, 5, 6]], [[7, 8, 9], [0, 255, 0]]]

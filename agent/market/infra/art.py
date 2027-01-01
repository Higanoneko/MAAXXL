"""透明美术的带掩膜模板匹配；不依赖任务、名称表或框架。"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np


@dataclass(frozen=True)
class ArtMatch:
    name: str = ""
    score: float = -1.0
    runner_up: float = -1.0
    box: tuple[int, int, int, int] = (0, 0, 0, 0)


def art_variants(raw: np.ndarray, sizes) -> tuple[tuple[np.ndarray, np.ndarray], ...]:
    """缩放后再以不透明像素裁框，保留与图标相同的彩色模板和掩膜。"""
    if raw is None or raw.ndim != 3 or raw.shape[2] != 4:
        raise ValueError("商品模板必须是 RGBA")
    variants = []
    for size in sorted(set(sizes)):
        rgba = cv2.resize(raw, (size, size), interpolation=cv2.INTER_AREA)
        yy, xx = np.where(rgba[:, :, 3] > 240)
        if len(xx):
            crop = rgba[yy.min():yy.max() + 1, xx.min():xx.max() + 1]
            mask = (crop[:, :, 3] > 240).astype(np.uint8) * 255
            variants.append((crop[:, :, :3].copy(), mask))
    return tuple(variants)


def rank_templates(crop: np.ndarray, templates) -> ArtMatch:
    """同款多尺寸取最高分，再与其他款比较；透明区不参与分数。"""
    scores = []
    for name, variants in templates:
        best_score, best_box = -1.0, (0, 0, 0, 0)
        for image, mask in variants:
            h, w = image.shape[:2]
            if h > crop.shape[0] or w > crop.shape[1]:
                continue
            result = cv2.matchTemplate(crop, image, cv2.TM_SQDIFF_NORMED, mask=mask)
            result = np.where(np.isfinite(result), result, np.inf)
            value, _, location, _ = cv2.minMaxLoc(result)
            score = 1.0 - value
            if score > best_score:
                best_score, best_box = score, (*location, w, h)
        scores.append((best_score, name, best_box))
    scores.sort(reverse=True)
    if not scores:
        return ArtMatch()
    score, name, box = scores[0]
    return ArtMatch(name, score, scores[1][0] if len(scores) > 1 else -1.0, box)

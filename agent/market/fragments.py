"""碎片用固定图鉴 ID 授权。列表与面板分别用完整素材库比对，不依赖账号图鉴。"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .infra.art import ArtMatch, art_variants, rank_templates
from utils.images import read_image
from utils.paths import IMAGE_DIR

ROOT = IMAGE_DIR / "market" / "fragment"
TABLE = ROOT / "items.multilingual.filtered.csv"
TIERS = ("M", "L", "XL")
# 旧素材目录 n 对应游戏品质 1，即 M。分级以静态表为准。
FOLDERS = {"M": "n", "L": "l", "XL": "xl", "XXL": "xxl"}


@dataclass(frozen=True)
class Fragment:
    id: str
    tier: str
    name: str
    image: Path


@lru_cache(maxsize=1)
def fragments() -> tuple[Fragment, ...]:
    with TABLE.open(encoding="utf-8-sig", newline="") as source:
        entries = tuple(
            Fragment(row["id"], row["tier"], row["name_cn"],
                     ROOT / FOLDERS[row["tier"]] / (row["renamed_filename"] + ".png"))
            for row in csv.DictReader(source)
        )
    if not entries or any(len({getattr(x, key) for x in entries}) != len(entries) for key in ("id", "name")):
        raise ValueError("碎片目录为空或存在重复 ID、重复名称")
    return entries


def selected_names(attach: dict) -> tuple[str, ...]:
    """普通碎片按品质购买，XXL 仅允许图鉴中明确勾选的角色。"""
    grades = {tier for tier in TIERS if attach.get(f"pick_tier_{tier}") is True}
    return tuple(
        f.name for f in fragments()
        if f.tier in grades or (f.tier == "XXL" and attach.get(f"pick_shard_{f.id}") is True)
    )


@lru_cache(maxsize=2)
def _templates(size: int):
    return tuple(
        (f.name, art_variants(read_image(f.image, cv2.IMREAD_UNCHANGED), [size]))
        for f in fragments()
    )


@lru_cache(maxsize=128)
def _best(pixels: bytes, height: int, width: int, size: int) -> ArtMatch:
    tile = np.frombuffer(pixels, np.uint8).reshape(height, width, 3)
    return rank_templates(tile, _templates(size))


def _identify(image, rect, size: int, sold_out: bool = False) -> ArtMatch:
    x, y, w, h = rect
    tile = image[y:y+h, x:x+w]
    if tile.shape != (h, w, 3):
        return ArtMatch()
    if sold_out:
        tile = cv2.convertScaleAbs(tile, alpha=1 / 0.47)
    m = _best(tile.tobytes(), h, w, size)
    # tools/measure/market_cycles.py，列表和面板分别量取，近似角色不自动猜测。
    if m.score < 0.92 or m.score - m.runner_up < 0.04:
        return ArtMatch(score=m.score, runner_up=m.runner_up)
    dx, dy, tw, th = m.box
    return ArtMatch(m.name, m.score, m.runner_up, (x + dx, y + dy, tw, th))


def match_fragment(image, layout, cell, *, sold_out: bool = False) -> ArtMatch:
    """以当前格子为原点，只搜五边形碎片图案所在的小区域。"""
    scale = layout.card_scale
    dx, dy, w, h, size = (round(n * scale) for n in (16, 20, 91, 81, 76))
    return _identify(image, (cell.x + dx, cell.y + dy, w, h), size, sold_out)


def panel_fragment(image) -> ArtMatch:
    return _identify(image, (125, 457, 110, 93), 83)

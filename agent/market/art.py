"""市集商品美术目录、透明模板缩放与逐格匹配；商品身份不依赖 OCR。"""

from __future__ import annotations

import csv
from functools import lru_cache
import unicodedata

import cv2
import numpy as np

from utils.game_text import LANGUAGES
from .infra.art import ArtMatch, rank_templates

from .infra.layout import CellRect
from .paths import IMAGE_DIR


NAME_TABLE = IMAGE_DIR / "market" / "items" / "items.multilingual.filtered.csv"
TITLE_COLUMNS = tuple(LANGUAGES.values())


def title_key(text: str) -> str:
    """仅统一全半角、英文字母大小写、间隔符与空白，等级和数量必须保留。"""
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if not c.isspace() and c not in "・·")


@lru_cache(maxsize=1)
def titles_by_locale() -> dict[str, str]:
    """图标索引和五语面板共用一张表。任何跨商品的同名都不能授权购买。"""
    names = {}
    with NAME_TABLE.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            for column in TITLE_COLUMNS:
                label = title_key(row[column])
                if not label:
                    continue
                if names.setdefault(label, row["name_cn"]) != row["name_cn"]:
                    names[label] = ""
    return names

# tools/probe_market_templates.py；分数与尺寸记录见 template-probe.json。
ART_THRESHOLD = 0.88
ART_MARGIN = 0.04
# navigation-20261226/02-market.png 第 13 格补测 77px，分差由 0.0368 提至 0.0585。
ART_SIZES = (72, 74, 76, 77, 78, 80, 82)


@lru_cache(maxsize=8)
def art_templates(scale: float):
    """从原始 RGBA 素材产生可再生的缩放模板；保留颜色用于营养包分级。"""
    targets = []
    for name, stem in template_by_name().items():
        path = NAME_TABLE.parent / f"{stem}.png"
        raw = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
        if raw is None or raw.ndim != 3 or raw.shape[2] != 4:
            raise ValueError(f"商品模板必须是 RGBA：{path}")
        variants = []
        for size in sorted({max(1, round(n * scale)) for n in ART_SIZES}):
            rgba = cv2.resize(raw, (size, size), interpolation=cv2.INTER_AREA)
            yy, xx = np.where(rgba[:, :, 3] > 240)
            if not len(xx):
                continue
            rgba = rgba[yy.min():yy.max() + 1, xx.min():xx.max() + 1]
            mask = (rgba[:, :, 3] > 240).astype(np.uint8) * 255
            variants.append((rgba[:, :, :3].copy(), mask))
        targets.append((name, tuple(variants)))
    return tuple(targets)


@lru_cache(maxsize=256)
def _match_art(pixels: bytes, height: int, width: int, scale: float) -> ArtMatch:
    crop = np.frombuffer(pixels, dtype=np.uint8).reshape(height, width, 3)
    match = rank_templates(crop, art_templates(scale))
    if match.score < ART_THRESHOLD or match.score - match.runner_up < ART_MARGIN:
        return ArtMatch(score=match.score, runner_up=match.runner_up)
    return match


def match_cell_art(image, layout, cell: CellRect, *, sold_out=False) -> ArtMatch:
    """只在当前商品格的美术区搜索全部素材；不以购买池缩窄竞争候选。"""
    price_top = layout.row_price_top(cell.row)
    if price_top is None:
        return ArtMatch()
    # 名称在价格条上方约 33px；边界来自保存的逐格 ROI 与量取结果。
    y0, y1 = max(0, cell.y), min(image.shape[0], price_top - round(35 * layout.card_scale))
    x0, x1 = max(0, cell.x), min(image.shape[1], cell.x + cell.w)
    if y1 <= y0 or x1 <= x0:
        return ArtMatch()
    crop = image[y0:y1, x0:x1]
    if sold_out:
        # 只给售罄商品的清单补名。62-work-top 实测同一格亮度比 0.4709、0.4700。
        crop = cv2.convertScaleAbs(crop, alpha=1 / 0.47)
    match = _match_art(crop.tobytes(), y1 - y0, x1 - x0, round(layout.card_scale, 3))
    x, y, w, h = match.box
    return ArtMatch(match.name, match.score, match.runner_up, (x + x0, y + y0, w, h))


@lru_cache(maxsize=1)
def template_by_name() -> dict[str, str]:
    """读取用户维护的「文件名 → 名称」表，反转为运行时名称→素材映射。"""
    with NAME_TABLE.open(encoding="utf-8-sig", newline="") as file:
        rows = csv.DictReader(file)
        result = {str(row["name_cn"]): str(row["renamed_filename"]) for row in rows}
    if not result:
        raise RuntimeError(f"商品名称表为空：{NAME_TABLE}")
    return result

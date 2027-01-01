"""单帧读数。数字条用实拍纯数字模板，未知条件按本地五语原文解析。"""
from __future__ import annotations

import csv
from functools import lru_cache
import re
import unicodedata

import cv2
import numpy as np

from utils.game_text import LANGUAGES
from utils.images import read_image
from utils.paths import RESOURCE_BASE
from .offers import Requirement, STARS

DIGITS = RESOURCE_BASE / "image/work_dispatch/digits"
CONDITION_ROI = [98, 927, 553, 42]
CENTERS = (141, 246, 350, 455, 560)
# 物品框上边中段，避开左上概率条。不要读取任务左侧的竖条。
COLORS = {"gold": (249, 199, 4), "purple": (207, 95, 231),
          "blue": (32, 157, 215), "green": (100, 181, 98)}


def grade(strip: np.ndarray) -> str | None:
    counts = {}
    for name, rgb in COLORS.items():
        color = np.asarray(rgb[::-1], dtype=np.int16)
        mask = cv2.inRange(strip, np.maximum(color - 32, 0), np.minimum(color + 32, 255))
        counts[name] = cv2.countNonZero(mask)
    hits = [name for name, n in counts.items() if n >= 30]
    return hits[0] if len(hits) == 1 else None


def _ink(kind: str, area: np.ndarray) -> np.ndarray:
    if kind == "amount":
        value = (area.min(axis=2).astype(np.float32) - 78) / 140
    elif kind == "progress":
        # 进度前后的灰白图标、深底纹不参与比较。
        value = (np.ptp(area, axis=2).astype(np.float32) - 42) / 150
    else:
        # 四种底色都用深色数字。每格用自己的底色做归一化。
        peak = area.max(axis=2).astype(np.float32)
        value = (peak.max() - peak) / max(peak.max() - 44, 1)
    return np.clip(value, 0, 1)


@lru_cache(maxsize=3)
def _templates(kind):
    entries = []
    for path in sorted(DIGITS.glob(f"{kind}-*.png")):
        image = read_image(path)
        entries.append((path.stem.split("-")[1], _ink(kind, image)))
    if not entries:
        raise ValueError(f"缺少打工数字模板 {kind}")
    return entries


def scores(kind: str, area: np.ndarray) -> list[tuple[float, str]]:
    ink = _ink(kind, area)
    # 允许 ±2 像素动画/取整误差。模板包含整段，不能用右边小数字匹配更长的数。
    padded = cv2.copyMakeBorder(ink, 2, 2, 2, 2, cv2.BORDER_CONSTANT)
    result = [(1 - float(cv2.matchTemplate(padded, ref, cv2.TM_SQDIFF_NORMED).min()), text)
              for text, ref in _templates(kind) if ref.shape == ink.shape]
    return sorted(result, reverse=True)


def classify(kind: str, area: np.ndarray) -> str | None:
    hits = scores(kind, area)
    # 38 组虹石 48% 对旧 40% 可达 0.8623。用中间格 40% 覆盖三列的亚像素偏移。
    # 逐格统计见 tools.measure.work_previews。概率收紧，数量和进度保留原先的门槛。
    floor = 0.91 if kind == "chance" else 0.86
    if hits and hits[0][0] >= floor and (len(hits) == 1 or hits[0][0] - hits[1][0] >= 0.055):
        return hits[0][1]
    return None


def progress_area(image, offset=0):
    x, y, w, h = CONDITION_ROI
    y += offset
    colors = _ink("progress", image[y:y+h, x:x+w])
    # 只读最右侧的 (当前/要求)；英文、日文等行内长度并不相同。
    xs = np.flatnonzero(np.count_nonzero(colors > 0.5, axis=0) >= 2)
    if not len(xs) or xs[-1] < 44:
        return None
    right = int(xs[-1]) + x
    return image[936+offset:961+offset, right-41:right+4]


def progress_color(area: np.ndarray) -> bool | None:
    """实拍未达标的字 R-G 中位数 147～150，达标为 -186～-182.5。"""
    pixels = area[_ink("progress", area) > 0.5].astype(np.int16)
    if len(pixels) < 90:
        return None
    diff = np.median(pixels[:, 2] - pixels[:, 1])
    return True if diff <= -100 else False if diff >= 100 else None


def _required_only(area: np.ndarray) -> int | None:
    # 成队后有可能只满足 1～3 人。只读斜线和右边的目标数字，不猜左侧人数。
    ink = _ink("progress", area)[:, 19:]
    padded = cv2.copyMakeBorder(ink, 2, 2, 2, 2, cv2.BORDER_CONSTANT)
    hits = {}
    for text, template in _templates("progress"):
        score = 1 - float(cv2.matchTemplate(padded, template[:, 19:], cv2.TM_SQDIFF_NORMED).min())
        hits[text[1]] = max(score, hits.get(text[1], 0.0))
    best = sorted(((score, int(n)) for n, score in hits.items()), reverse=True)
    if best and best[0][0] >= 0.86 and (len(best) == 1 or best[0][0] - best[1][0] >= 0.055):
        return best[0][1]
    return None


def condition_color(image, offset=0) -> bool | None:
    """同时验证句首文字和最右进度，排除居中的属性图标和下方绿色箭头。"""
    x, y, _, h = CONDITION_ROI
    start = progress_color(image[y+offset:y+h+offset, x:x+112])
    area = progress_area(image, offset)
    return start if area is not None and progress_color(area) is start else None


def progress(image, offset=0) -> tuple[int | None, int | None]:
    area = progress_area(image, offset)
    if area is None:
        return None, None
    text = classify("progress", area)
    if text:  # 保留冲突读数，由 condition_met 拒绝颜色与人数相斥的画面。
        return int(text[0]), int(text[1])
    return None, _required_only(area)


def fields(image, index: int):
    cx = CENTERS[index]
    return (image[1061:1068, cx+5:cx+42], image[1055:1072, cx-51:cx+3 if index == 0 else cx-8],
            image[1135:1151, cx-37:cx+37])


def _normalize(text):
    return re.sub(r"[\s.\-·]", "", unicodedata.normalize("NFKC", text)).casefold()


@lru_cache(maxsize=1)
def _patterns():
    patterns = []
    with (RESOURCE_BASE / "i18n/work.csv").open(encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            for language in LANGUAGES:
                pattern = re.escape(_normalize(row[language]))
                for i in (0, 1):
                    pattern = pattern.replace(re.escape("{" + str(i) + "}"), f"(?P<n{i}>[1-5])")
                patterns.append((row["kind"], re.compile(pattern)))
    return patterns


def parse_condition(text: str) -> tuple[Requirement, int | None] | None:
    """完整匹配。英语星级在人数后面，M/L/XL/XXL 不做子串匹配。"""
    value = _normalize(text)
    progress_match = re.search(r"\(([0-5])/([1-5])\)$", value)
    matched, required = None, None
    if progress_match:
        matched, required = map(int, progress_match.groups())
        value = value[:progress_match.start()]
    for kind, pattern in _patterns():
        if match := pattern.fullmatch(value):
            n = int(match["n0"])
            if kind == "stars":
                kind, n = STARS[n - 1], int(match["n1"])
            if required is not None and required != n:
                return None
            return Requirement(kind, n), matched
    return None

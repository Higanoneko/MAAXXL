"""只读任务行。基于细进度条定位标题和分数，不读取奖励图标或领取按钮。"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Callable
import unicodedata

import numpy as np

from quests.audit import Page, Progress, match_title, normalize, titles
from utils.game_text import KOREAN_MODEL

Box = tuple[int, int, int, int]
ReadText = Callable[[Box, str, float], str]
# 实机 01、03、29，依次为可领取、已领取和未完成的底色。坐标是短边 720 下的局部条带。
COLORS = ((0, 221, 139), (0, 123, 70), (135, 129, 127))


@dataclass(frozen=True)
class Bar:
    y: int
    bright: int
    dark: int
    grey: int

    def status(self, current: int, goal: int) -> str | None:
        if not 0 <= current <= goal or goal <= 0:
            return None
        if current == goal:
            if self.dark > 445 and not self.bright and not self.grey:
                return "claimed"
            if self.bright > 445 and not self.dark and not self.grey:
                return "claimable"
            return None
        if self.dark or not self.grey or abs(self.bright - (self.grey + self.bright) * current / goal) > 5:
            return None
        return "pending"


def bars(image: np.ndarray) -> tuple[Bar, ...]:
    if image.shape != (1280, 720, 3):
        return ()
    rgb = image[395:1080, 117:597, ::-1].astype(np.int16)
    counts = np.stack([(np.abs(rgb - np.asarray(c, dtype=np.int16)) < 13).all(2).sum(1)
                       for c in COLORS], axis=1)
    lines = np.flatnonzero(counts.sum(1) > 445)
    result = []
    for span in np.split(lines, np.flatnonzero(np.diff(lines) > 1) + 1):
        if len(span) < 2:
            continue
        y = int(span[0]) + 395
        if 448 <= y <= 1015:
            fullest = counts[span].sum(1).argmax()
            result.append(Bar(y, *map(int, counts[span[fullest]])))
    return tuple(result)


def fraction_box(image: np.ndarray, y: int) -> Box | None:
    # 只保留右对齐的末簇。固定宽度的框会截入长标题，实测 0/1 可能变为 01/1。
    part = image[y - 36:y - 6, 445:599]
    coords = np.flatnonzero((part.min(axis=2) >= 109).any(0))
    if not len(coords):
        return None
    start = 445 + int(np.split(coords, np.nonzero(np.diff(coords) > 12)[0] + 1)[-1][0])
    return (start - 5, y - 39, 608 - start, 34)


def korean_title_box(image: np.ndarray, y: int, fraction: Box) -> Box | None:
    # 韩语短标题的尾部留白会让识别器把底纹当成额外字符。按同一行的文字亮度收紧右界。
    band = image[y - 36:y - 6, 111:fraction[0] - 3]
    cols = np.flatnonzero((band.min(axis=2) >= 100).any(0))
    if not len(cols):
        return None
    return (111, y - 39, int(cols[-1]) + 6, 34)


def parse_fraction(text: str) -> tuple[int, int] | None:
    match = re.fullmatch(r"(0|[1-9][0-9]*)\s*/\s*([1-9][0-9]*)", unicodedata.normalize("NFKC", text).strip())
    return tuple(map(int, match.groups())) if match else None


def read_row(image: np.ndarray, bar: Bar, period: str, read: ReadText) -> Progress | None:
    fraction = fraction_box(image, bar.y)
    if not fraction:
        return None
    pair = parse_fraction(read(fraction, "", 0.82))
    if not pair or not (status := bar.status(*pair)):
        return None
    title = (111, bar.y - 39, min(408, fraction[0] - 110), 34)
    for model in ("", KOREAN_MODEL):
        roi = korean_title_box(image, bar.y, fraction) if model else title
        if not roi:
            return None
        text = read(roi, model, 0.80)
        found = match_title(period, text, model == KOREAN_MODEL)
        if found:
            key, locale = found
            if re.findall(r"\d+", titles()[key]["zh_CN"]) != [str(pair[1])]:
                return None
            exact = normalize(text) == normalize(titles()[key][locale])
            return Progress(key, *pair, status, locale, exact_title=exact)
    return None


def read_page(image: np.ndarray, period: str, read: ReadText) -> Page | None:
    visible = bars(image)
    if len(visible) < 3:
        return None
    rows = []
    for bar in visible:
        row = read_row(image, bar, period, read)
        if row is None:
            return None
        rows.append(row)
    return Page(tuple(rows), tuple(b.y for b in visible))

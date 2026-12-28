"""主线选关。只比较倾斜章节数字和横排关卡号，不读取关卡名。实拍标定见 tools/measure/story_target.py。"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
import re
import unicodedata

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
IMAGE = (ROOT if (ROOT / "interface.json").is_file() else ROOT / "assets") / "resource/base/image/battle"
DIGITS = IMAGE / "story_digits"
INK = (203, 218, 230)  # BGR。只取标题数字的亮色内芯。
ID = re.compile(r"(?<![0-9])([0-9]{1,2})\s*[-–—－]\s*([0-9]{1,3})(?![0-9])")
Box = tuple[int, int, int, int]


@dataclass(frozen=True)
class Label:
    chapter: int
    stage: int
    box: Box

    def aligned(self, other: Label) -> bool:
        # 11-normal-13 的第 8 章星标在两帧间从 839 漂到 838，沿用同卡复核的 ±4 px。
        return ((self.chapter, self.stage) == (other.chapter, other.stage)
                and all(abs(a-b) <= 4 for a,b in zip(self.box, other.box, strict=True)))


def same_page(before: tuple[Label, ...], after: tuple[Label, ...]) -> bool:
    return bool(before) and len(before) == len(after) and all(
        a.aligned(b) for a, b in zip(before, after, strict=True))


def parse_title(text: str) -> tuple[int, int] | None:
    matches = ID.findall(unicodedata.normalize("NFKC", text))
    if len(matches) != 1:
        return None
    a, b = matches[0]
    return int(a), int(b)


@lru_cache(maxsize=24)
def _load(path: Path, flags: int) -> np.ndarray:
    values = cv2.imdecode(np.fromfile(path, dtype=np.uint8), flags)
    if values is None:
        raise ValueError(f"主线模板损坏 {path.name}")
    return values


def ink(image):
    return cv2.inRange(image, INK, (255, 255, 255))


def components(mask, rect):
    x, y, w, h = rect
    stats = cv2.connectedComponentsWithStats(mask[y:y+h, x:x+w])[2][1:]
    return [(x+int(a), y+int(b), int(c), int(d)) for a, b, c, d, _ in stats]


def normalize(mask):
    return cv2.resize(mask, (30, 36), interpolation=cv2.INTER_AREA).astype(np.float32) / 255


@lru_cache(maxsize=2)
def _patterns(family):
    def templates(n):
        base = DIGITS / f"{family}_{n}.png"
        variants = sorted(DIGITS.glob(f"{family}_{n}_*.png"))
        return tuple(normalize(_load(p, cv2.IMREAD_GRAYSCALE)) for p in (base, *variants))
    return tuple(templates(n) for n in range(10))


def digit_scores(mask, box, family):
    x, y, w, h = box
    sample = normalize(mask[y:y+h, x:x+w])
    result = []
    for n, patterns in enumerate(_patterns(family)):
        delta = min(np.abs(sample - pattern).mean() for pattern in patterns)
        result.append((round(float(delta), 5), n))
    return sorted(result)


def number(mask, boxes, family):
    value = 0
    for box in boxes:
        (best, n), (second, _), *_ = digit_scores(mask, box, family)
        if best > (0.06 if family == "chapter" else 0.17) or second - best < 0.06:
            return None
        value = 10 * value + n
    return value if boxes else None


def chapter_boxes(frame):
    # BattleChapterCard 的同一星标。必须让数字和本行星标都完整出现。
    t = _load(IMAGE / "chapter_star.png", cv2.IMREAD_COLOR)
    scores = cv2.matchTemplate(frame[250:1143, 206:296], t, cv2.TM_CCOEFF_NORMED)
    peaks = (scores >= 0.90) & (scores == cv2.dilate(scores, np.ones(t.shape[:2], np.uint8)))
    mask = ink(frame)
    for y, x in np.argwhere(peaks):
        x, y = int(x) + 206, int(y) + 250
        if y-181 < 127:
            continue
        boxes = sorted(b for b in components(mask, (x-48, y-181, 169, 105))
                       if 39 <= b[2] <= 72 and 70 <= b[3] <= 83)
        if len(boxes) == 2:
            yield (x, y, t.shape[1], t.shape[0]), boxes


def chapters(frame):
    mask = ink(frame)
    result = []
    for box, boxes in chapter_boxes(frame):
        value = number(mask, boxes, "chapter")
        if value:
            result.append(Label(value, 0, box))
    return tuple(result)


def stage_boxes(frame):
    # 数字在卡片右侧的黑色栏中，困难前缀长度因语言而异。以短横线向两边取相邻数字。
    mask = ink(frame)
    glyphs = components(mask, (250, 141, 318, 936))
    digits = sorted(b for b in glyphs if 7 <= b[2] <= 23 and 20 <= b[3] <= 25)
    for x, y, w, h in glyphs:
        if not (7 <= w <= 11 and 2 <= h <= 5):
            continue
        same = [b for b in digits if abs(b[1] + 12 - y) <= 2]
        left, right = [], []
        previous = x
        for b in reversed([d for d in same if d[0] < x]):
            if not 0 <= previous - b[0] - b[2] <= 8:
                break
            left.insert(0, b)
            previous = b[0]
        previous = x + w
        for b in [d for d in same if d[0] > x]:
            if not 0 <= b[0] - previous <= 8:
                break
            right.append(b)
            previous = b[0]+b[2]
        if 1 <= len(left) <= 2 and 1 <= len(right) <= 3:
            yield (x, y, w, h), left, right


def stages(frame):
    mask = ink(frame)
    labels = []
    for box, left, right in stage_boxes(frame):
        chapter = number(mask, left, "stage")
        stage = number(mask, right, "stage")
        if chapter and stage:
            labels.append(Label(chapter, stage, box))
    return tuple(sorted(labels, key=lambda item: item.box[1]))


def row_for_label(frame, label: Label, hard: bool) -> Box | None:
    """同一编号必须对应唯一完整三星战斗卡。书本、锁定、半张和少星一律拒绝。"""
    mode = "hard" if hard else "target"
    t = _load(IMAGE / f"story_{mode}_row.png", cv2.IMREAD_COLOR)
    mask = cv2.bitwise_not(cv2.inRange(t, (0, 255, 0), (0, 255, 0)))
    x, y, _, _ = label.box
    top = y - 78
    if top < 130 or top + 157 > 1090:
        return None
    roi = frame[top:top+157, 94:634]
    costs = cv2.matchTemplate(roi, t, cv2.TM_SQDIFF_NORMED, mask=mask)
    score, _, (dx, dy), _ = cv2.minMaxLoc(costs)
    if not 0 <= score <= (0.04 if hard else 0.02):
        return None
    a, b = 94 + dx, top + dy
    if not a + 119 <= x <= a + 332 or not b + 45 <= y <= b + 85:
        return None
    return a, b, t.shape[1], t.shape[0]


@dataclass
class Search:
    """只以已读出的编号和位置判断边界。翻页命中目标后还要等新截图复核。"""
    chapter: int
    stage: int
    hard: bool
    seen: dict[str, set[tuple]] = field(default_factory=dict)
    target: Label | None = None

    def __post_init__(self):
        if (type(self.chapter) is not int or not 1 <= self.chapter <= 99
                or type(self.stage) is not int or not 1 <= self.stage <= 999 or type(self.hard) is not bool):
            raise ValueError("主线章节和关卡编号必须是正整数")

    def decide(self, page: str, labels: tuple[Label, ...]) -> str:
        if page not in {"Chapter", "Stage"} or not labels:
            raise ValueError("没有可确认的主线编号")
        if page == "Stage" and any(item.chapter != self.chapter for item in labels):
            raise ValueError("当前列表与指定章节不一致")
        numbers = tuple(item.chapter if page == "Chapter" else item.stage for item in labels)
        if any(a <= b for a, b in zip(numbers, numbers[1:])):
            raise ValueError("主线列表编号冲突")
        target = self.chapter if page == "Chapter" else self.stage
        prefix = "StoryTarget" + page
        self.target = None
        if target in numbers:
            label = labels[numbers.index(target)]
            # 首尾被标题或底栏裁掉时，把这一行移进可验证的区域。
            if page == "Chapter" or 208 <= label.box[1] <= 1011:
                self.target = label
                return prefix + ("Open" if page == "Chapter" else "Locate")
        history = self.seen.setdefault(page, set())
        key = tuple((n, item.box[1] // 12) for n, item in zip(numbers, labels))
        if key in history or (target not in numbers and numbers[-1] < target < numbers[0]):
            return "StoryTargetMissing"
        history.add(key)
        higher = label.box[1] < 208 if target in numbers else target > numbers[0]
        return prefix + ("Higher" if higher else "Lower")

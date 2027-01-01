"""会员碎片许愿单。只在同一任务里比较会员卡、预览与三色余额，量取见 tools.measure.wishes。"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import re
from unicodedata import normalize

import cv2
import numpy as np

from .donation import Stars
from .vision import Box, PLUS, ROWS, STOCK, Reader, area, counter, enabled, matches_rows, twice

ZERO = (0, 0, 0)
MAXIMUM = tuple((566, y - 17, 35, 34) for y in ROWS)
HIT = (0, 0, 1, 1)
CYAN = (0, 135, 138), (150, 255, 255)
# 右侧对齐到 x=298，先复读两次。任一框未达到置信度时再用第三个框补读。
PROGRESS_WINDOWS = ((178, 34), (182, 30), (178, 28))


def stock_counts(image, read: Reader) -> Stars | None:
    """单个 0 在完整计数框中会与 o 混淆。先看整框，再只对居中的单字形收窄两次读数。"""
    amounts = []
    for box in STOCK:
        x, y, w, h = box
        mask = cv2.inRange(image[y:y+h, x:x+w], (160,)*3, (255,)*3)
        left, _, width, height = cv2.boundingRect(mask)
        if not 11 <= height <= 15 or abs(left + width / 2 - w / 2) > 3:
            return None
        single = width <= 12
        roi = (x + 26, y + 8, 22, 22) if single else box
        value = twice(read, roi, r"([0-9])" if single else r"([1-9][0-9]+)")
        if value is None:
            return None
        amounts.append(value[0])
    return tuple(amounts)


def similarity(a, b):
    return float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED).max())


def name_shape(mask):
    # 同一昵称在列表和预览中字号不同。只对齐字形，不依赖玩家名的语言或 OCR 字库。
    x, y, width, height = cv2.boundingRect(mask)
    if not width:
        return None
    scaled = cv2.resize(mask[y:y+height, x:x+width], (64, 24))
    return width, cv2.GaussianBlur(scaled, (5, 5), 0)


def matches_name(label, image) -> bool:
    card = name_shape(label)
    panel = name_shape(cv2.inRange(image[357:401, 120:600], (176,)*3, (255,)*3))
    if not card or not panel:
        return False
    return (abs(card[0] * 1.13 - panel[0]) <= max(4, panel[0] * 0.06)
            and similarity(card[1], panel[1]) >= 0.50)


@dataclass(frozen=True, eq=False)
class Member:
    x: int
    y: int
    label: np.ndarray
    shard: np.ndarray
    available: bool

    @property
    def button(self) -> Box:
        return self.x + 11, self.y + 139, 115, 42

    def same(self, other: Member) -> bool:
        return (similarity(self.label, other.label[2:-2, 2:-2]) > 0.8
                and similarity(self.shard, other.shard[2:-2, 2:-2]) > 0.90)

    def in_panel(self, image) -> bool:
        # 会员卡的碎片图在预览中放大 124/96。公会升级和密室面板没有这张图。
        tile = cv2.resize(self.shard, (75, 75))
        return similarity(image[409:501, 302:420], tile) >= 0.90 and matches_name(self.label, image)


def members(image, blue_boxes) -> tuple[Member, ...]:
    """蓝星定行。只收青色边框，金框本人和顶部公会卡都不能成为候选。"""
    cards = []
    for bx, by, *_ in blue_boxes:
        x, y = (91 if bx < 360 else 367), by - 42
        if abs(bx - x - 140) > 3 or not 456 <= y <= 1056:
            continue
        # 底部露出姓名和碎片的半卡可用于跨页拼接，不能点击。
        if area(image, (x-1, y+6, 6, 95), *CYAN) < 210:
            continue
        label = cv2.inRange(image[y+2:y+31, x+6:x+255], (176,)*3, (255,)*3)
        if not cv2.countNonZero(label):
            continue
        shard = image[y+45:y+103, x+39:x+97].copy()
        full = y + 190 <= 1155
        gold = area(image, (x+11, y+139, 115, 42), (232, 203, 45), (255, 242, 90))
        cards.append(Member(x, y, label, shard, full and gold >= 3200))
    return tuple(sorted(cards, key=lambda card: (round(card.y / 5), card.x)))


def list_end_visible(image, cards, own=False) -> bool:
    """末行下方还露出青框时不能判到底，即便那张卡的蓝星尚未进入视野。"""
    if cards:
        return cards[-1].y + 190 <= 1155 and area(image, (90, 1130, 540, 22), *CYAN) < 80
    # 本人占首屏左上角。必须同时排除右列及本人下方的卡片才能确认空名单。
    return (own and area(image, (366, 468, 265, 678), *CYAN) < 210
            and area(image, (90, 660, 265, 486), *CYAN) < 210)


def same_window(previous, current) -> bool:
    return bool(previous) and len(previous) == len(current) and all(
        a.x == b.x and abs(a.y-b.y) <= 2 and a.same(b) for a, b in zip(previous, current)
    )


def quantities(stock: Stars, gaps: Stars, remaining: int) -> Stars:
    """优先捐库存多的颜色。一次最多按该会员当天剩余额度填满，换人后重新计算。"""
    result = [0, 0, 0]
    for i in sorted(range(3), key=lambda i: -stock[i]):
        result[i] = min(stock[i], gaps[i], remaining)
        remaining -= result[i]
    return tuple(result)


@dataclass(frozen=True)
class Preview:
    used: int
    limit: int
    progress: tuple[tuple[int, int], ...]
    pending: Stars

    def target(self, stock: Stars) -> Stars:
        gaps = tuple(goal - current for current, goal in self.progress)
        return quantities(stock, gaps, self.limit - self.used)


def preview(image, read: Reader) -> Preview | None:
    counts = counter(read)
    if not counts:
        return None
    used, total, limit = counts
    if not 0 <= used <= used + total <= limit == 6:
        return None
    rows = []
    for y in ROWS:
        row = progress_row(read, y)
        if row is None:
            return None
        rows.append(row)
    pending = tuple(n for _, n, _ in rows)
    if sum(pending) != total:
        return None
    for y, n in zip(ROWS, pending):
        minus = enabled(image, (314, y-18, 38, 36))
        bar = area(image, (362, y-10, 145, 20), (0, 170, 90), (49, 244, 170))
        if minus != bool(n) or (bar < 70 if n else bar > 30):
            return None
    return Preview(used, limit, tuple((a, b) for a, _, b in rows), pending)


def progress_row(read: Reader, y: int) -> tuple[int, int, int] | None:
    """只补读缺失结果。两次读数冲突或出现非法进度时，不能靠第三次表决通过。"""
    first = None
    for x, h in PROGRESS_WINDOWS:
        text = read((x, y - h//2, 298-x, h))
        if not text:
            continue
        row = parse_row(text)
        if row is None:
            return None
        if first is not None:
            return row if row == first else None
        first = row
    return None


def parse_row(text: str) -> tuple[int, int, int] | None:
    text = normalize("NFKC", text).replace(" ", "")
    found = re.fullmatch(r"([0-9]+)(?:\+([0-9]+))?/([0-9]+)", text)
    if found:
        current, extra, goal = map(int, found.groups("0"))
        if goal > 0 and current + extra <= goal:
            return current, extra, goal
    return None


@dataclass
class Wishes:
    stock: Stars | None = None
    member: Member | None = None
    expected: Preview | None = None
    visited: list[Member] = field(default_factory=list)
    previous: tuple[Member, ...] = ()
    unchanged: int = 0

    def list_step(self, step, stock, cards, end_visible=False):
        if self.member is not None:
            return None
        if stock is None or (self.stock is not None and stock != self.stock):
            return None
        if stock == ZERO:
            return HIT if step == "Done" else None
        if not cards:
            return HIT if end_visible and not self.previous and step == "Done" else None
        # 滑动后至少要有一张原卡仍可识别。半卡可作接缝，但必须完整露出才会打开。
        if self.previous and not any(
            a.x == b.x and b.y <= a.y + 2 and a.same(b) for a in self.previous for b in cards
        ):
            return None
        target = next((c for c in cards if c.available and not any(c.same(v) for v in self.visited)), None)
        if target:
            if step != "Pick":
                return None
            self.stock, self.member = stock, target
            return target.button
        # 两次滑动均返回相同的末行内容，且最后一行确实完整。半卡不作为到底证据。
        same = same_window(self.previous, cards)
        if same and self.unchanged and end_visible:
            return HIT if step == "Done" else None
        if step == "Scroll":
            self.previous, self.unchanged = cards, int(same)
            return HIT
        return None

    def panel_step(self, step, image, read):
        if not self.member or self.stock is None or not self.member.in_panel(image):
            return None
        if step == "Ready" and not self.expected:
            return None
        if step == "Skip" and self.expected:
            return None
        view = preview(image, read)
        if view is None or stock_counts(image, read) != self.stock:
            return None
        if self.expected is None:
            if view.pending != ZERO or not matches_rows(image, ZERO):
                return None
        elif self.expected != view:
            return None
        wanted = view.target(self.stock)
        if wanted == ZERO:
            return HIT if step == "Skip" else None
        if view.pending == wanted:
            return HIT if step == "Ready" else None
        if step != "Add":
            return None
        i = next(i for i in sorted(range(3), key=lambda i: -self.stock[i]) if wanted[i] != view.pending[i])
        button = PLUS[i] if wanted[i] == 1 else MAXIMUM[i]
        if not enabled(image, button):
            return None
        pending = list(view.pending)
        pending[i] = wanted[i]
        self.expected = replace(view, pending=tuple(pending))
        return button

    def returned(self, stock, submitted):
        if not self.member or self.stock is None:
            return None
        if not submitted and self.expected is not None:
            return None
        if submitted and (not self.expected or self.expected.pending != self.expected.target(self.stock)):
            return None
        amounts = self.expected.pending if submitted else ZERO
        remaining = tuple(s - n for s, n in zip(self.stock, amounts))
        if stock != remaining:
            return None
        self.visited.append(self.member)
        self.stock, self.member, self.expected = remaining, None, None
        self.previous, self.unchanged = (), 0
        return HIT

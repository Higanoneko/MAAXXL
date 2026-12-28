"""只读任务进度。用标题 ID 和进度拼接多页，首尾都要独立复核。"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
import unicodedata

from utils.game_day import server_day
from utils.game_text import BASE, LANGUAGES

TABLE = BASE / "i18n/quests.csv"
PERIODS = {"Daily": 10000, "Weekly": 11000}


def normalize(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum())


@lru_cache(maxsize=2)
def titles(path: Path = TABLE):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames != ["id", *LANGUAGES]:
            raise ValueError("任务名称表缺少五语列")
        result = {}
        for row in reader:
            key = int(row["id"])
            if key in result or None in row or any(not (row[lang] or "").strip() for lang in LANGUAGES):
                raise ValueError(f"任务名称 {key} 缺译文或重复")
            result[key] = {lang: row[lang] for lang in LANGUAGES}
    if result.keys() != {base + i for base in PERIODS.values() for i in range(1, 16)}:
        raise ValueError("任务名称表的任务编号与五语取证不一致")
    return result


@lru_cache(maxsize=4)
def terms(period: str, korean: bool):
    return tuple((key, lang, normalize(label))
                 for key, translations in titles().items() if 0 < key - PERIODS[period] <= 15
                 for lang, label in translations.items() if (lang == "ko_KR") == korean)


@lru_cache(maxsize=2)
def mixed_chinese(period: str):
    # 取证 40。OCR 偶尔将繁体标题的单字转简，如「進行召唤1次」。
    # 只对同一 ID、等长的简繁原文逐位取值，不做跨任务替换。
    return tuple((key, normalize(row["zh_CN"]), normalize(row["zh_TW"]))
                 for key, row in titles().items() if 0 < key - PERIODS[period] <= 15)


def match_title(period: str, text: str, korean: bool) -> tuple[int, str] | None:
    """相似度只用于只读进度。它不授权点击、领取或消耗资源。"""
    value = normalize(text)
    if not value:
        return None
    if not korean:
        chinese = [(key, "zh_CN" if value == cn else "zh_TW")
                   for key, cn, tw in mixed_chinese(period)
                   if len(cn) == len(tw) == len(value) and
                   all(letter in (a, b) for letter, a, b in zip(value, cn, tw))]
        if len(chinese) == 1:
            return chinese[0]
    scores = {}
    for key, lang, target in terms(period, korean):
        score = SequenceMatcher(None, value, target, autojunk=False).ratio()
        if key not in scores or score > scores[key][0]:
            scores[key] = score, lang
    best, runner = sorted(scores, key=lambda k: scores[k][0], reverse=True)[:2]
    score, lang = scores[best]
    if score < 0.86 or score - scores[runner][0] < 0.07:
        return None
    return best, lang


@dataclass(frozen=True)
class Progress:
    key: int
    current: int
    goal: int
    status: str
    locale: str = field(compare=False)
    exact_title: bool = field(default=False, compare=False)

    def report(self) -> dict:
        return {"id": self.key, "name": titles()[self.key][self.locale], "current": self.current,
                "goal": self.goal, "status": self.status}


@dataclass(frozen=True)
class Page:
    rows: tuple[Progress, ...]
    bars: tuple[int, ...]

    def stable(self, other: Page | None) -> bool:
        return (other is not None and self.rows == other.rows and len(self.bars) == len(other.bars)
                and all(abs(a-b) <= 2 for a, b in zip(self.bars, other.bars)))


@dataclass
class Survey:
    day: str = field(default_factory=server_day)
    previous: Page | None = None
    rows: tuple[Progress, ...] = ()
    finished: bool = False

    def scan(self, page: Page) -> str:
        if self.day != server_day() or self.finished:
            raise ValueError("任务进度扫描已结束或跨日")
        if (not page.rows or len(page.rows) != len(page.bars)
                or len(set(r.key for r in page.rows)) != len(page.rows)
                or any(not 169 <= b-a <= 174 for a, b in zip(page.bars, page.bars[1:]))):
            raise ValueError("任务进度存在重名或缺行")
        previous = self.previous
        stable = page.stable(previous)
        self.previous = page
        if not self.rows:
            if not stable:
                return "Up"
            if abs(page.bars[0] - 456) > 3:
                raise ValueError("尚未回到任务列表顶部")
            self.rows = page.rows
            return "Down"
        if stable:
            if abs(page.bars[-1] - 898) > 4:
                raise ValueError("末项位置不符，不能确认列表已到底")
            self.finished = True
            return "Done"
        # 末次滑动可能仅把同一组末项向上推到边界。再滑一次核实内容和位置。
        overlap = [k for k in range(1, len(page.rows) + 1) if self.rows[-k:] == page.rows[:k]]
        if len(overlap) != 1:
            raise ValueError("任务进度翻页没有唯一重叠")
        k = overlap[0]
        if previous is None or k > len(previous.rows) or page.bars[0] >= previous.bars[-k] - 2:
            raise ValueError("任务列表没有向下推进")
        merged = self.rows + page.rows[k:]
        if len({r.key for r in merged}) != len(merged):
            raise ValueError("任务状态改变或翻页顺序异常")
        self.rows = merged
        return "Down"

    def summary(self, period: str, *, completed: bool = False) -> str:
        if not self.finished:
            raise ValueError("任务表未复核")
        claimed = sum(row.status == "claimed" for row in self.rows)
        ready = sum(row.status == "claimable" for row in self.rows)
        # 简繁部分标题相同，改用同一清单中有区别的行确定报告语言。
        counts = Counter(row.locale for row in self.rows
                         if row.locale != "zh_CN" or titles()[row.key]["zh_CN"] != titles()[row.key]["zh_TW"])
        locale = counts.most_common(1)[0][0] if counts else "zh_CN"
        todo = [f"{titles()[row.key][locale]} ({row.current}/{row.goal})"
                for row in self.rows if row.status == "pending"]
        labels, line, separator = SUMMARY[locale]
        name = labels[{"Daily": 0, "Weekly": 1}[period]]
        result = line.format(name, len(self.rows), claimed, ready, len(todo))
        if completed:
            result = OPTIONAL[locale] + "\n" + result
        return result + ("\n" + separator.join(todo) if todo else "")


SUMMARY = {
    "zh_CN": (("每日", "每周"), "{0}任务共 {1} 项，已领 {2}，可领 {3}，未完成 {4} 项", "、"),
    "zh_TW": (("每日", "每週"), "{0}任務共 {1} 項，已領 {2}，可領 {3}，未完成 {4} 項", "、"),
    "en_US": (("Daily", "Weekly"), "{0} missions {1} total, {2} claimed, {3} ready, {4} unfinished", ", "),
    "ja_JP": (("デイリー", "ウィークリー"), "{0}任務 全{1}件、受取済み{2}件、受取可能{3}件、未達成{4}件", "、"),
    "ko_KR": (("일일", "주간"), "{0} 임무 총 {1}개, 수령 완료 {2}개, 수령 가능 {3}개, 미완료 {4}개", ", "),
}


OPTIONAL = {
    "zh_CN": "活跃度已满，余下任务可选",
    "zh_TW": "活躍度已滿，其餘任務可選",
    "en_US": "Activity goal complete. Remaining missions are optional.",
    "ja_JP": "活躍度達成済み。残りの任務は任意です。",
    "ko_KR": "활동도 목표 달성. 나머지 임무는 선택 사항입니다.",
}

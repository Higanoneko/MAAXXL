"""随资源分发的只读打工索引。只识别已看到的卡，不保存账号资料。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
import csv
from pathlib import Path
import re
import unicodedata

import cv2
import numpy as np

from utils.paths import RESOURCE_BASE

from .offers import CLASSES, ELEMENTS, WORK_RARITIES
from .picker_vision import Card

SOURCE = RESOURCE_BASE / "data/work_crew.csv"
SKINS = SOURCE.with_name("work_skins.csv")
TITLES = RESOURCE_BASE / "i18n/work_titles.csv"
# 实拍空队标题、职业和头像的联合标定见 tools.measure.work_crew。
TITLE_ROI = (129, 459, 462, 50)
# tools.measure.work_crew 的 409 次 M/L 实拍。最远正例 96，跨角色最近 119。
# 取二者中点，避免徽章误读后唯一候选凭宽松的默认装距离被认领。
MAX_DISTANCE = 107
MIN_GAP = 24
CATEGORIES = frozenset(("survey", "tasting", "sparring", "fair", "other"))


@dataclass(frozen=True, slots=True)
class Profile:
    id: int
    specialty: str | None
    portrait: int
    rarity: str
    role: str
    element: str
    skins: tuple[tuple[int, int], ...] = ()

    def distance(self, vector: int) -> int:
        """先合并同一人的所有外观。相同或相近的卡面不影响角色间的分差。"""
        best = (self.portrait ^ vector).bit_count()
        for _, face in self.skins:
            best = min(best, (face ^ vector).bit_count())
        return best

    @property
    def sticker_only(self) -> bool:
        # 静态技能组中，无专属任务的伙伴有四个通用贴纸被动，其他伙伴只有一个。
        return self.specialty is None


def title_key(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    text = re.sub(r"lv\.?\s*[0-9]+\s*$", "", text)
    return "".join(c for c in text if c.isalnum())


def fingerprint(area: np.ndarray) -> int:
    image = cv2.resize(area, (12, 16), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.int16)
    bits = np.r_[np.diff(gray, axis=1).ravel() > 0, np.diff(gray, axis=0).ravel() > 0]
    return int.from_bytes(np.packbits(bits).tobytes(), "big")


@dataclass(frozen=True, slots=True)
class Catalog:
    members: tuple[Profile, ...]
    titles: dict[str, str]

    def classify(self, name: str) -> str | None:
        return self.titles.get(title_key(name))

    def scores(self, card: Card) -> list[tuple[int, int, Profile]]:
        m = card.member
        if m.rarity not in WORK_RARITIES or not m.element or not m.role:
            return []
        vector = fingerprint(card.portrait)
        return sorted((ref.distance(vector), ref.id, ref)
                      for ref in self.members
                      if (ref.rarity, ref.element, ref.role) == (m.rarity, m.element, m.role))

    def identify(self, card: Card) -> Profile | None:
        hits = self.scores(card)
        if not hits or hits[0][0] > MAX_DISTANCE:
            return None
        if len(hits) > 1 and hits[1][0] - hits[0][0] < MIN_GAP:
            return None
        return hits[0][2]


def _records(path: Path, fields: tuple[str, ...]):
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != list(fields):
            raise ValueError(f"打工表列名不符 {path.name}")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"打工表行缺项 {path.name}")
            yield row


def _with_skins(rows: list[Profile], path: Path) -> tuple[Profile, ...]:
    owners = {m.portrait: m.id for m in rows}
    skins: dict[int, dict[int, int]] = {m.id: {} for m in rows}
    for row in _records(path, ("id", "skin", "portrait")):
        if (not re.fullmatch("[1-9][0-9]{4}", row["id"]) or not re.fullmatch("[1-9][0-9]*", row["skin"])
                or not re.fullmatch("[0-9a-f]{89}0", row["portrait"])):
            raise ValueError("换装索引行无效")
        uid, skin, face = int(row["id"]), int(row["skin"]), int(row["portrait"], 16)
        if uid not in skins or skin in skins[uid] or owners.setdefault(face, uid) != uid:
            raise ValueError("换装索引存在未知伙伴、重复编号或跨角色指纹冲突")
        skins[uid][skin] = face
    if not all(skins.values()):
        raise ValueError("打工伙伴缺少换装索引")
    return tuple(replace(m, skins=tuple(sorted(skins[m.id].items()))) for m in rows)


def load_catalog(path: Path, title_path: Path = TITLES) -> Catalog:
    titles = {}
    langs = ("zh_CN", "zh_TW", "en_US", "ja_JP", "ko_KR")
    for row in _records(title_path, ("category", *langs)):
        category = row["category"]
        for lang in langs:
            key = title_key(row[lang])
            if not key or titles.setdefault(key, category) != category:
                raise ValueError("打工标题分类冲突")
    if set(titles.values()) != CATEGORIES:
        raise ValueError("打工类别缺失或重复")
    rows = []
    for row in _records(path, ("id", "rarity", "role", "element", "specialty", "portrait")):
        if (row["rarity"] not in WORK_RARITIES or row["role"] not in CLASSES
                or row["element"] not in ELEMENTS or not re.fullmatch("[1-9][0-9]{4}", row["id"])
                or row["specialty"] and row["specialty"] not in CATEGORIES - {"other"}
                or not re.fullmatch("[0-9a-f]{89}0", row["portrait"])):
            raise ValueError("角色索引行无效")
        rows.append(Profile(int(row["id"]), row["specialty"] or None, int(row["portrait"], 16),
                            row["rarity"], row["role"], row["element"]))
    if (not rows or len({m.id for m in rows}) != len(rows)
            or len({m.portrait for m in rows}) != len(rows)):
        raise ValueError("角色索引缺失或重复")
    return Catalog(_with_skins(rows, path.with_name(SKINS.name)), titles)


@lru_cache(maxsize=1)
def catalog() -> Catalog:
    return load_catalog(SOURCE)


def read_category(read) -> str | None:
    data = catalog()
    for model in ("", "ko_kr"):
        if found := data.classify(read(TITLE_ROI, model)):
            return found
    return None

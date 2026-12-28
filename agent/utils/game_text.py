"""游戏画面里的 OCR 和带字贴图。与客户端界面语言、系统语言无关。"""

from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = (ROOT if (ROOT / "interface.json").is_file() else ROOT / "assets") / "resource/base"
TABLE = BASE / "i18n/recognition.csv"
LANGUAGES = {"zh_CN": "name_cn", "zh_TW": "name_tw", "en_US": "name_en",
             "ja_JP": "name_jp", "ko_KR": "name_kr"}
COLUMNS = ("shared", *LANGUAGES)
KOREAN_MODEL = "ko_kr"


def read_rows(path: Path = TABLE):
    with path.open(encoding="utf-8-sig", newline="") as source:
        rows = csv.DictReader(source)
        if rows.fieldnames != ["kind", "key", *COLUMNS, "evidence"]:
            raise ValueError(f"{path} 语言列不完整")
        for row in rows:
            if (None in row or None in row.values() or not row["key"] or not row["evidence"]
                    or not any(row[column] for column in COLUMNS)):
                raise ValueError(f"{path}:{rows.line_num} 缺识别项或证据")
            yield row


def collect_variants(rows) -> dict[tuple[str, str], tuple[str, ...]]:
    """共享项和各语言实测项取有序并集。空白格不参与识别，不推测游戏译文。"""
    entries: dict[tuple[str, str], list[str]] = {}
    for row in rows:
        labels = entries.setdefault((row["kind"], row["key"]), [])
        for column in COLUMNS:
            if (value := row[column]) and value not in labels:
                labels.append(value)
    return {key: tuple(labels) for key, labels in entries.items()}


def variants(path: Path = TABLE) -> dict[tuple[str, str], tuple[str, ...]]:
    return collect_variants(read_rows(path))


def localized(kind: str, key: str, locale: str) -> str:
    """单模型匹配只加载相应的语言列，缺少词条时拒绝退化成空正则。"""
    if locale not in LANGUAGES:
        raise ValueError(f"未知游戏语言 {locale}")
    matches = [r[locale] for r in read_rows() if (r["kind"], r["key"]) == (kind, key)]
    if len(matches) != 1 or not matches[0]:
        raise ValueError(f"{kind}/{key} 缺少唯一的 {locale} 词条")
    return matches[0]

"""用极小的假表测试 Unity 文本联结，再与已筛选的五语实拍依据逐项对照。"""

import csv
import json
import re
from copy import deepcopy
from pathlib import Path

import pytest

from tools.extract_game_labels import LANGUAGES, SOURCES, bundles, translation_rows, work_rows
from utils.game_text import BASE, LANGUAGES as COLUMNS, read_rows


ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "tests/fixtures/i18n/labels.csv"


def tables():
    shared = {"m_Entries": [{"m_Key": "552", "m_Id": 42}, {"m_Key": "564", "m_Id": 20}]}
    return [shared, *(
        {"m_LocaleId": {"m_Code": code}, "m_TableData": [
            {"m_Id": 20, "m_Localized": "region-" + code},
            {"m_Id": 42, "m_Localized": "proxy-" + code},
        ]} for code in LANGUAGES
    )]


def test_join_by_id_in_any_order():
    rows = list(translation_rows(reversed(tables()), "initial"))
    assert [r["id"] for r in rows] == ["552", "564"]
    for code, name in LANGUAGES.items():
        assert [r[name] for r in rows] == ["proxy-" + code, "region-" + code]


@pytest.mark.parametrize(("change", "error"), [
    (lambda a: a.pop(), "缺少"),
    (lambda a: a[-1]["m_TableData"].pop(), "缺少"),
    (lambda a: a[-1]["m_TableData"][0].update(m_Localized=""), "缺少"),
    (lambda a: a.append(deepcopy(a[-1])), "语言重复"),
    (lambda a: a[0]["m_Entries"][0].update(m_Id=20), "共享 ID 重复"),
    (lambda a: a[0]["m_Entries"][0].update(m_Key="564"), "共享键重复"),
    (lambda a: a[1]["m_TableData"][0].update(m_Id=42), "译文 ID 重复"),
])
def test_incomplete_or_ambiguous_text_is_not_exported(change, error):
    source = tables()
    change(source)
    with pytest.raises(ValueError, match=error):
        list(translation_rows(source, "initial"))


def test_only_current_bundles(tmp_path):
    path = tmp_path / "index.json"
    names = ["localization-remote-string_assets_" + locale + "_" + "a" * 32 + ".bundle"
             for locale in ["", *("locale-" + code.lower() for code in LANGUAGES)]]

    def select(files):
        path.write_text(json.dumps({"m_InternalIds": ["ignore", *("path/" + x for x in files)]}))
        return bundles(path)

    assert select(names + names) == sorted(names)
    with pytest.raises(ValueError, match="缺少"):
        select(names[1:])
    with pytest.raises(ValueError, match="重复"):
        select(names + [names[-1].replace("a" * 32, "b" * 32)])


def test_all_extracted_recognition_patterns_and_item_names():
    with EVIDENCE.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    actual = {row["key"]: row for row in rows}
    keys = {(section, key, name) for section, (_, fields) in SOURCES.items()
            for key, name in fields.items()}
    assert len(rows) == len(actual) == len(keys)
    assert {(r["section"], r["id"], r["key"]) for r in rows} == keys
    assert all(row[language] for language in COLUMNS for row in rows)
    # 这四项以实拍的共享字样为准，SKIP 按钮不显示通用菜单中的“跳过”。
    literals = {"StartupTapText", "StartupResourceVersion", "StartupSslMessage", "StorySkipLatin"}
    for row in read_rows():
        if row["kind"] not in ("ocr", "text") or row["key"] in literals:
            continue
        key = {
            "BattleEventTicket": "quests", "EventFarmCancelLabel": "cancel",
            "PassUpperLabel": "PassClaim", "PassLowerLabel": "PassClaim",
            "PassUpperClaimed": "PassClaimed", "PassLowerClaimed": "PassClaimed",
        }.get(row["key"], row["key"])
        for lang in COLUMNS:
            literal = actual[key][lang]
            if key in ("SessionCleanNotice", "SessionBondLevel"):
                literal = literal.replace("{0}", "15" if key == "SessionCleanNotice" else "3")
            assert re.search(row[lang] or row["shared"], literal), (key, lang)
    with (BASE / "image/market/items/items.multilingual.filtered.csv").open(
        encoding="utf-8-sig", newline=""
    ) as f:
        products = [tuple(row[col] for col in COLUMNS.values()) for row in csv.DictReader(f)]
    assert len(products) == 32
    assert sorted(products) == sorted(tuple(row[col] for col in COLUMNS)
                                      for row in rows if row["section"] == "items")


def test_dispatch_conditions_and_login_timeout_are_exact_common_subsets():
    with EVIDENCE.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    with (BASE / "i18n/work.csv").open(encoding="utf-8-sig", newline="") as f:
        assert list(csv.DictReader(f)) == list(work_rows(rows))
    with (EVIDENCE.parent / "timeout-labels.csv").open(encoding="utf-8-sig", newline="") as f:
        timeout, = csv.DictReader(f)
    original, = (row for row in rows if row["key"] == "StartupTimeoutMessage")
    assert original["section"] == timeout["table"] == "common" and original["id"] == timeout["id"] == "605"
    assert all(timeout[locale] == original[col] for locale, col in LANGUAGES.items())


def test_quest_titles_are_the_exact_mission_subset():
    from quests.audit import titles

    with EVIDENCE.open(encoding="utf-8-sig", newline="") as f:
        subset = {int(row["id"]): {lang: row[lang] for lang in COLUMNS}
                  for row in csv.DictReader(f) if row["section"] == "missions"}
    assert len(subset) == 30
    assert titles() == subset


@pytest.mark.parametrize("bad", ["missing", "duplicate", "empty", "extra", "columns"])
def test_quest_titles_require_exact_ids_and_five_languages(tmp_path, bad):
    from quests.audit import TABLE, titles

    entries = TABLE.read_text(encoding="utf-8-sig").splitlines()
    if bad == "missing":
        entries.pop()
    if bad == "duplicate":
        entries.append(entries[1])
    if bad == "empty":
        entries[1] = entries[1].rsplit(",", 1)[0] + ","
    if bad == "extra":
        entries[2] += ",extra"
    if bad == "columns":
        entries[0] = entries[0].replace("ko_KR", "de_DE")
    path = tmp_path / "bad.csv"
    path.write_text("\n".join(entries), encoding="utf-8")
    with pytest.raises(ValueError):
        titles(path)

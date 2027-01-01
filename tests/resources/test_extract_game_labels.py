"""从随仓库提供的五语子表复核识别词、派遣条件和任务标题。"""

import csv
import hashlib
import json
import re

import pytest

from tests import ROOT
from utils.game_text import LANGUAGES as COLUMNS, read_rows
from utils.paths import RESOURCE_BASE

EVIDENCE = ROOT / "tests/fixtures/i18n/labels.csv"
LANGUAGES = dict(zip(("zh-CN", "zh-TW", "en", "ja-JP", "ko-KR"), COLUMNS, strict=True))


def test_all_extracted_recognition_patterns_and_item_names():
    with EVIDENCE.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    actual = {row["key"]: row for row in rows}
    assert len(rows) == len(actual) == len({(r["section"], r["id"]) for r in rows}) == 150
    # 含活动市集的五档自选包与古币。多行文本不按文件行数计数。
    keys = sorted((r["section"], r["id"], r["key"]) for r in rows)
    digest = hashlib.sha256(json.dumps(keys, ensure_ascii=False).encode()).hexdigest()
    assert digest == "444a86ba7d93d0312490e965c571dead2ad414cfd83c565e75b863dff683fac5"
    assert all(row[language] for language in COLUMNS for row in rows)
    # 登录活动的倒计时来自另行提取的通用文字表。标题直接核对各语言共用的实拍文字。
    with (EVIDENCE.parent / "event-login.csv").open(encoding="utf-8-sig", newline="") as f:
        days, = csv.DictReader(f)
    assert (days["section"], days["id"], days["key"]) == ("common", "300", "EventLoginDays")
    assert days["key"] not in actual
    actual[days["key"]] = days
    values = {"EventLoginDays": "12", "SessionCleanNotice": "15", "SessionBondLevel": "3"}
    # 这四项以实拍的共享字样为准，SKIP 按钮不显示通用菜单中的“跳过”。
    literals = {"StartupTapText", "StartupResourceVersion", "StartupSslMessage", "StorySkipLatin"}
    for row in read_rows():
        if row["kind"] not in ("ocr", "text") or row["key"] in literals:
            continue
        if row["key"] == "EventLoginHeader":
            assert re.fullmatch(row["shared"], "EVENT")
            assert not any(row[lang] for lang in COLUMNS)
            continue
        key = {
            "BattleEventTicket": "quests", "EventMarketLabel": "market", "EventMarketLightLabel": "market",
            "EventFarmCancelLabel": "cancel",
            "PassUpperLabel": "PassClaim", "PassLowerLabel": "PassClaim",
            "PassUpperClaimed": "PassClaimed", "PassLowerClaimed": "PassClaimed",
        }.get(row["key"], row["key"])
        for lang in COLUMNS:
            literal = actual[key][lang]
            if key in values:
                literal = literal.replace("{0}", values[key])
            assert re.search(row[lang] or row["shared"], literal), (key, lang)
    products = []
    for group in ("items", "event"):
        with (RESOURCE_BASE / "image/market" / group / "items.multilingual.filtered.csv").open(
            encoding="utf-8-sig", newline=""
        ) as f:
            products.extend(tuple(row[col] for col in COLUMNS.values()) for row in csv.DictReader(f))
    assert len(products) == 38
    assert sorted(products) == sorted(tuple(row[col] for col in COLUMNS)
                                      for row in rows if row["section"] == "items")


def test_dispatch_conditions_and_login_timeout_are_exact_common_subsets():
    with EVIDENCE.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    with (RESOURCE_BASE / "i18n/work.csv").open(encoding="utf-8-sig", newline="") as f:
        expected = [{"id": r["id"], "kind": r["key"].split(".")[1], **{lang: r[lang] for lang in COLUMNS}}
                    for r in rows if r["section"] == "common" and r["key"].startswith("WorkCondition.")]
        assert len(expected) == 14
        assert list(csv.DictReader(f)) == expected
    with (EVIDENCE.parent / "timeout-labels.csv").open(encoding="utf-8-sig", newline="") as f:
        timeout, = csv.DictReader(f)
    original, = (row for row in rows if row["key"] == "StartupTimeoutMessage")
    assert original["section"] == timeout["table"] == "common" and original["id"] == timeout["id"] == "605"
    assert all(timeout[locale] == original[col] for locale, col in LANGUAGES.items())


@pytest.mark.parametrize("bad", ["missing", "duplicate", "empty", "extra", "columns"])
def test_quest_titles_require_exact_ids_and_five_languages(tmp_path, bad):
    from tools.measure.progress.audit import titles

    with EVIDENCE.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        entries = [next(reader), *(row for row in reader if row[0] == "missions")]
    if bad == "missing":
        entries.pop()
    if bad == "duplicate":
        entries.append(entries[1])
    if bad == "empty":
        entries[1][-1] = ""
    if bad == "extra":
        entries[2].append("extra")
    if bad == "columns":
        entries[0][-1] = "de_DE"
    path = tmp_path / "bad.csv"
    with path.open("w", encoding="utf-8", newline="") as f:
        csv.writer(f).writerows(entries)
    with pytest.raises(ValueError):
        titles(path)

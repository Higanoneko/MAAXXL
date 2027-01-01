"""客户端五语、预设和消费提醒须与游戏术语保持一致。"""

from __future__ import annotations

import csv
from copy import deepcopy
from pathlib import Path
import json
import re
import shutil

import jsonc
import pytest

from tools.check_interface_i18n import ASSETS, LANGUAGE_FILES, LOCALES, fields, focus_fields, shard_role_name, validate


PI = jsonc.loads((ASSETS / "interface.json").read_text(encoding="utf-8"))
LABELS = ASSETS.parent / "tests/fixtures/i18n/labels.csv"


@pytest.mark.parametrize(("locale", "ident", "name"), [
    ("zh_cn", "10445", "赤月的代号B"),
    ("zh_tw", "10445", "赤月的代號B"),
    ("en_us", "10406", "Léo von Narcis"),
    ("ja_jp", "10423", "五峰山君イ・テホ"),
    ("ko_kr", "10419", "오렘"),
    ("ko_kr", "10445", "적월의 코드B"),
])
def test_shard_icons_use_character_names(locale, ident, name):
    table = ASSETS / "resource/base/image/market/fragment/items.multilingual.filtered.csv"
    with table.open(encoding="utf-8-sig", newline="") as source:
        row = next(item for item in csv.DictReader(source) if item["id"] == ident)
    texts = json.loads((ASSETS / LANGUAGE_FILES[locale]).read_text(encoding="utf-8"))
    assert texts[f"shard.{ident}"] == shard_role_name(row, locale) == name


def test_all_visible_fields_are_localized_and_ids_stay_stable():
    catalogs = validate(ASSETS, PI)
    assert set(PI["languages"]) == set(LOCALES)
    assert len(catalogs) == 5
    referenced = {key[1:] for _, key in (*fields(PI), *focus_fields())}
    assert referenced == set(catalogs["zh_cn"])
    for group in ("controller", "resource", "group", "task", "preset"):
        for locale, translations in catalogs.items():
            titles = [translations[item["label"][1:]] for item in PI[group]]
            assert len(titles) == len(set(titles)), (locale, group)
    for lang, language in catalogs.items():
        for name, option in PI["option"].items():
            case_labels = [language[c["label"][1:]] for c in option.get("cases", [])]
            assert len(case_labels) == len(set(case_labels)), (name, lang)
        for task in PI["task"]:
            assert task["label"] == f"$task.{task['entry']}.label" and not task["name"].startswith("$")
            assert not any(name.startswith("$") for name in task.get("option", []))
    with LABELS.open(encoding="utf-8-sig", newline="") as stream:
        source = {r["key"]: r for r in csv.DictReader(stream)}
    for key in catalogs["zh_cn"]:
        if key.startswith("game."):
            game = source[key[5:]]
            for lang, language in catalogs.items():
                left, right = lang.split("_")
                assert language[key] == game[f"{left}_{right.upper()}"]


@pytest.mark.parametrize("language", LOCALES)
def test_user_can_read_resource_costs_in_each_language(language):
    catalogs = validate()
    texts = catalogs[language]
    gem = texts["game.item.2"]
    # 虹石的消耗与禁止消耗说明都应能从游戏中的货币名称查到。
    references = {
        key for words in catalogs.values() for key, value in words.items()
        if key.endswith(".description") and words["game.item.2"] in value
    }
    assert {"task.SessionDaily.description", "task.SessionXP.description", "option.xpTickets.description",
            "option.useDrinks.description", "option.discountBuy.description", "task.DailyMarket.description",
            "option.dailyTickets.description"} <= references
    for key in sorted(references):
        assert gem in texts[key], (language, key, gem)
    assert "PLAY" in texts["task.SessionXP.description"]
    assert all(delta not in texts["option.useDrinks.description"] for delta in ("+10", "+60"))
    assert len({texts[f"case.{key}"] for key in ("smallFirst", "largeFirst", "keepDrink")}) == 3
    assert "2" in texts["option.drinkOrder.description"] and "2" in texts["focus.StoryPotionWait"]
    assert {"120", "6", "3"} <= set(re.findall(r"\d+", texts["preset.daily.description"]))
    assert "20" in texts["case.roll"] and "180" in texts["case.roll"]
    assert "50" in texts["case.fixed"]


def test_official_resource_is_the_only_server():
    assert PI["resource"] == [{"name": "官服", "label": "$resource.official", "path": ["./resource/base"]}]
    for variant in ([], [*PI["resource"], {**PI["resource"][0], "name": "Other"}]):
        with pytest.raises(ValueError, match="只有官服"):
            validate(pi={**PI, "resource": variant})


def test_notices_cover_each_locked_choice_and_currency_warning():
    catalogs = validate()
    refs = dict(focus_fields())
    assert refs["GachaTicketOnly"] == "$focus.GachaTicketOnly"
    assert "GachaDrawConfirmed" not in refs
    for lang, texts in catalogs.items():
        for category in ("工坊分类", "健身分类"):
            for case in PI["option"][category]["cases"][1:]:
                _, locked = next(iter(case["pipeline_override"].values()))["next"]
                label = texts[case["label"][1:]]
                message = texts[refs[locked][1:]]
                assert label in message or (lang == "zh_cn" and case["name"] in message)
        for name in ("SessionXP", "SessionXPGem", "SessionDailyGem",
                     "BattleRefillCancel", "GemDialogCancel"):
            assert texts["game.item.2"] in texts[refs[name][1:]]


@pytest.mark.parametrize("bad", ["language", "missing", "empty", "duplicate", "literal", "extra", "unsafe", "no_ref",
                                 "notice_raw", "notice_missing", "notice_alias"])
def test_bad_translations_block_validation(tmp_path, bad):
    shutil.copytree(ASSETS / "i18n", tmp_path / "i18n")
    pipeline = Path("resource/base/pipeline")
    shutil.copytree(ASSETS / pipeline, tmp_path / pipeline)
    validate(tmp_path, PI)
    pi = deepcopy(PI)
    path = tmp_path / LANGUAGE_FILES["ko_kr"]
    texts = json.loads(path.read_text(encoding="utf-8"))
    key = "task.SessionXP.description"
    if bad == "language":
        del pi["languages"]["ko_kr"]
    elif bad == "unsafe":
        pi["languages"]["ko_kr"] = "../other.json"
    elif bad == "missing":
        del texts[key]
    elif bad == "empty":
        texts[key] = " "
    elif bad == "literal":
        pi["task"][0]["label"] = "手动写入的文字"
    elif bad == "no_ref":
        del pi["task"][0]["label"]
    elif bad == "notice_missing":
        del texts["focus.GachaTicketOnly"]
    elif bad in ("notice_raw", "notice_alias"):
        target = tmp_path / pipeline / "rewards/free_gacha.json"
        value = "今日已抽取" if bad == "notice_raw" else "$focus.InvalidName"
        target.write_text(target.read_text(encoding="utf-8").replace("$focus.GachaTicketOnly", value), encoding="utf-8")
    elif bad == "extra":
        texts["extra"] = "extra"
    source = json.dumps(texts)
    if bad == "duplicate":
        source = '{"' + key + '": "duplicate", ' + source[1:]
    path.write_text(source, encoding="utf-8")
    with pytest.raises(ValueError):
        validate(tmp_path, pi)

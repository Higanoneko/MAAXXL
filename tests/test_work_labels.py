"""多语言条件和可见奖励层级。干净检出无需私人截图即可复核。"""
import csv
from pathlib import Path

import pytest

from utils.game_text import LANGUAGES
from work.offers import CLASSES, ELEMENTS, RARITIES, Requirement
from work.readouts import parse_condition

WORDS = Path(__file__).resolve().parents[1] / "assets/resource/base/i18n/work.csv"


def test_all_game_conditions_in_all_five_locales():
    with WORDS.open(encoding="utf8") as file:
        rows = list(csv.DictReader(file))
    assert [r["id"] for r in rows] == list(map(str, range(30008, 30022)))
    assert [r["kind"] for r in rows] == [*ELEMENTS, *CLASSES, "stars", "any", *RARITIES]
    for row in rows:
        for lang in LANGUAGES:
            content = row[lang]
            kind = row["kind"]
            text = content.format(4, 3) if kind == "stars" else content.format(3)
            expect = "four" if kind == "stars" else kind
            assert parse_condition(text) == (Requirement(expect, 3), None)
            assert parse_condition(text + "（2/3）") == (Requirement(expect, 3), 2)
            assert parse_condition(text + "(4/3)") == (Requirement(expect, 3), 4)
            assert parse_condition(text + "(2/4)") is None
            assert parse_condition(text + "???") is None


@pytest.mark.parametrize(("source", "kind"), [
    ("派遣稀有度 XXL 以上伙伴 4 名（5/4）", "XXL"),
    ("派遣稀有度 XL 以上夥伴 4 名 (5/4)", "XL"),
    ("Send 4 Buddy/Buddies of 5-star or higher (5/4)", "five"),
    ("レア度L以上の仲間を4名派遣 (5/4)", "L"),
    ("임의 동료 4명 파견 (5/4)", "any"),
])
def test_strict_star_and_rarity_thresholds(source, kind):
    assert parse_condition(source) == (Requirement(kind, 4), 5)


def test_unknown_or_invalid_thresholds_remain_unknown():
    for text in ("普通任务", "L", "派遣稀有度 XXXL 以上伙伴 3 名", "派遣 4 星以上伙伴 0 名",
                 "派遣治疗型伙伴6名", "派遣5星以上伙伴4名（9/4）", "派遣水属性伙伴4名(3/1)"):
        assert parse_condition(text) is None

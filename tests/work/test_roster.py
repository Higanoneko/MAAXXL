"""打工人员选择的可移植测试。不依赖游戏截图、设备和 OCR。"""

from dataclasses import replace
from itertools import combinations
from random import Random

import pytest

from work.offers import CLASSES, ELEMENTS, KINDS, RARITIES, Prize, Requirement, TeamInfo
from work.planner import WorkItem, shortlist
from work.roster import Candidate, choose, reserve_cost


def make(role="guard", *, yellow=True, green=True, rarity="M", element="wood"):
    return Candidate(role, element, rarity, yellow, green)


def test_green_condition_has_priority_over_dual_and_yellow():
    healers = (make("healer", green=False),) * 4 + (make("healer", yellow=False, green=False),)
    others = (make(),) * 5
    assert choose(Requirement("healer", 5), healers + others) == tuple(range(5))
    assert choose(Requirement("healer", 4), healers + others) == (0, 1, 2, 3, 5)
    assert choose(Requirement("healer", 5), healers[:4] + others) == ()
    assert choose(Requirement(None, 4), healers + others) == ()


def test_no_cross_slot_doubles_and_reserve_only_for_equal_bonus():
    required = Requirement("guard", 4)
    keep = (Requirement("healer", 5),)
    team = (make(),) * 4
    assert choose(required, (*team, make("healer"), make("fighter")), keep) == (0, 1, 2, 3, 5)
    assert choose(required, (*team, make("healer"), make("fighter", green=False)), keep) == (0, 1, 2, 3, 4)
    assert choose(required, (*team, make("healer", yellow=False), make("fighter", green=False))) == (0, 1, 2, 3, 5)
    assert choose(required, (*team, make("healer", yellow=False, green=False))) == (0, 1, 2, 3)


@pytest.mark.parametrize("high", ["XL", "XXL"])
def test_no_skill_is_awarded_to_a_high_rarity_card_even_with_conflicting_arrows(high):
    fixed = (make(),) * 3
    fallback = make("healer", rarity=high)
    assert not fallback.base and not fallback.double
    assert choose(Requirement("guard", 3), (*fixed, fallback)) == (0, 1, 2)
    assert choose(Requirement("healer", 1), (*fixed, fallback)) == (0, 1, 2, 3)
    assert choose(Requirement("healer", 1), (fallback,) * 5) == (0,)
    assert choose(Requirement("healer", 1), (fallback, make("healer", yellow=False))) == (1,)
    assert choose(Requirement("XL", 2), (fallback, fallback, make(), make())) == (0, 1, 2, 3)
    if high == "XL":
        assert not choose(Requirement("XXL", 1), (fallback,) * 2)


def test_sticker_specialists_only_win_equal_bonus_ties():
    core = (make(),) * 4
    need = Requirement("guard", 4)
    elevated = frozenset({5})
    assert choose(need, (*core, make(), make()), sticker_only=elevated) == (0, 1, 2, 3, 5)
    assert choose(need, (*core, make(), make(green=False)), sticker_only=elevated) == (0, 1, 2, 3, 4)
    assert choose(need, (*core, make(green=False), make(yellow=False)), sticker_only=elevated) == (0, 1, 2, 3, 4)


@pytest.mark.parametrize("kind", KINDS)
def test_optimum_equals_exhaustive_search(kind):
    rng = Random(731 + KINDS.index(kind))
    for _ in range(12):
        cards = tuple(Candidate(rng.choice(CLASSES), rng.choice(ELEMENTS),
                                rng.choice(RARITIES), bool(rng.randrange(2)), bool(rng.randrange(2)))
                      for _ in range(rng.randint(3, 11)))
        upcoming = (Requirement(rng.choice(KINDS), 4), Requirement("guard", 4))
        need = Requirement(kind, rng.randint(1, 5))

        def score(indices, *, cards=cards, need=need, upcoming=upcoming):
            selected = [cards[i] for i in indices]
            if sum(c.matches(kind) for c in selected) < need.count:
                return None
            boosted = [c for c in selected if c.rarity in ("M", "L") and c.yellow]
            return (sum(c.special for c in boosted), len(boosted),
                    -sum(c.rarity not in ("M", "L") for c in selected),
                    -sum(reserve_cost(c, upcoming) for c in selected), -len(selected))

        picked = choose(need, cards, upcoming)
        assert tuple(sorted(set(picked))) == picked and len(picked) <= 5
        assert score(picked) == max((value for n in range(1, 6) for subset in combinations(range(len(cards)), n)
                                     if (value := score(subset)) is not None), default=None)


def test_shortlist_reads_ties_and_includes_unknowns_then_expands_only_when_needed():
    rows = [WorkItem(str(i), item, grade=grade) for i, (item, grade) in enumerate([
        (None, "blue"), ("观光工坊入场券", "purple"), (None, None), ("征才广告", "gold"),
        ("特卖型录", "purple"), ("征才广告", "purple"), ("培欲房卡", "purple"), (None, "green"),
    ])]
    assert shortlist(rows, set(), 3) == (1, 2, 3, 4, 5)
    assert shortlist(rows, {3, 5}, 3) == (1, 2, 4, 6)
    rows[4] = replace(rows[4], status="running")
    assert shortlist(rows, {3, 5}, 2) == (1, 2, 6)
    assert not shortlist(rows, set(), 0)


def test_direct_green_evidence_required_even_for_a_perfect_score():
    prize = Prize("特卖型录", "purple", 100, 1)
    team = TeamInfo(Requirement("guard", 4), 5, 5, 5, 4, (prize, prize), True, 5)
    assert team.eligible
    for change in [dict(green=False), dict(green=None), dict(matched=3), dict(paired=None),
                   dict(paired=4), dict(extra=None), dict(members=2, base=2, extra=2, paired=2, matched=None)]:
        assert not replace(team, **change).eligible

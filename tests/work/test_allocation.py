"""联合派遣的穷举参照不调用最小费用流。"""

from itertools import product
import random

import pytest

from work.allocation import Opening, allocate
from work.offers import Prize, Requirement, STICKER
from work.roster import Candidate


def person(element, *, role="fighter", pair=False, yellow=True):
    return Candidate(role, element, "L", yellow, pair)


def job(kind, count, people, rank=(0, 0)):
    return Opening(Requirement(kind, count), rank, tuple(people))


def assigned(jobs, solution):
    return tuple(tuple(j.people[i][0] for i in ids)
                 for j, ids in zip(jobs, solution.indices, strict=True))


def test_keep_water_for_the_next_job_even_if_it_would_give_a_double_here():
    core = tuple((i, person("fire", role="guard", pair=True)) for i in range(4))
    first = job("guard", 4, (*core, (4, person("water", pair=True)), (5, person("wood", pair=True))))
    later = job("water", 1, ((4, person("water")),), (1, 0))
    pick = allocate((first, later))
    assert pick.complete and assigned((first, later), pick) == ((0, 1, 2, 3, 5), (4,))
    no_wood = job("guard", 4, first.people[:-1])
    assert assigned((no_wood, later), allocate((no_wood, later))) == ((0, 1, 2, 3), (4,))


def test_a_single_water_healer_cannot_fill_two_conditions_for_two_jobs():
    water = (1, person("water", role="healer", pair=True))
    wood = (2, person("wood", role="healer", yellow=False))
    jobs = job("healer", 1, (water, wood)), job("water", 1, (water,))
    assert assigned(jobs, allocate(jobs)) == ((2,), (1,))
    shortage = (job("healer", 1, (water,)), jobs[1])
    result = allocate(shortage)
    assert not result.complete and result.missing == (0, 1)
    assert assigned(shortage, result) == ((1,), ())


def test_high_reward_tiebreak_and_unnecessary_plain_cards():
    boosted = (1, person("wood", pair=True))
    ordinary = (2, person("wood", yellow=False))
    a = job("wood", 1, (ordinary, boosted), (4, 0))
    b = job("wood", 1, (ordinary, boosted), (1, 0))
    assert assigned((a, b), allocate((a, b))) == ((2,), (1,))
    assert allocate((a,)).indices == ((1,),)
    assert allocate(()).complete
    with pytest.raises(ValueError):
        allocate((Opening(Requirement(), (1, 0), ()),))
    with pytest.raises(ValueError):
        allocate((job("wood", 1, (boosted, boosted)),))


def test_tied_double_bonus_goes_to_stickers_before_cards_but_after_recruit_flyers():
    people = ((1, person("wood", pair=True)), (2, person("wood")))

    def opening(name):
        return job("wood", 1, people, Prize(name, "purple", None, 1).rank)

    for low, high in (("培欲房卡", STICKER), (STICKER, "征才广告")):
        jobs = opening(low), opening(high)
        assert assigned(jobs, allocate(jobs)) == ((2,), (1,))


def test_only_repeated_conditions_can_use_a_high_rarity_fallback_and_free_slots_cannot():
    # 两队需要共 4 名治疗，只有三人有加成。保留水治疗的问卷专属，让木属性 XL 补位。
    fallback = (4, Candidate("healer", "wood", "XL", True, True))
    unused = (5, Candidate("guard", "water", "XXL", True, True))
    main = [(i, person("water", role="healer")) for i in range(3)]
    first = job("healer", 2, [*main, fallback, unused])
    next_job = job("healer", 2, [(0, person("water", role="healer", pair=True)), main[1], main[2], fallback, unused])
    result = allocate((first, next_job))
    a, b = assigned((first, next_job), result)
    assert result.complete and len(a) == len(b) == 2
    assert set(a + b) == {0, 1, 2, 4} and 0 in b
    assert assigned((first,), allocate((first,))) == ((0, 1, 2),)
    high = job("XXL", 1, [*main, fallback, unused])
    assert assigned((high,), allocate((high,))) == ((0, 1, 2, 5),)


def test_doubles_by_reward_rank_then_yellow_by_reward_rank():
    # 打工 A 需要五个守护，B 要一位水。水守护能补 A，但在 B 能拿双箭头。
    core = tuple((i, person("fire", role="guard")) for i in range(4))
    water = (4, person("water", role="guard"))
    backup = (5, Candidate("guard", "fire", "XXL", False, False))
    first = job("guard", 5, (*core, water, backup))
    second = job("water", 1, ((4, person("water", role="guard", pair=True)), (6, person("water"))), (2, 0))
    result = allocate((first, second))
    # T0 不能为一个单黄拿走后队的专属技能。双箭头之间再按主奖排名比较。
    assert assigned((first, second), result) == ((0, 1, 2, 3, 5), (4, 6))
    tied_second = Opening(second.need, first.rank, second.people)
    tied_result = allocate((first, tied_second))
    assert assigned((first, tied_second), tied_result) == ((0, 1, 2, 3, 5), (4, 6))
    # 双箭头总数相同，先让高档任务拿到专属加成。低档用 XL 补达标。
    high = job("guard", 4, (*core, (4, person("water", role="guard", pair=True)), (5, person("fire"))))
    low = job("water", 1, ((4, person("water", role="guard", pair=True)),
                            (7, Candidate("healer", "water", "XL", False, False))), (3, 0))
    assert assigned((high, low), allocate((high, low))) == ((0, 1, 2, 3, 4), (7,))
    # 已有四名必需守护，末位同分时才按通用贴纸，再按同屏。
    tied = job("guard", 4, (*core, (8, person("wood")), (9, person("wood"))))
    assert allocate((tied,), on_screen={9}).indices == ((0, 1, 2, 3, 5),)
    assert allocate((tied,), sticker_only={8}, on_screen={9}).indices == ((0, 1, 2, 3, 4),)
    better = job("guard", 4, (*core, (8, person("wood")), (9, person("wood", pair=True))))
    assert allocate((better,), sticker_only={8}, on_screen={8}).indices == ((0, 1, 2, 3, 5),)


def _scale(jobs, indices, sticky, visible):
    # 不复用 Candidate 的加成属性和费用编码。无黄箭头者必须能放入有限个条件位。
    rows = []
    for j, positions in zip(jobs, indices, strict=True):
        cards = [j.people[i] for i in positions]
        boosted = [(uid, c) for uid, c in cards if c.rarity in ("M", "L") and c.yellow]
        count = min(sum(c.matches(j.need.kind) for _, c in cards), j.need.count)
        plain = len(cards) - len(boosted)
        if len(cards) - count > 5 - j.need.count or plain > count:
            return (-1,)
        if any(not c.matches(j.need.kind) and (uid, c) not in boosted for uid, c in cards):
            return (-1,)
        rows.append((count, sum(c.special for _, c in boosted), len(boosted),
                     count - sum(c.rarity not in ("M", "L") for _, c in cards),
                     count - plain, sum(uid in sticky for uid, _ in boosted),
                     sum(uid in visible for uid, _ in cards)))

    def total(k):
        return sum(row[k] for row in rows)

    def by_rank(k):
        return tuple(sum(r[k] for j, r in zip(jobs, rows, strict=True) if j.rank == rank)
                     for rank in sorted({j.rank for j in jobs}))

    return (rows[0][0], total(0), by_rank(0), by_rank(1), by_rank(2), total(3), total(4), total(5), rows[0][6])


def _brute(jobs, sticky, visible):
    places = {}
    for j, opening in enumerate(jobs):
        for i, (uid, card) in enumerate(opening.people):
            if card.matches(opening.need.kind) or (card.rarity in ("M", "L") and card.yellow):
                places.setdefault(uid, [None]).append((j, i))
    best = (-1,)
    for assignment in product(*places.values()):
        ids = [[] for _ in jobs]
        for entry in assignment:
            if entry:
                ids[entry[0]].append(entry[1])
        best = max(best, _scale(jobs, ids, sticky, visible))
    return best


def test_matches_exhaustive_assignment_for_shared_specialties_and_shortage():
    rng = random.Random(20261229)
    for _ in range(160):
        roster = [(i, rng.choice(("fire", "water", "wood")), rng.choice(("healer", "guard")),
                   rng.choice(("M", "L", "L", "XL", "XXL")), rng.choice((True, True, False)))
                  for i in range(rng.randint(2, 6))]
        jobs = tuple(job(
            rng.choice(("healer", "guard", "water", "fire", "four", "XL", "L")), rng.randint(1, 5),
            [(i, Candidate(cl, el, rarity, y, bool(rng.randint(0, 1))))
             for i, el, cl, rarity, y in roster if rng.random() > 0.15], (rng.randint(0, 2), 0))
            for _ in range(rng.randint(1, 3)))
        sticky = frozenset(i for i, *_ in roster if rng.choice((True, False)))
        screen = frozenset(i for i, *_ in roster if rng.choice((True, False)))
        result = allocate(jobs, sticker_only=sticky, on_screen=screen)
        people = [member for row in assigned(jobs, result) for member in row]
        assert len(set(people)) == len(people)
        assert _scale(jobs, result.indices, sticky, screen) == _brute(jobs, sticky, screen)

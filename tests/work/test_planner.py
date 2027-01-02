"""选择和填位按空队条件推演，不用系统选出的同一批人多次模拟。"""
from dataclasses import replace
from itertools import combinations
from random import Random

import pytest

from work.offers import Prize, Requirement, STICKER, TICKETS, TeamInfo, expected
from work.planner import WorkItem, demand, fingerprint, merge_pages, plan, shortlist

SALE, TOUR, FLYER = TICKETS
FIXED = Prize(STICKER, "blue", 100, 1500)


def row(key, reward=None, **changes):
    return replace(WorkItem(key, reward), **changes)


def offer(item=SALE, kind="four", n=4, *, grade="purple", chance=44, amount=1, fixed=FIXED):
    return TeamInfo(Requirement(kind, n), 0, None, None, 0, (fixed, Prize(item, grade, chance, amount)))


def choose(*items, limit=5, scarce=()):
    return plan(dict(enumerate(items)), limit, scarce=frozenset(scarce))


def test_partial_next_row_only_resolves_unique_page_overlaps():
    before, after = [tuple(map(row, frame)) for frame in ("gfhg", "gfhgi")]
    kwargs = {"first": before, "last": after}
    cases = (before, after)
    assert merge_pages(cases, **kwargs, following=("i", None)) == after
    assert merge_pages(cases, **kwargs, following=("f", None)) == (*before, *after[1:])
    for hints in ((), (None, None), ("z", None), ("i",)):
        with pytest.raises(ValueError):
            merge_pages(cases, **kwargs, following=hints)
    same = tuple(map(row, "aaaaa"))
    with pytest.raises(ValueError, match="歧义"):
        merge_pages([same[:-1], same], first=same[:-1], last=same, following=("a", None))


def test_preceding_reward_must_leave_one_overlap_consistent_with_both_edges():
    before, after = [tuple(map(row, frame)) for frame in ("xpaba", "abaca")]

    def merge(keys, following=None):
        return merge_pages([before, after], first=before, last=after,
                           preceding=(None, keys), following=(following, None))

    assert merge(frozenset("p")) == (*before, *after[3:])
    assert merge(frozenset("b")) == (*before, *after[1:])
    assert merge(frozenset("pb"), "c") == (*before, *after[3:])
    for keys in (None, frozenset(), frozenset("pb")):
        with pytest.raises(ValueError, match="歧义"):
            merge(keys)
    with pytest.raises(ValueError, match="歧义"):
        merge(frozenset("p"), "b")


@pytest.mark.parametrize(("tier", "names"), [
    (0, TICKETS), (1, (STICKER,)),
    (2, ("培欲卡", "培育券", "培欲房卡", "困难模式入场券", "健身中心入场券", "其他入场券")),
    (3, ("金酒铃", "银酒铃", "虹石", "金铃铛", "银铃铛")),
])
def test_named_reward_precedes_frame_color(tier, names):
    for name in names:
        for grade in ("gold", "purple", "blue", "green", None):
            assert Prize(name, grade, 44, 1).tier == tier


def test_priority_is_strict_for_every_cut_and_not_all_tickets_are_entrance_tickets():
    items = [offer(TOUR, grade="green"), offer(STICKER, grade="blue"),
             offer("培欲房卡", grade="green"), offer("银酒铃", grade="purple"),
             offer(None, grade="gold"), offer(None, grade="purple"),
             offer("速通票", grade="blue"), offer("心得兑换券", grade="green")]
    assert [item.prizes[1].tier for item in items] == list(range(8))
    for limit in range(1, 7):
        assert choose(*reversed(items), limit=limit) == tuple(range(7, 7-limit, -1))
    assert choose(*reversed(items), limit="all") == tuple(reversed(range(8)))
    for high, low in zip(items, items[1:]):
        costly = replace(high, prizes=(FIXED, replace(high.prizes[1], amount=1, chance=1)))
        rich = replace(low, prizes=(FIXED, replace(low.prizes[1], amount=99999, chance=100)))
        assert choose(rich, costly, limit=1) == (1,)


def test_ticket_pair_stickers_gold_purple_filler_in_order():
    prices = (offer(None, "wood", grade="green", amount=35000), offer("培欲房卡", "healer"),
              offer("金铃铛", grade="gold", chance=22), offer(STICKER, grade="blue", amount=300),
              offer(TOUR, "four"), offer(SALE, "wood"))
    assert choose(*prices) == (5, 4, 3, 1, 2)
    assert choose(*prices, limit=2) == (5, 4)
    assert choose(*prices, limit=0) == ()
    assert choose(*prices[:1], limit=5) == (0,)


def test_strict_item_order_before_value_or_difficulty():
    assert choose(offer(TOUR), offer(TOUR), offer(SALE), limit=2) == (2, 0)
    assert choose(offer(TOUR), offer(TOUR, amount=2), offer(SALE, chance=1), limit=2) == (2, 1)
    names = (*TICKETS, STICKER, "培欲房卡", "困难模式入场券", "健身中心入场券", "讨伐入场券")
    for high, low in zip(names, names[1:]):
        a = offer(high, "any", chance=1, amount=1)
        b = offer(low, "XXL", chance=100, amount=9999)
        assert choose(b, a, limit=1) == (1,)
        assert choose(b, a, limit=2) == (1, 0)
    assert choose(offer(FLYER, "wood"), offer(SALE, "wood"), offer(TOUR, "wood"), limit=2) == (1, 2)
    assert choose(offer("培育券"), offer("培欲房卡", amount=2), limit=1) == (1,)
    assert choose(offer("金酒铃", "four"), offer("虹石", "fire")) == (1, 0)
    assert choose(offer("银酒铃", "wood"), offer("虹石", "four")) == (0, 1)


def test_stickers_keep_priority_at_every_vacancy_and_expand_only_after_rejection():
    names = ("健身中心入场券", STICKER, "培欲房卡", FLYER, STICKER, "其他入场券")
    board = tuple(row(str(i), name) for i, name in enumerate(names))
    assert shortlist(board, set(), 2) == (1, 3, 4)
    assert shortlist(board, {3}, 1) == (1, 4)
    assert shortlist(board, {1, 3, 4}, 1) == (2,)
    items = tuple(offer(name, amount=amount) for name, amount in zip(names, (5, 300, 5, 1, 600, 10)))
    assert choose(*items, limit=2) == (3, 4)
    assert choose(*items, limit=3) == (3, 4, 1)
    assert choose(*items, limit="all") == (3, 4, 1, 2, 0, 5)


def test_fixed_before_color():
    # 同数、同档奖励保底不同，保留额外贴纸差值。
    assert choose(offer(None, grade="gold"), offer(None, grade="blue", fixed=replace(FIXED, amount=1501)),
                  limit=1) == (1,)
    assert choose(offer(None, grade="gold", amount=1), offer(None, amount=999999), limit=1) == (0,)


def test_spread_repeated_requirements_without_dropping_a_ticket():
    sale, wood, fire = offer(SALE, "wood"), offer(TOUR, "wood"), offer(TOUR, "fire")
    assert choose(sale, wood, fire, limit=2) == (0, 2)
    assert choose(sale, wood, offer(None, "any", grade="green"), limit=2) == (0, 1)
    assert choose(offer(SALE, "healer"), offer(SALE, "wood"), offer(SALE, "fighter"), limit=2) == (0, 2)
    assert choose(offer(SALE, "healer"), offer(SALE, "healer"), offer(SALE, "support"), limit=2) == (0, 2)


def test_hard_first_within_tier_only_and_four_is_usually_loose():
    assert choose(offer(SALE, "four"), offer(SALE, "healer"), offer(SALE, "any"),
                  offer(SALE, "healer", 2)) == (1, 3, 0, 2)
    assert choose(offer(SALE, "four"), offer(SALE, "four"), offer(SALE, "wood"), limit=2) == (2, 0)
    assert choose(offer(SALE, "four"), offer(SALE, "healer"), limit=1) == (1,)
    assert choose(offer(SALE, "M"), offer(SALE, "XL")) == (1, 0)
    assert choose(offer(SALE, "four", 5), offer(TOUR, "water", 4)) == (0, 1)
    assert choose(offer(SALE, "four", 5), offer(SALE, "water", 4)) == (1, 0)
    assert choose(offer(SALE, "four", 5), offer(TOUR, "water", 4), scarce={"four"}) == (0, 1)
    assert choose(offer(SALE, "any"), offer(None, "XXL", 5, grade="gold")) == (0, 1)
    assert choose(offer(SALE, None, None), offer(STICKER, "XXL"), limit=1) == (0,)


def test_demand_counts_nested_requirements_without_summing_hierarchy():
    assert demand((Requirement("XL", 4), Requirement("M", 4))) == {"XL": 4, "L": 4, "M": 8}
    assert demand((Requirement("healer", 4), Requirement("healer", 3), Requirement("wood", 4))) == {
        "healer": 7, "wood": 4}
    assert demand((Requirement("four", 3), Requirement("five", 2)))["four"] == 5


def test_each_visible_prize_once_and_no_estimate_for_unknown_readings():
    base = offer(STICKER, amount=300, chance=56)
    actual = replace(base, members=3, matched=3, base=3, extra=1,
                     prizes=(FIXED, replace(base.prizes[1], chance=78), Prize(STICKER, "blue", 40, 270),
                             Prize(STICKER, "blue", 40, 54), Prize(STICKER, "blue", 40, 54)))
    assert expected(actual.prizes, STICKER) == 150000 + 78*300 + 40*270 + 2*40*54
    assert expected((replace(FIXED, amount=None),), STICKER) is None
    assert actual.readable and not actual.eligible and actual.matches_empty(base)
    with pytest.raises(ValueError, match="空队"):
        choose(actual)


def test_rates_cannot_reorder_same_reward_or_change_the_selected_combination():
    group = (offer(SALE, "any", chance=100), offer(SALE, "healer", chance=1), offer(TOUR, chance=None))
    assert choose(*group, limit=1) == (1,)
    assert choose(*group, limit=2) == (1, 0)
    assert choose(offer("虹石", "four", amount=10), offer("金酒铃", "healer", amount=1), limit=1) == (1,)
    assert choose(offer(SALE, "any", chance=1, amount=2), offer(SALE, "healer", chance=100), limit=1) == (0,)
    assert choose(offer(SALE, "any", amount=2), offer(SALE, "healer", amount=None), limit=1) == (1,)


def test_unequal_total_outranks_any_lower_reward_and_any_condition():
    random = Random(284)
    for _ in range(100):
        offers = [offer(random.choice((*TICKETS, STICKER, None)), random.choice(("wood", "four", "support")),
                        n=random.randint(1, 5), chance=random.choice((22, 44, 56)), amount=random.randint(1, 5))
                  for _ in range(9)]
        k = random.randint(1, 5)

        def tickets(ids, offers=offers):
            return tuple(sum(offers[i].prizes[1].amount for i in ids if offers[i].reward == name)
                         for name in TICKETS)
        picked = choose(*offers, limit=k)
        assert len(set(picked)) == k
        assert tickets(picked) == max(map(tickets, combinations(range(9), k)))


@pytest.mark.parametrize("limit", [-1, 1.5, True, "5", 7])
def test_invalid_limit(limit):
    with pytest.raises(ValueError):
        plan({}, limit)


@pytest.mark.parametrize("changes", [{"status": "typo"}, {"reward": False}, {"key": " "}])
def test_invalid_row_fields(changes):
    with pytest.raises(ValueError):
        replace(row("A"), **changes)


def test_invalid_numbers_and_bounded_combinations():
    for bad in (0, 6, True, 1.5):
        with pytest.raises(ValueError):
            Requirement("wood", bad)
    for bad in (-1, 101, True, 1.1):
        with pytest.raises(ValueError):
            replace(FIXED, chance=bad)
    assert len(choose(*[offer()] * 14)) == 5
    with pytest.raises(ValueError, match="组合数"):
        choose(*[offer()] * 30)


def test_single_page_after_claim_with_three_indistinguishable_jobs():
    ticket = row("重复项", reward=TOUR)
    items = [ticket] * 3 + [row("美食展"), row("问卷调查", STICKER)]
    merged = merge_pages([items], first=fingerprint(items), last=items, total=5)
    assert merged == tuple(items)
    assert choose(*(offer(item.reward) for item in merged)) == (0, 1, 2, 4, 3)


def test_only_unique_content_overlap_and_separate_boundary_rereads():
    a, b, c, d, e = map(row, "ABCDE")
    running = replace(c, status="running")
    pages = [[a, b, b, c], [b, c, running, d], [running, d, e]]
    merged = merge_pages(pages, first=[a, b, b, c], last=[running, d, e], total=7)
    assert merged == (a, b, b, c, running, d, e)
    assert [i for i, row in enumerate(merged) if row.status == "available"] == [0, 1, 2, 3, 5, 6]


@pytest.mark.parametrize("pages", [
    [], [""], ["abc", "def"], ["abc", "", "cde"], ["abb", "bbc"],
    ["abc", "abc"], ["abc", "bc"], ["abc", "cda", "abc"],
])
def test_missing_or_ambiguous_pages_never_guess(pages):
    frames = [list(map(row, page)) for page in pages]
    with pytest.raises(ValueError):
        merge_pages(frames, first=frames[0] if frames else (), last=frames[-1] if frames else ())


def test_first_last_status_reorder_duplicate_count_and_total_must_match():
    a, b, c = map(row, "ABC")
    first, last = [a, b, b], [b, c]
    for begin, end, total in (
        ([a, b], last, None), (first, [c, b], None),
        (first, [b, replace(c, status="running")], None), (first, last, 5),
    ):
        with pytest.raises(ValueError):
            merge_pages([first, last], first=begin, last=end, total=total)

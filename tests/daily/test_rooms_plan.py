"""三舱选取、换人保护、重复页和提交回执。CI 不依赖设备或原图。"""

import pytest

from rooms.plan import Plan, Room, card_target, same_roster_card
from rooms.vision import Card


def board(*statuses):
    return tuple(Room(i, status) for i, status in enumerate(statuses, 1))


ALL = (Room(1, "active", 5), Room(2, "active", 2), Room(3, "active", 2))
FULL = board("active", "max", "active")
VACANT = board("active", "max", "empty")
ROSTER = ((113, 0, b"aa"), (226, 1, b"aa"), (340, 4, b"bb"))


@pytest.mark.parametrize("bad", [-1, 4, True, "2", None])
def test_invalid_options_never_silently_enable_auto(bad):
    with pytest.raises(ValueError):
        Plan(bad, True)


def test_probe_before_ranking_and_skip_accelerated_xp():
    daily = Plan(0, True)
    for number in (1, 2, 3):
        assert daily.on_list(ALL) == "SessionPlanProbe" and daily.target == number
        daily.accelerated.add(number)
    assert daily.on_list(ALL) == "SessionPlanUse" and daily.target == 2
    xp = Plan(0, False, rooms=ALL, accelerated={1, 2, 3})
    assert xp.on_list(ALL) == "SessionPlanAllFull"
    # 等级只在全加速且需要比较时才是必需的。
    assert card_target(FULL, 0, {1}) == ("SessionPlanProbe", 3)
    assert card_target(FULL, 0, {1, 3}) == ("SessionPlanUnknownRank", 0)
    assert card_target(VACANT, 0, {1}) == ("SessionPlanUse", 1)


def test_fixed_never_falls_back_and_xp_never_manages():
    for i in range(1, 4):
        assert card_target(ALL, i, set()) == ("SessionPlanUse", i)
        assert card_target(ALL, i, {1, 2, 3}) == ("SessionPlanUse", i)
    for i in (2, 3):
        plan = Plan(i, False)
        assert plan.on_list(VACANT) == "SessionNoRoom"
        assert not plan.configuring and not plan.target
    assert Plan(0, False).on_list(board("max", "max", "locked")) == "SessionNoRoom"
    assert Plan(0, True).on_list(board("max", "max", "max")) == "SessionPlanRoster"


@pytest.mark.parametrize("level", range(5))
def test_any_non_v_is_eligible_without_reordering(level):
    p = Plan(0, True)
    assert p.on_list(VACANT) == "SessionPlanSetup"
    cards = (Card(113, 666, 5, False, .999, .0),
             Card(226, 666, 0, True, .999, .05),
             Card(340, 666, 4, False, .999, .002),
             Card(453, 666, level, False, .999, .04),
             Card(566, 666, 0, False, .999, .04))
    assert p.on_picker("empty", cards, ROSTER) == "SessionPlanPick"
    assert p.pick == cards[3]
    p.submitted = True
    for transient in (VACANT, board("active", "active", "empty"), board("empty", "max", "active"),
                      board("active", "locked", "active"), ALL, FULL[:2]):
        assert not p.list_ready(transient)
        with pytest.raises(ValueError):
            p.on_list(transient)
        assert p.submitted and p.changes == 0
    assert p.on_list(FULL) == "SessionPlanRoster"
    assert not p.submitted and p.changes == 1 and p.target == 2


def test_roster_counts_distinct_spares_and_fails_closed_at_bottom():
    p = Plan(0, True)
    assert p.on_list(FULL) == "SessionPlanRoster"
    same = (113, 1, b"ab")
    assert same_roster_card(same, ROSTER[0])
    assert not same_roster_card(same, ROSTER[1])
    assert p.on_roster(ROSTER[:2], ROSTER) == "SessionRosterScroll"
    assert p.on_roster((same,), ROSTER) == "SessionRosterEnd"
    assert not p.spare and p.no_candidate
    assert p.on_list(FULL) == "SessionPlanProbe" and p.target == 1
    assert not p.configuring
    with pytest.raises(ValueError):
        p.on_picker("empty", (), ())


def test_release_and_replacement_require_exact_room():
    p = Plan(0, True)
    assert p.on_list(FULL) == "SessionPlanRoster"
    assert p.on_roster(ROSTER, ROSTER) == "SessionRosterBack"
    assert not p.list_ready(VACANT)
    assert p.on_list(FULL) == "SessionPlanRelease" and p.target == 2
    p.release_requested = p.after_release = True
    with pytest.raises(ValueError):
        p.on_picker("active", (), ())
    p.submitted = True
    assert not p.list_ready(FULL)
    assert not p.list_ready(board("active", "active", "empty"))
    assert p.on_list(ALL) == "SessionPlanProbe"
    assert p.changes == 1 and not p.spare and not p.roster and not p.release_requested
    p.accelerated.add(1)
    assert not p.list_ready(FULL) and p.list_ready(ALL)


def test_candidate_search_and_turns_are_bounded():
    p = Plan(0, True)
    assert p.on_list(VACANT) == "SessionPlanSetup"
    assert p.on_picker("empty", (), ROSTER) == "SessionPlanScroll"
    assert p.on_picker("empty", (), ROSTER) == "SessionPlanCancel"
    assert p.no_candidate and p.on_list(VACANT) == "SessionPlanUse"
    p = Plan(0, True)
    assert p.on_list(VACANT) == "SessionPlanSetup"
    for _ in range(3):
        assert p.on_picker("active", (), ()) == "SessionPlanTurn"
    assert p.on_picker("max", (), ()) == "SessionPlanCancel"


def test_daily_last_room_skips_reentry_only_when_it_wins_either_way():
    from itertools import product

    for levels in product([None, 1, 2, 3], repeat=3):
        rooms = tuple(Room(n, "active", level) for n, level in enumerate(levels, 1))
        for seen in (set(), {1}, {1, 2}):
            action, number = card_target(rooms, 0, seen, daily=True)
            assert number == len(seen) + 1
            certain = seen == {1, 2} and None not in levels and levels[2] < min(levels[:2])
            assert action == ("SessionPlanUse" if certain else "SessionPlanProbe")
    assert card_target(VACANT, 0, set(), daily=True) == ("SessionPlanUse", 1)
    assert card_target(VACANT, 0, set()) == ("SessionPlanProbe", 1)

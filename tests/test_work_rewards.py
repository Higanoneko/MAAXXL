"""真实打工截图的数值、框色和少人队反例。只对副本合成少人状态，不操作伙伴。"""
from dataclasses import replace

import numpy as np
import pytest

from tools.measure.work_rewards import DISPATCH, EVIDENCE, LIVE, ROUTINES, read, sample_paths, verify_numbers
from work.offers import STICKER, TICKETS, Requirement, expected
from work.planner import plan
from work.vision import read_rows, read_team

W = EVIDENCE / "work-20261228"


def test_all_recorded_counts_and_captures():
    verify_numbers()
    bad = []
    for path in sample_paths():
        team = read_team(read(path))
        if not team:
            bad.append(path.name)
            continue
        assert team.members in (0, 5) and team.need.count in (4, 5)
        assert team.matched == 0 if team.members == 0 else team.matched in (4, 5)
        assert team.prizes[0].name == STICKER
        assert all(p.grade and p.chance and p.amount for p in team.prizes)
    assert bad == ["090-DispatchEmpty.png"]


def test_grade_is_from_reward_not_color_on_job():
    frame = read(W / "01-board.png")
    rows = read_rows(frame)
    assert [r.grade for r in rows] == ["gold", "purple", "purple", "blue", "purple"]
    assert (rows[1].reward, rows[2].reward) == TICKETS[::-1]
    # 涂掉任务侧边条，不应该改变奖励框色。涂掉物品上边后，不得据任务紫边猜成紫框。
    changed = frame.copy()
    changed[720:852, 94:104] = 0
    assert read_rows(changed)[3].grade == "blue"
    frame[736:745, 175:215] = 0
    assert read_rows(frame)[3].grade is None


def test_two_tickets_are_first_in_real_empty_offers_and_unknown_ticket_is_not_tour():
    samples = sorted(LIVE.glob("*-DispatchEmpty.png"))
    teams = {i: read_team(read(p)) for i, p in enumerate(samples[:12])}
    assert len(teams) == 12
    assert plan(teams, 3) == (1, 2, 0)
    assert teams[4].reward is None and teams[4].prizes[1].grade == "purple"
    assert teams[0].need == Requirement("four", 5)
    assert teams[1].prizes[1].hundredths == teams[2].prizes[1].hundredths == 44
    assert [teams[i].need.kind for i in (6, 7, 8, 9)] == ["fighter", "disrupt", "wood", "support"]


def test_final_chance_replaces_preview_and_repeated_stickers_remain():
    empty = read_team(read(DISPATCH / "02-sticker.png"))
    filled = read_team(read(DISPATCH / "03-sticker-formed.png"))
    assert filled.matches_empty(empty)
    assert empty.prizes[1].chance == 56
    assert expected(filled.prizes, STICKER) == 100*1500 + 78*300 + 40*270 + 40*54*2
    frame = read(ROUTINES / "44-work-claim-and-fill-frames/031-DispatchFilled.png")
    team = read_team(frame)
    assert (team.prizes[1].chance, team.prizes[1].amount) == (78, 400)
    assert [p.hundredths for p in team.prizes[3:]] == [40*72]*2
    assert not read_team(read(W / "13-strip-end.png")).matches_empty(read_team(read(W / "08-empty.png")))


def synthetic_team(count: int):
    empty = read(DISPATCH / "02-sticker.png")
    result = read(DISPATCH / "03-sticker-formed.png")
    x = (80, 194, 305, 415, 526)[count]
    result[590:843, x:648] = empty[590:843, x:648]
    result[920:975, 95:445] = empty[920:975, 95:445]  # 0/4，未满足加成条件
    return result


@pytest.mark.parametrize("count", [1, 2, 3, 4])
def test_partial_filled_teams_when_orange_and_all_slots_accounted_for(count):
    team = read_team(synthetic_team(count))
    assert (team.members, team.base, team.extra) == (count, count, 1)
    assert team.matched == 0 and team.eligible
    assert not replace(team, matched=count+1).eligible
    assert not replace(team, extra=count+1).eligible


def test_ambiguous_empty_slots_disabled_button_or_unknown_reward_do_not_allow_a_team():
    image = synthetic_team(1)
    assert not read_team(synthetic_team(0)).eligible
    missing = image.copy()
    missing[705:741, 230:267] = 0
    assert not read_team(missing).eligible
    for x in (207, 317, 428, 539):
        forged = image.copy()
        forged[781:790, x-4:x+5] = [6, 194, 250]
        assert not read_team(forged).eligible
    image[1188:1234, 376:529] = np.array((128, 128, 128), dtype=np.uint8)
    assert not read_team(image).eligible


def test_incomplete_progress_keeps_target_only_and_conflicting_ocr_cannot_claim_bonus():
    from work import readouts

    original = read(DISPATCH / "03-sticker-formed.png")
    area = readouts.progress_area(original)
    # 保留 4/4 的字形，把已达标的绿色换成红色。不能按字形把少人编队记为达标。
    area[:] = area[:, :, [0, 2, 1]]
    assert readouts.progress_color(area) is False
    assert readouts.progress(original) == (None, 4)
    assert read_team(original, lambda _: (Requirement("fighter", 4), 4)).matched is None
    assert read_team(original, lambda _: (Requirement("fighter", 4), 3)).matched == 3
    # 擦掉分子后只能报告目标值，不能猜测当前人数。剩余条件、主奖仍与空队一致。
    area[:, 7:19] = 0
    assert readouts.progress(original) == (None, 4)
    after = read_team(original)
    assert after.matched is None and after.eligible
    assert after.matches_empty(read_team(read(DISPATCH / "02-sticker.png")))


def test_two_missing_prize_identities_are_never_evidence_of_a_match():
    empty = read_team(read(DISPATCH / "02-sticker.png"))
    filled = read_team(read(DISPATCH / "03-sticker-formed.png"))
    for i in (0, 1):
        def erase(t):
            prizes = list(t.prizes)
            prizes[i] = replace(prizes[i], name=None, grade=None)
            return replace(t, prizes=tuple(prizes))
        assert not erase(filled).eligible
        assert not erase(filled).matches_empty(erase(empty))

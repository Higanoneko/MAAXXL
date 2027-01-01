"""真实打工截图的数值、框色和少人队反例。只对副本合成少人状态，不操作伙伴。"""
from dataclasses import replace

import numpy as np
import pytest

from tools.measure.work_rewards import DISPATCH, EVIDENCE, HALF, LIVE, ROUTINES, read, sample_paths, verify_numbers
from work.offers import STICKER, TICKETS, Requirement, expected
from work.planner import plan
from work.vision import read_rows, read_team

pytestmark = pytest.mark.evidence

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


def test_gems_and_fixed_rates_use_different_digits_but_only_arrows_matter_at_runtime(monkeypatch):
    from work import readouts

    empty, formed = [read(HALF / f) for f in ("068-DispatchEmpty.png", "114-DispatchFilled.png")]
    before, after = read_team(empty), read_team(formed)
    assert before.prizes[1].amount == after.prizes[1].amount == 10
    assert before.prizes[1].chance == 34
    assert [p.chance for p in after.prizes] == [100, 48, 40, 40, 40]
    assert (after.base, after.extra) == (3, 0)
    assert [read_team(read(HALF / f"{i:03d}-DispatchEmpty.png")).prizes[1].amount
            for i in (36, 58, 76)] == [7, 750, 750]
    classify = readouts.classify

    def no_chance(kind, image):
        assert kind != "chance"
        return classify(kind, image)

    monkeypatch.setattr(readouts, "classify", no_chance)
    observed = read_team(formed, preview=False)
    assert observed == replace(after, prizes=after.prizes[:2]) and all(p.chance is None for p in observed.prizes)
    assert observed.matches_empty(read_team(empty, preview=False))
    assert observed.condition_met and observed.paired == 0 and before.condition_met is False


def test_grade_is_from_reward_not_color_on_job():
    frame = read(W / "01-board.png")
    rows = read_rows(frame)
    assert [r.grade for r in rows] == ["gold", "purple", "purple", "blue", "purple"]
    assert (rows[1].reward, rows[2].reward) == TICKETS[1::-1]
    # 涂掉任务侧边条，不应该改变奖励框色。涂掉物品上边后，不得据任务紫边猜成紫框。
    changed = frame.copy()
    changed[720:852, 94:104] = 0
    assert read_rows(changed)[3].grade == "blue"
    frame[736:745, 175:215] = 0
    assert read_rows(frame)[3].grade is None


def test_top_tickets_then_gym_before_golden_bell_in_real_empty_offers():
    samples = sorted(LIVE.glob("*-DispatchEmpty.png"))
    teams = {i: read_team(read(p)) for i, p in enumerate(samples[:12])}
    assert len(teams) == 12
    assert plan(teams, 3) == (1, 2, 4)
    assert plan(teams, 4) == (1, 2, 4, 0)
    assert teams[4].reward == "健身中心入场券" and teams[4].prizes[1].tier == 2
    assert teams[0].reward == "金酒铃" and teams[0].prizes[1].tier == 3
    assert teams[0].need == Requirement("four", 5)
    assert teams[1].prizes[1].hundredths == teams[2].prizes[1].hundredths == 44
    assert [teams[i].need.kind for i in (6, 7, 8, 9)] == ["fighter", "disrupt", "wood", "support"]


def test_tour_then_both_stickers_then_gym_on_same_twelve_real_offers():
    samples = sorted(HALF.glob("*-DispatchEmpty.png"))[:12]
    teams = {int(p.name[:3]): read_team(read(p), preview=False) for p in samples}
    assert len(teams) == 12 and all(teams.values())
    selected = plan(teams, 6)
    assert [teams[i].reward for i in selected] == [
        "观光工坊入场券", STICKER, STICKER, "健身中心入场券", "虹石", None,
    ]
    assert set(selected[1:3]) == {28, 40}
    assert plan(teams, 3) == selected[:3]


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
    assert team.matched == 0 and team.readable and not team.eligible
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
    assert readouts.progress(original) == (4, 4)
    assert readouts.condition_color(original) is None
    assert not read_team(original, lambda _: (Requirement("fighter", 4), 4)).eligible
    assert not read_team(original, lambda _: (Requirement("fighter", 4), 3)).eligible
    # 擦掉分子后只能报告目标值，不能猜测当前人数。剩余条件、主奖仍与空队一致。
    area[:, 7:19] = 0
    assert readouts.progress(original) == (None, 4)
    after = read_team(original)
    assert after.matched is None and not after.eligible
    assert after.matches_empty(read_team(read(DISPATCH / "02-sticker.png")))


def test_two_missing_prize_identities_are_never_evidence_of_a_match():
    empty = read_team(read(DISPATCH / "02-sticker.png"))
    filled = read_team(read(DISPATCH / "03-sticker-formed.png"))
    for i in (0, 1):
        def erase(t, i=i):
            prizes = list(t.prizes)
            prizes[i] = replace(prizes[i], name=None, grade=None)
            return replace(t, prizes=tuple(prizes))
        assert not erase(filled).eligible
        assert not erase(filled).matches_empty(erase(empty))

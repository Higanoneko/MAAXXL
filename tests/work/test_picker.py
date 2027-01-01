"""使用 16608 实拍复核选人，无需设备。"""
import numpy as np
import pytest

from tools.measure.work_picker import ROOT, frame, verify_icons
from work.offers import Requirement
from work.picker import ADD, CANCEL, CONFIRM, MORE, READ, TOP, Picker
from work.picker_vision import OFFSET, agrees, available, picker_page, seated
from work.readouts import condition_color
from work.vision import condition_key, read_team

pytestmark = pytest.mark.evidence


@pytest.mark.parametrize("index,kind,roles,elements,bonus", [
    (1, "four", "fggdsf", "ffwfwf", "DDDDDY"),
    (10, "support", "ssssfg", "wwfwff", "DYYYDD"),
    (18, "guard", "ggggds", "fwfwww", "DYYYDD"),
    (24, "fire", "gffdds", "ffffww", "DDYYDD"),
    (30, "healer", "hhhhhf", "wwwfwf", "YYYY-Y"),
    (48, "fighter", "ffffds", "ffwwww", "DYYYDD"),
    (66, "fighter", "gsffgd", "fwfwww", "DDYYYY"),
])
def test_roles_elements_and_paired_arrows(index, kind, roles, elements, bonus):
    image = frame(index)
    assert picker_page(image) and not read_team(image)
    assert condition_key(image, OFFSET) == kind
    assert condition_color(image, OFFSET) is False
    cards = available(image)
    assert "".join(c.member.role[0] for c in cards) == roles
    assert "".join(c.member.element[0] for c in cards) == elements
    assert "".join("D" if c.member.double else "Y" if c.member.yellow else "-" for c in cards) == bonus
    assert all(c.member.matches("four") for c in cards)


def test_rarity_ignores_star_strip_and_rejects_truncated_cards():
    verify_icons()
    assert [c.member.rarity for c in available(frame(61))] == ["XXL"] * 3 + ["XL"] * 3
    for key in (61, 62):
        image = frame(key).copy()
        before = available(image)
        assert before and all(c.member.matches("five") for c in before)
        for c in before:
            image[c.y+202:c.y+216, c.x-10:c.x+56] = 0
        after = available(image)
        assert len(after) == len(before)
        assert all(a.same(b) for a, b in zip(before, after, strict=True))
    assert not available(frame(59)) and not available(frame(60))
    assert len(available(frame(11))) == 6
    for i in (7, 9, 17, 23, 29, 43, 46, 47, 54, 73, 74, 75):
        assert not picker_page(frame(i))


def check(picker, image, now, action):
    if picker.settling:
        assert picker.check(READ, image, now) is None
    assert picker.check(READ, image, now)
    assert picker.route == action
    assert picker.check(action, image, now) is not None


def test_seven_survey_unifies_all_27_workers_and_keeps_filler_anonymous():
    from tools.measure.work_crew import SKINS, read
    from work.catalog import catalog
    from work.picker import SURVEY_ROWS

    expected = (
        (10206, 10006, 10201, 10011, 10001, 10202),
        (10207, 10007, 10013, 10003, 10002, 10005),
        (10009, 10203, 10010, 10014, 10012, 10008),
        (10015, 10004, 10205, 10204, 10208, 10209),
        (10211, 10210, 10212, None, None, None),
    )
    picker = Picker(Requirement("four", 4), (), print, survey=True, whole_shift=True)
    refs = catalog()
    for i in range(1, SURVEY_ROWS + 1):
        frame7 = read(SKINS / f"21-pick-{i:02d}.png")
        check(picker, frame7, i, MORE if i < SURVEY_ROWS else CANCEL)
        ids = tuple(hit.id if (hit := refs.identify(card)) else None for card in available(frame7))
        assert ids == (expected[i - 1] if i <= len(expected) else (None,) * 6)
    pool = picker.draft.pool
    assert pool.scouted and not pool.used and not picker.selected
    assert {uid for uid in pool.people if uid > 0} == {m.id for m in refs.members}
    assert all((uid > 0) == seen.card.member.worker for uid, seen in pool.people.items())
    assert pool.remaining_profiles() == refs.members  # 预览不占用任何人。


def test_survey_cancel_only_after_an_owned_scroll_and_one_unexpected_member():
    first, one, two = frame(1), frame(2), frame(3)
    for populated in (one, two):
        previous = Picker(Requirement("four", 4), (), print, survey=True, whole_shift=True)
        assert not previous.check(READ, populated, 0) and previous.lost_window
        assert not previous.check(READ, first, 1)
        assert not previous.check(CANCEL, populated, 2)
    p = Picker(Requirement("four", 4), (), print, survey=True, whole_shift=True)
    check(p, first, 1, MORE)
    assert p.check(READ, one, 4) and p.route == CANCEL
    assert not p.check(CONFIRM, one, 7)
    assert p.check(CANCEL, one, 8) and p.confirmed
    assert not p.check(CANCEL, one, 9) and not p.draft.pool.scouted


@pytest.mark.parametrize("other", [1, 3, 7, 11])
def test_cancel_never_retakes_ownership_after_a_conflict(other):
    p = Picker(Requirement("four", 4), (), print, survey=True, whole_shift=True)
    check(p, frame(1), 1, MORE)
    assert p.check(READ, frame(2), 2) and p.route == CANCEL
    assert not p.check(CANCEL, frame(other), 3) and p.lost_window
    assert not p.check(CANCEL, frame(2), 4) and not p.confirmed


def test_empty_cards_do_not_count_as_the_end_of_the_survey(monkeypatch):
    p = Picker(Requirement("four", 4), (), print, survey=True, whole_shift=True)
    check(p, frame(1), 1, MORE)
    monkeypatch.setattr("work.picker.available", lambda image: ())
    assert not p.check(READ, frame(1), 2)
    assert not p.check(READ, frame(1), 2.5)
    assert p.check(READ, frame(1), 3.3) and p.route == CANCEL
    assert p.check(CANCEL, frame(1), 4) and p.interrupted and not p.draft.pool.scouted


def test_swipe_requires_two_observations_of_the_same_row():
    p = Picker(Requirement("fighter", 4), (), print, survey=True, whole_shift=True)
    check(p, frame(65), 0, MORE)
    assert not p.check(READ, frame(65), 1) and p.stalled == 0
    assert not p.check(READ, frame(66), 2) and len(p.rows) == 1
    assert p.check(READ, frame(66), 3) and len(p.rows) == 2
    assert p.route == MORE and not p.selected


@pytest.mark.parametrize("survey", [True, False])
def test_opening_picker_waits_for_two_consistent_frames(survey):
    p = Picker(Requirement("four", 4), (), print, survey=survey, whole_shift=survey)
    opened = frame(1)
    moving = opened.copy()
    moving[762:1160] = opened[758:1156]
    assert available(moving) and available(moving)[0].y != available(opened)[0].y
    assert not p.check(READ, moving, 0)
    assert not p.check(READ, opened, 0.1)
    assert not p.route and not p.rows and not p.draft.pool.people
    assert p.check(READ, opened, 0.2) and p.route == (MORE if survey else ADD)
    assert len(p.rows) == 1 and not p.selected


def test_preview_recovers_only_on_the_original_empty_team():
    first = frame(1)
    p = Picker(Requirement("four", 4), (), print, survey=True, whole_shift=True)
    check(p, first, 0, MORE)
    before = len(p.draft.pool.people)
    # 翻排时有一帧缺少紫色分隔线，不能操作，之前的稳定采样也必须作废。
    transition = first.copy()
    transition[669:678] = 0
    assert not p.check(READ, first, 1)
    assert not p.check(READ, transition, 2) and not p.lost_window and p.last_row is None
    assert not p.check(READ, first, 3)
    assert p.check(READ, first, 4) and p.route == MORE
    assert len(p.draft.pool.people) == before and not p.selected
    assert p.check(MORE, first, 5)
    assert not p.check(READ, transition, 6)
    changed = first.copy()
    changed[144:194, 129:591] = frame(30)[144:194, 129:591]
    assert picker_page(changed)
    assert not p.check(READ, changed, 7) and p.lost_window
    assert not p.check(READ, first, 8) and not p.check(CANCEL, first, 9)


def test_both_logged_picker_positions_are_read_after_settling():
    from tools.measure.work_picker import STABILITY, measure_stability, read
    from work.catalog import catalog

    assert measure_stability()["pairs"]
    images = [read(path) for path in sorted(STABILITY.glob("*.png"))]
    p = Picker(Requirement("four", 4), (), print, survey=True, whole_shift=True)
    assert not p.check(READ, images[0], 0)
    assert not p.check(READ, images[-1], 1)
    assert not p.rows and not p.draft.pool.people
    assert p.check(READ, images[-2], 2) and p.route == TOP
    assert not p.rows and not p.draft.pool.people
    assert not p.check(MORE, images[-1], 3) and p.check(TOP, images[-1], 3)
    # 用实拍首排替换卡片区，保留原错误帧的任务、条件和空槽。回顶后必须先记下这六人。
    first = images[-1].copy()
    first[758:1163] = read(ROOT.parent / "crew-skins-20270101/21-pick-01.png")[758:1163]
    assert not p.check(READ, first, 4) and p.check(READ, first, 5)
    top_ids = {10206, 10006, 10201, 10011, 10001, 10202}
    assert p.route == MORE and set(p.draft.pool.people) == top_ids
    assert not p.check(MORE, images[0], 6) and p.check(MORE, first, 7)
    assert not p.check(READ, images[0], 8) and p.check(READ, images[1], 9)
    expected = (10207, 10007, 10013, 10003, 10002, 10005)
    for image in images:
        assert tuple(catalog().identify(c).id for c in available(image)) == expected
    assert set(p.draft.pool.people) == top_ids | set(expected)


def test_first_swipe_cannot_skip_a_temporarily_missing_card():
    picker = Picker(Requirement("four", 4), (), print, survey=True, whole_shift=True)
    first = frame(1)
    missing = first.copy()
    missing[758:1163, 246:357] = 0
    assert len(available(missing)) == 5
    assert not picker.check(READ, missing, 0) and not picker.check(READ, missing, 0.2)
    assert not picker.check(MORE, missing, 0.3) and not picker.draft.pool.people
    assert not picker.check(READ, first, 0.4)
    assert picker.check(READ, first, 0.6) and picker.route == MORE
    assert len(picker.draft.pool.people) == 6
    assert not picker.check(MORE, missing, 0.7) and picker.moves == 0
    assert picker.check(MORE, first, 0.8) and picker.moves == 1


def test_distinct_pages_same_button_position_cannot_submit():
    picker = Picker(Requirement("four", 4), (), print)
    for i in range(1, 6):
        check(picker, frame(i), i, ADD)
    assert not picker.check(CONFIRM, frame(7), 6)
    check(picker, frame(6), 6, CONFIRM)
    assert not picker.check(CONFIRM, frame(6), 7)
    assert not picker.check(CONFIRM, frame(7), 7)
    assert picker.matches_detail(frame(7)) and not picker.matches_detail(frame(43))
    wrong = frame(7)
    wrong[607:835, 86:191] = frame(54)[607:835, 86:191]
    assert not picker.matches_detail(wrong)


def test_picker_retries_only_if_the_old_card_is_still_available():
    p = Picker(Requirement("four", 4), (), print)
    check(p, frame(1), 0, ADD)
    assert not p.check(READ, frame(1), 0.5)
    check(p, frame(1), 1.5, ADD)
    check(p, frame(1), 3, ADD)
    check(p, frame(1), 5, CANCEL)
    assert not p.check(ADD, frame(1), 8) and not p.matches_detail(frame(7))
    q = Picker(Requirement("four", 4), (), print)
    check(q, frame(1), 0, ADD)
    check(q, frame(3), 2, CANCEL)  # 超出计划的人数不能当作一次成功点击。
    assert not q.check(CONFIRM, frame(6), 3)

def test_nonmatching_double_does_not_count_and_healer_without_bonus_is_necessary():
    double = available(frame(18))[4]
    assert double.member.double and not double.member.matches("guard")
    assert seated(frame(19), (double,))
    assert agrees(frame(19), Requirement("guard", 4), 0)
    assert not agrees(frame(19), Requirement("guard", 4), 4, ready=True)
    picker = Picker(Requirement("healer", 5), (), print)
    # 四位有打工技能的治疗全在首排，第五位只能由 XL 补齐，无需再往下翻。
    for n in (30, 38, 39, 40, 41):
        check(picker, frame(n), n, ADD)
    check(picker, frame(42), 44, CONFIRM)
    assert picker.matches_detail(frame(43))
    assert picker.moves == 0
    assert sum(c.member.base for c in picker.selected) == 4
    assert picker.selected[-1].member.rarity == "XL"
    assert not picker.selected[-1].member.yellow
    assert read_team(frame(43)).eligible


def test_sticker_tie_break_on_real_cards_still_reserves_both_later_roles():
    from work.catalog import catalog

    picker = Picker(Requirement("fighter", 4), (Requirement("support", 4), Requirement("disrupt", 4)), print)
    check(picker, frame(65), 0, MORE)
    check(picker, frame(66), 1, MORE)
    check(picker, frame(66), 2, ADD)
    assert picker.focus.member.role == "guard"
    check(picker, frame(67), 3, ADD)
    assert catalog().identify(picker.focus).id == 10205
    team = (*picker.selected, *picker.pending)
    assert all(c.member.role in ("guard", "fighter") for c in team)
    assert sum(c.member.double for c in team) == 2 and all(c.member.base for c in team)
    # 旧录像下一步已回到首排，不可当作另一位战士已入座。
    assert not picker.check(READ, frame(68), 3.5)
    check(picker, frame(68), 6, CANCEL)
    assert not picker.matches_detail(frame(73))


def test_second_row_spares_next_professions_and_rechecks_each_face(monkeypatch):
    from work import rounds
    from work.catalog import Catalog

    # 无法核实身份时不推断通用贴纸被动。沿用原实录中的同分顺序，核对每次点击。
    monkeypatch.setattr(rounds, "catalog", lambda: Catalog((), {}))
    # 跨排守护与首排妨碍、辅助均为双箭头。为后两项保留妨碍和辅助。
    later = (Requirement("support", 4), Requirement("disrupt", 4))
    picker = Picker(Requirement("fighter", 4), later, print)
    check(picker, frame(65), 0, MORE)
    check(picker, frame(66), 1, MORE)
    check(picker, frame(66), 2, ADD)
    assert picker.focus.member.role == "guard"
    check(picker, frame(67), 3, TOP)
    for i in range(68, 72):
        check(picker, frame(i), i, ADD)
    check(picker, frame(72), 72, CONFIRM)
    assert picker.matches_detail(frame(73))
    assert not picker.matches_detail(frame(54))  # 同为绿字、5 黄 2 双，但不是那一队。


def test_conflicting_bonus_and_rarity_cannot_authorize_selection():
    from work.picker_vision import read_card

    image = frame(30)
    worker, *_, high, _ = available(image)
    assert worker.member.base and high.member.rarity == "XL"
    # 用同屏实拍的稀有度底色模拟检测矛盾，保留黄箭头。禁止当成无加成卡继续点。
    image[worker.y+185:worker.y+192, worker.x+81:worker.x+86] = (
        image[high.y+185:high.y+192, high.x+81:high.x+86])
    assert read_card(image, worker.x) is None
    assert read_card(image, high.x) == high


def test_icon_or_button_alone_cannot_authorize_a_click():
    for y, x in [(235, 250), (553, 250), (669, 0), (1188, 191), (1188, 376)]:
        im = frame(1)
        im[y:y+46, x:x+(720 if y == 669 else 153)] = 0
        assert not picker_page(im)
    assert not picker_page(np.zeros((720, 1280, 3), np.uint8))


def test_spare_double_on_real_cards_preserves_the_only_free_water():
    from work.catalog import catalog
    from work.rounds import Draft, Job, Pool

    # 48 的前四人是仅有的四名战士。最后两位同为问卷双加成，分别是水妨碍、木辅助。
    row = available(frame(48))
    refs = catalog()
    assert [refs.identify(c).id for c in row] == [10001, 10202, 10207, 10003, 10206, 10006]
    assert row[4].member.double and row[5].member.double
    assert row[4].member.element == "water" and row[5].member.element == "wood"
    first = Job(Requirement("fighter", 4), (0, 0), "survey")
    second = Job(Requirement("water", 1), (1, 0), "other")
    pool = Pool()
    draft = Draft(pool, (first, second), print)
    assert draft.decide(row, 1, last=False).more
    chosen = draft.decide(row, 1, last=True)
    assert not chosen.more and not chosen.missing
    assert [refs.identify(c).id for c in chosen.cards] == [10001, 10202, 10207, 10003, 10006]
    pool.accept(chosen.cards)
    left, = pool.available()
    assert left[0] == 10206
    # 同一水妨碍换了任务，只剩黄箭头。本次加成必须来自新任务画面。
    later = Draft(pool, (second,), print).decide(available(frame(31)), 1, last=True)
    assert 10206 in {refs.identify(c).id for c in later.cards}
    assert not any(c.member.double for c in later.cards)
    assert not pool.used.intersection(refs.identify(c).id for c in later.cards)


def test_incomplete_previous_scout_does_not_turn_the_first_xl_into_a_default():
    from work.rounds import Draft, Job, Pool

    # 61 首排六位都是高稀有度，30 有四位带黄箭头的治疗。拼接输入仅测试翻页判断。
    pool = Pool(scouted=True)
    draft = Draft(pool, (Job(Requirement("healer", 1), (1, 0), "other"),), print)
    first = draft.decide(available(frame(61)), 1, last=False)
    assert first.more and len(first.cards) == 1 and first.cards[0].member.rarity == "XL"
    final = draft.decide(available(frame(30)), 2, last=True)
    assert not final.more and not final.missing
    assert len(final.cards) == 5 and all(c.member.base for c in final.cards)
    assert any(c.member.role == "healer" for c in final.cards)


def test_later_team_can_replace_a_missing_specialist_but_not_reuse_a_sent_one():
    from work.rounds import Draft, Job, Pool

    # 用同一张实拍的已见卡模拟连续两队治疗，第二队不能用已派出的三人。
    first = Job(Requirement("healer", 3), (0, 0), "other")
    later = Job(Requirement("healer", 2), (1, 0), "other")
    row = available(frame(30))
    pool = Pool()
    team = Draft(pool, (first, later), print).decide(row, 1, last=True)
    assert not team.missing and sum(c.member.matches("healer") for c in team.cards) == 3
    assert all(c.member.base for c in team.cards)
    pool.accept(team.cards)
    second = Draft(pool, (later,), print).decide(row, 1, last=True)
    assert not second.missing and len(second.cards) == 2
    assert "XL" in {c.member.rarity for c in second.cards}
    assert sum(c.member.base for c in second.cards) == 1
    assert not any(c.same(previous) for previous in team.cards for c in second.cards)
    assert all(c.member.matches("healer") for c in second.cards)


def test_hidden_better_choice_requests_one_more_row_and_ignores_jobs_without_history():
    from work.catalog import catalog
    from work.rounds import Draft, Job, Pool

    pool = Pool()
    for c in available(frame(13)):
        pool.remember(c, "fair")
    pool.scouted = True
    offer = Job(Requirement("fighter", 4), (0, 0), "survey")
    first = available(frame(48))
    # 构造确认过的候选在后排的情形，首屏缺少双箭头。
    draft = Draft(pool, (offer,), print)
    advised = draft.decide(first[:4], 1, last=False)
    assert advised.more
    second = draft.decide(available(frame(66)), 2, last=True)
    assert not second.more and not second.missing
    assert len(second.cards) == 5
    assert sum(c.member.double for c in second.cards) == 2
    assert sum(c.member.matches("fighter") for c in second.cards) >= 4
    doubles = {catalog().identify(c).id for c in second.cards if c.member.double}
    assert 10001 in doubles and len(doubles & {10201, 10011}) == 1

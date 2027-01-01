"""离线伙伴索引、跨队保留和实机优先原则。"""
from dataclasses import replace
import csv

import numpy as np
import pytest

from work.catalog import SOURCE, TITLES, Catalog, catalog, fingerprint, load_catalog, read_category
from work.offers import Requirement
from work.picker_vision import Card
from work.roster import Candidate
from work.rounds import Draft, Job, Pool, forecast


def test_projection_contains_no_raw_text_dump_or_account_data():
    ref = catalog()
    assert {x.rarity for x in ref.members} == {"M", "L"}
    assert len(ref.members) >= 27
    assert SOURCE.read_text(encoding="utf-8").splitlines()[0] == "id,rarity,role,element,specialty,portrait"
    with TITLES.open(encoding="utf-8", newline="") as f:
        for group, *names in list(csv.reader(f))[1:]:
            assert len(names) == 5 and all(ref.classify(f"{title} Lv.10") == group for title in names)
    assert ref.classify("问卷调查：购物 Lv12") == "survey"
    assert ref.classify("園遊會  關主大哥哥") == "fair"
    assert ref.classify("Sparring Partner LV. 3") == "sparring"
    assert ref.classify("採掘アシスタント") == "other"
    assert ref.classify("미식회 시식 심사위원") == "tasting"
    assert read_category(lambda roi, model: "축제 안내 담당" if model == "ko_kr" else "") == "fair"
    assert read_category(lambda *_: "未知打工") is None
    assert ref.classify("伪造问卷调查：购物 Lv10") is None


@pytest.mark.parametrize("bad", ["repeated", "rarity", "inconsistent", "hash", "version"])
def test_corrupt_projection_rejected(tmp_path, bad):
    raw = list(csv.reader(SOURCE.read_text(encoding="utf-8").splitlines()))
    titles = list(csv.reader(TITLES.read_text(encoding="utf-8").splitlines()))
    if bad == "repeated":
        raw.append(raw[1])
    elif bad == "rarity":
        raw[1][1] = "XL"
    elif bad == "inconsistent":
        titles[-1][1] = titles[1][1]
    elif bad == "hash":
        raw[1][-1] = "../../other"
    elif bad == "version":
        raw[0].append("unrelated")
    members, names = tmp_path / "crew.csv", tmp_path / "titles.csv"
    for file, rows in ((members, raw), (names, titles)):
        with file.open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerows(rows)
    with pytest.raises(ValueError):
        load_catalog(members, names)


def test_forecast_uses_max_skills_for_identified_cards_only():
    ref = next(p for p in catalog().members if p.specialty == "fair")
    m = Candidate(ref.role, ref.element, ref.rarity, True, False)
    assert forecast(m, ref, "fair").double
    assert not forecast(m, ref, "survey").double
    assert not forecast(m, ref, None).double
    assert forecast(replace(m, yellow=False), ref, "fair").double
    assert forecast(replace(m, yellow=False), ref, "other").yellow
    assert not forecast(m, replace(ref, specialty=None), "fair").double
    assert not forecast(m, None, "fair").yellow
    for rarity in ("XL", "XXL"):
        fake = replace(m, rarity=rarity, special=True)
        assert not forecast(fake, replace(ref, rarity=rarity), "fair").base
        assert not forecast(fake, ref, "fair").special
    assert not forecast(replace(m, element=None), ref, "fair").base
    pool = Pool()
    assert not list(pool.available())


def test_unknown_ambiguous_and_covered_faces_never_get_specialty():
    ref = catalog().members[0]
    m = Candidate(ref.role, ref.element, ref.rarity, True, False)
    card = Card(37, 782, m, np.zeros((134, 86, 3), np.uint8))
    assert catalog().identify(card) is None
    noise = np.random.default_rng(21).integers(0, 256, card.portrait.shape, np.uint8)
    face = fingerprint(noise)
    twins = (replace(ref, portrait=face), replace(ref, id=77777, portrait=face ^ 16))
    assert not Catalog(twins, {}).identify(replace(card, portrait=noise))


def test_unindexed_costume_keeps_observed_bonus_without_guessing_a_specialty(monkeypatch):
    from work import rounds

    monkeypatch.setattr(rounds, "catalog", lambda: Catalog((), {}))
    art = np.random.default_rng(71).integers(0, 256, (134, 86, 3), np.uint8)
    card = Card(37, 782, Candidate("fighter", "water", "L", True, True), art)
    pool = Pool()
    uid = pool.remember(card, "fair")
    assert uid < 0 and pool.people[uid].predict("fair").double
    assert pool.people[uid].predict("survey").base and not pool.people[uid].predict("survey").double
    assert pool.remember(replace(card, x=151), "fair") == uid
    pool.accept((card,))
    assert not list(pool.available())


def test_never_assign_one_unlisted_person_twice_even_when_arrows_change():
    pixels = np.random.default_rng(48).integers(0, 256, (134, 86, 3), np.uint8)
    m = Candidate("guard", "water", "XL", False, False)
    card = Card(151, 782, m, pixels)
    pool = Pool()
    job = Job(Requirement("guard", 1), (0, 0), "fair")
    draft = Draft(pool, (job,), lambda _: None)
    assert draft.decide((card, card), 1, last=True).cards == (card,)
    pool.accept((card,))
    same = replace(card, x=37, member=replace(m, yellow=True))
    assert not Draft(pool, (job,), print).decide((same,), 1, last=True).cards
    pool.accept(())
    assert not pool.people and not pool.scouted


def test_late_identity_keeps_one_uid_and_cannot_revive_a_sent_card(monkeypatch):
    rng = np.random.default_rng(21)
    p = next(p for p in catalog().members if p.sticker_only)
    m = Candidate(p.role, p.element, p.rarity, True, False)
    card = Card(37, 782, m, rng.integers(0, 256, (134, 86, 3), np.uint8))
    pool = Pool()
    outcomes = iter((None, p, p, p))
    monkeypatch.setattr(Catalog, "identify", lambda *_: next(outcomes))
    uid = pool.remember(card, "survey")
    assert uid < 0 and not pool.sticker_only()
    assert pool.remember(replace(card, x=151), "fair") == uid
    assert pool.sticker_only() == {uid}
    pool.accept((card,))
    other = replace(card, portrait=rng.integers(0, 256, card.portrait.shape, np.uint8))
    assert pool.remember(other, "tasting") == uid
    assert len(pool.people) == 1 and not list(pool.available())
    assert p not in pool.remaining_profiles() and not pool.sticker_only()


def test_actual_observation_beats_predicted_specialty_and_stale_roster():
    pool = Pool()
    water = Job(Requirement("water", 1), (0, 0), "survey")
    roster = np.random.default_rng(10).integers(0, 256, (134, 86, 3), np.uint8)
    m = Candidate("disrupt", "water", "L", True, True)
    card = Card(37, 782, m, roster)
    pool.remember(card, "survey")
    off = replace(card, member=replace(m, special=False))
    actual = Draft(pool, (water,), print).decide((off,), 1, last=True)
    assert actual.cards == (off,) and not actual.cards[0].member.double
    assert Draft(pool, (water,), print).decide((), 1, last=True).cards == ()


def test_one_extra_row_can_release_a_later_specialist_without_assuming_a_fallback(monkeypatch):
    # 首屏木辅助是唯一辅助，当前只有黄箭头，后面试吃有双箭头。下一排才出现 XL 辅助。
    rng = np.random.default_rng(37)
    profiles, cards = [], []
    for role, element, rarity in (("support", "wood", "M"), ("disrupt", "fire", "M"), ("support", "fire", "XL")):
        face = rng.integers(0, 256, (134, 86, 3), np.uint8)
        m = Candidate(role, element, rarity, rarity == "M", False)
        cards.append(Card(37, 782, m, face))
        if rarity == "M":
            ref, = (p for p in catalog().members if (p.role, p.element, p.specialty) == (role, element, "tasting"))
            profiles.append(replace(ref, portrait=fingerprint(face)))
    refs = Catalog(tuple(profiles), {})
    monkeypatch.setattr("work.rounds.catalog", lambda: refs)
    a, b, backup = cards
    first = Job(Requirement("support", 1), (0, 0), "fair")
    second = Job(Requirement("fire", 1), (1, 0), "tasting")
    pool = Pool(scouted=True)
    draft = Draft(pool, (first, second), print)
    advice = draft.decide((a, b), 1, last=False)
    assert advice.more and advice.cards == (a,) and len(pool.people) == 2
    result = draft.decide((backup,), 2, last=True)
    assert not result.more and not result.missing and result.cards == (backup,)
    pool.accept(result.cards)
    actual = tuple(replace(c, member=replace(c.member, special=True)) for c in (a, b))
    following = Draft(pool, (second,), print).decide(actual, 1, last=True)
    assert following.cards == actual and all(c.member.double for c in following.cards)
    # 后队无此专长、没有下一排或已经看过下一排时不为这个原因继续滚动。
    for category, depth, last in (("survey", 1, False), ("tasting", 1, True), ("tasting", 2, False)):
        jobs = (first, replace(second, category=category))
        alternate = Draft(Pool(scouted=True), jobs, print).decide((a, b), depth, last=last)
        assert not alternate.more and alternate.cards == (a,)


def test_formation_model_has_no_progression_fields_or_hidden_roster(monkeypatch):
    from dataclasses import fields
    from work import rounds

    assert {f.name for f in fields(Candidate)} == {"element", "role", "rarity", "yellow", "special"}
    selected = next(p for p in catalog().members if p.specialty == "fair")
    face = np.random.default_rng(9).integers(0, 256, (134, 86, 3), np.uint8)
    profile = replace(selected, portrait=fingerprint(face))
    refs = Catalog((profile,), {})
    monkeypatch.setattr(rounds, "catalog", lambda: refs)
    m = Candidate(profile.role, profile.element, profile.rarity, False, False)
    card = Card(37, 782, m, face)
    job = Job(Requirement("five", 1), (0, 0), "fair")
    pool = Pool()
    assert not Draft(pool, (job,), print).decide((), 1, last=True).cards
    result = Draft(pool, (job,), print).decide((card,), 1, last=True)
    assert result.cards == (card,) and not result.cards[0].member.yellow
    assert pool.people[profile.id].predict("fair").double
    assert pool.people[profile.id].predict("other").yellow
    assert not pool.people[profile.id].predict("other").double
    pool.accept(result.cards)
    assert not Draft(pool, (job,), print).decide((card,), 1, last=True).cards


@pytest.mark.parametrize("actual,green,seated,ready,passed", [
    (1, False, 2, False, True), (1, False, 2, True, False), (1, True, 2, True, False),
    (2, True, 3, True, True), (3, True, 2, True, False), (2, False, 3, False, False),
    (None, True, 2, True, True), (None, True, 1, True, False), (None, None, 2, True, False),
])
def test_full_star_assumption_never_overrides_a_red_or_contradictory_team(
        monkeypatch, actual, green, seated, ready, passed):
    from work import picker_vision as vision

    monkeypatch.setattr(vision, "condition_key", lambda *_: "five")
    monkeypatch.setattr(vision.readouts, "progress", lambda *_: (actual, 2))
    monkeypatch.setattr(vision.readouts, "condition_color", lambda *_: green)
    assert vision.agrees(None, Requirement("five", 2), seated, ready=ready) is passed

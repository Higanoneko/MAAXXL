"""换装只影响身份匹配。CI 直接用公开特征，不需要导出工具、设备或账号实拍。"""
from dataclasses import replace

import numpy as np
import pytest

from work import catalog as index
from work import rounds
from work.catalog import MAX_DISTANCE, MIN_GAP, SKINS, SOURCE, Catalog, catalog, fingerprint, load_catalog
from work.picker_vision import Card
from work.roster import Candidate, choose
from work.offers import Requirement
from work.rounds import Pool


def card_for(person, pixels=None):
    member = Candidate(person.role, person.element, person.rarity, True, False)
    return Card(37, 782, member, pixels if pixels is not None else np.zeros((134, 86, 3), np.uint8))


def test_every_exported_appearance_resolves_to_the_owner_once(monkeypatch):
    book = catalog()
    assert len(book.members) >= 27
    assert {m.rarity for m in book.members} == {"M", "L"}
    assert sum(len(m.skins) for m in book.members) >= 28
    for person in book.members:
        assert person.skins
        card = card_for(person)
        for _, vector in ((0, person.portrait), *person.skins):
            monkeypatch.setattr(index, "fingerprint", lambda _, bits=vector: bits)
            assert book.identify(card) == person
            hits = book.scores(card)
            assert hits[0][0] == 0 and len({uid for _, uid, _ in hits}) == len(hits)
            # 徽章读成其他职业、属性或稀有度不能把本卡误认给别的伙伴。
            for other in book.members:
                if other != person:
                    assert book.identify(card_for(other)) in (None, person)


def test_gap_is_between_people_and_unknown_appearance_is_rejected():
    person = catalog().members[0]
    card = card_for(person)
    vector = fingerprint(card.portrait)
    near = replace(person, portrait=vector ^ 16, skins=((1, vector), (4, vector)))
    assert Catalog((near,), {}).identify(card) == near
    rival = replace(near, id=19999, portrait=vector ^ ((1 << (MIN_GAP-1)) - 1), skins=())
    assert Catalog((rival, near), {}).identify(card) is None
    distant = replace(near, portrait=vector ^ ((1 << (MAX_DISTANCE+1)) - 1), skins=())
    assert Catalog((distant,), {}).identify(card) is None


def test_two_costumes_remain_one_worker_with_one_assignment(monkeypatch):
    ref = next(m for m in catalog().members if m.specialty == "survey")
    random = np.random.default_rng(1205)
    a, b = (card_for(ref, random.integers(0, 256, (134, 86, 3), np.uint8)) for _ in range(2))
    person = replace(ref, portrait=fingerprint(a.portrait), skins=((3, fingerprint(b.portrait)),))
    monkeypatch.setattr(rounds, "catalog", lambda: Catalog((person,), {}))
    assert not a.same(b)  # 实际点选和入座仍需看到同一张卡面。
    pool = Pool()
    assert pool.remember(b, "fair") == person.id
    assert pool.people[person.id].predict("survey").double
    assert not pool.people[person.id].card.member.double
    assert pool.remember(a, "fair") == person.id
    pool.accept((a,))
    assert pool.remember(b, "survey") == person.id
    assert len(pool.people) == 1 and not list(pool.available()) and not pool.remaining_profiles()


@pytest.mark.parametrize("rarity", ["XL", "XXL"])
def test_filler_never_looks_up_identity_or_adds_bonus(monkeypatch, rarity):
    ref = catalog().members[0]
    filler = Candidate("guard", "water", rarity, False, False)
    card = replace(card_for(ref), member=filler)
    monkeypatch.setattr(index, "fingerprint", lambda _: pytest.fail("补位卡不取指纹"))
    assert catalog().identify(card) is None
    monkeypatch.setattr(rounds, "catalog", lambda: pytest.fail("补位卡不查图鉴"))
    pool = Pool()
    uid = pool.remember(card, "survey")
    assert uid < 0 and not pool.people[uid].predict("survey").base
    assert choose(Requirement("guard", 1), (filler,)) == (0,)
    assert not choose(Requirement("fire", 1), (filler,))
    assert choose(Requirement("guard", 1), (filler, replace(filler, rarity="M", yellow=True))) == (1,)


@pytest.mark.parametrize("bad", ["duplicate", "cross_owner", "unknown", "missing", "default", "malformed"])
def test_invalid_skins_cannot_enter_a_packaged_catalog(tmp_path, bad):
    (tmp_path / SOURCE.name).write_bytes(SOURCE.read_bytes())
    lines = SKINS.read_text(encoding="utf-8").splitlines()
    uid, skin, face = lines[1].split(",")
    if bad == "duplicate":
        lines.append(lines[1])
    elif bad == "cross_owner":
        foreign = next(p for p in catalog().members if p.id != int(uid))
        lines[1] = f"{uid},{skin},{foreign.portrait:090x}"
    elif bad == "unknown":
        lines.append(f"99999,1,{face}")
    elif bad == "missing":
        lines = [line for line in lines if not line.startswith(uid + ",")]
    elif bad == "default":
        lines[1] = f"{uid},0,{face}"
    elif bad == "malformed":
        lines[1] = f"{uid},{skin},invalid"
    (tmp_path / SKINS.name).write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(ValueError, match="换装"):
        load_catalog(tmp_path / SOURCE.name)

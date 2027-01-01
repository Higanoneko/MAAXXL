"""一次打工任务的伙伴分配。库里有记录不等于本账号持有，实际点击必须重见卡面。"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable, Mapping

from .allocation import Opening, allocate
from .catalog import Profile, catalog
from .offers import Requirement, TeamInfo
from .picker_vision import Card, similarity
from .roster import Candidate, SLOTS, choose
from .shifts import Schedule, plan_shifts


@dataclass(frozen=True, slots=True)
class Job:
    need: Requirement
    rank: tuple[int, int]
    category: str | None


def forecast(card: Candidate, profile: Profile | None, category: str | None) -> Candidate:
    """只对已见且身份明确的伙伴按满级、满星、满技能预测后续打工。"""
    yellow = bool(card.worker and profile and
                  (card.rarity, card.role, card.element) == (profile.rarity, profile.role, profile.element))
    special = bool(yellow and category and profile.specialty == category)
    return replace(card, yellow=yellow, special=special)


@dataclass
class _Seen:
    card: Card
    profile: Profile | None
    arrows: dict[str, tuple[bool, bool]] = field(default_factory=dict)

    def observe(self, card: Card, category: str | None):
        self.card = card
        if not category:
            return
        m = card.member
        self.arrows[category] = m.base, m.double

    def predict(self, category: str | None) -> Candidate:
        # 未匹配图鉴仍保留实拍黄色基础加成。绿箭头只在同类任务中复用。
        if self.profile is None:
            yellow, special = self.arrows.get(category, (self.card.member.base, False))
            return replace(self.card.member, yellow=yellow, special=special)
        return forecast(self.card.member, self.profile, category)


def _same_person(a: Card, b: Card) -> bool:
    x, y = a.member, b.member
    return ((x.rarity, x.role, x.element) == (y.rarity, y.role, y.element)
            and similarity(a.portrait, b.portrait) >= 0.97)


@dataclass
class Pool:
    """task_id 内的临时人选。正数为索引 ID，未录入的伙伴用负数和头像去重。"""
    people: dict[int, _Seen] = field(default_factory=dict)
    used: set[int] = field(default_factory=set)
    scouted: bool = False
    next_local: int = -1

    def remember(self, card: Card, category: str | None) -> int:
        # XL、XXL 只按画面条件补位，不查身份。临时头像仍用于防止跨排重复选择。
        profile = catalog().identify(card) if card.member.worker else None
        uid = profile.id if profile else None
        if uid not in self.people:
            # 身份可能在第一次模糊、下一次才确认。保留原来的临时编号，后续即使头像
            # 受特效影响也通过已确认的静态 ID 去重，不能把同一人分给两队。
            for known, seen in self.people.items():
                if profile and seen.profile:
                    same = profile.id == seen.profile.id
                else:
                    same = _same_person(seen.card, card)
                if same:
                    uid = known
                    break
        if uid is None:
            uid = self.next_local
            self.next_local -= 1
        seen = self.people.setdefault(uid, _Seen(card, profile))
        if seen.profile is None and profile is not None:
            # 首次指纹不清，后续在同一张卡上核实身份。保留原编号和已派状态。
            seen.profile = profile
        seen.observe(card, category)
        return uid

    def accept(self, cards: tuple[Card, ...]) -> None:
        if not cards:
            # 系统代选或回执重排后无法确认是哪几人离开，下一队从可见名单重新开始。
            self.people.clear()
            self.used.clear()
            self.scouted = False
            return
        self.used.update(self.remember(card, None) for card in cards)

    def available(self):
        return ((uid, seen) for uid, seen in self.people.items() if uid not in self.used)

    def schedule(self, offers: Mapping[int, TeamInfo], categories: Mapping[int, str],
                 size: int, *, two_shifts: bool) -> Schedule | None:
        """复用同类任务的技能预测。只考虑本次选人实际见过且还未派出的伙伴。"""
        projections = {}
        jobs = {}
        for i, team in offers.items():
            if not team.need.kind or not team.need.count or team.formed is not False:
                continue
            kind = categories.get(i)
            if kind not in projections:
                projections[kind] = tuple((uid, person.predict(kind)) for uid, person in self.available())
            main = team.prizes[1]
            jobs[i] = Opening(team.need, main.rank, projections[kind], main.amount)
        return plan_shifts(jobs, size, two_shifts=two_shifts, sticker_only=self.sticker_only())

    def sticker_only(self) -> frozenset[int]:
        return frozenset(uid for uid, person in self.available()
                         if person.profile and person.profile.sticker_only)

    def remaining_profiles(self) -> tuple[Profile, ...]:
        # 仅计算理论上界。不能把此处的静态条目加入候选、预测为持有或拿来点击。
        used = {person.profile.id for uid, person in self.people.items() if uid in self.used and person.profile}
        return tuple(p for p in catalog().members if p.id not in used)


@dataclass(frozen=True, slots=True)
class Advice:
    cards: tuple[Card, ...]
    more: bool
    missing: int


def _matching_profiles(pool: Pool, need: Requirement) -> frozenset[int]:
    """静态表仅用于判断多看一排是否可能有收益，不把未见卡当成候选。"""
    return frozenset(p.id for p in pool.remaining_profiles()
                     if Candidate(p.role, p.element, p.rarity, False, False).matches(need.kind))


def _all_matching_seen(pool: Pool, need: Requirement, chosen: tuple[int, ...]) -> bool:
    """五个槽位都被条件占满时，找到所有可能有加成的达标伙伴即可结束选人搜索。"""
    if need.count != SLOTS or len(chosen) != SLOTS:
        return False
    known = {person.profile.id for uid in chosen
             if (person := pool.people[uid]).profile and person.card.member.base}
    return _matching_profiles(pool, need) <= known


@dataclass
class Draft:
    """当前队只用实拍。首轮建立临时名单，后续按可能改善分配的候选决定是否再翻页。"""
    pool: Pool
    jobs: tuple[Job, ...]
    note: Callable[[str], None]
    seen: dict[int, Card] = field(default_factory=dict)
    reserve: tuple[Requirement, ...] = ()

    def _single(self, on_screen: frozenset[int], depth: int, last: bool) -> Advice:
        need = self.jobs[0].need
        uids = tuple(self.seen)
        cards = tuple(card.member for card in self.seen.values())
        sticky = self.pool.sticker_only()
        indices = choose(need, cards, self.reserve,
                         sticker_only=frozenset(i for i, uid in enumerate(uids) if uid in sticky))
        chosen = tuple(uids[i] for i in indices)
        picks = tuple(self.seen[uid] for uid in chosen)
        if not picks:
            return Advice((), not last, need.count)
        if last or sum(c.member.double for c in picks) == SLOTS or _all_matching_seen(self.pool, need, chosen):
            return Advice(picks, False, 0)
        row = [self.seen[uid].member for uid in on_screen]
        more = depth < 2 or (any(c.base for c in row) and
                            (sum(c.member.base for c in picks) < SLOTS or any(c.double for c in row)))
        return Advice(picks, more, 0)

    def _borrows_specialist(self, chosen: tuple[int, ...]) -> bool:
        """本队没选满，还要拿后队的双箭头当单黄用。只在首排触发一次额外观察。"""
        if len(chosen) >= SLOTS:
            return False
        future = {job.category for job in self.jobs[1:] if job.category}
        for uid in chosen:
            card = self.seen[uid].member
            if card.base and not card.double and any(self.pool.people[uid].predict(k).double for k in future):
                return True
        return False

    def decide(self, row: tuple[Card, ...], depth: int, *, last: bool) -> Advice:
        pool = self.pool
        current, *later = self.jobs
        present = set()
        for card in row:
            uid = pool.remember(card, current.category)
            if uid not in pool.used:
                self.seen[uid] = card
                present.add(uid)
        screen = frozenset(present)
        if not later and not pool.scouted:
            return self._single(screen, depth, last)

        has_bonus = any(c.member.base for c in row)
        if not pool.scouted:
            known = sum(item.profile is not None for item in pool.people.values())
            if not last and (has_bonus or depth < 2) and known < len(catalog().members):
                return Advice((), True, 0)
            pool.scouted = True
            self.note(f"本轮已看到 {len(pool.people)} 位伙伴，其中 {known} 位匹配打工索引")

        def predicted(job: Job):
            return tuple((uid, person.predict(job.category)) for uid, person in pool.available())

        future = tuple(Opening(job.need, job.rank, predicted(job)) for job in later)
        real = Opening(current.need, current.rank, tuple((uid, c.member) for uid, c in self.seen.items()))
        sticky = pool.sticker_only()
        allocation = allocate((real, *future), sticker_only=sticky, on_screen=screen)
        chosen = () if allocation.missing[0] else tuple(real.people[i][0] for i in allocation.indices[0])
        picks = tuple(self.seen[uid] for uid in chosen)
        more = not picks
        if not last and picks:
            # 即使当前这一排只有 XL/XXL，也不能跳过此前确认过、能改善整轮的 M/L。
            unseen = tuple((uid, card) for uid, card in predicted(current) if uid not in self.seen)
            if unseen:
                potential = replace(real, people=(*real.people, *unseen))
                best = allocate((potential, *future), sticker_only=sticky, on_screen=screen)
                more = best.score > allocation.score
            if any(not c.member.worker for c in picks) and (depth < 2 or has_bonus):
                # 上一队可能在首排就结束，旧名单不完整。不能一看到可用 XL 就跳过潜在的 M/L。
                known = {person.profile.id for _, person in pool.available() if person.profile}
                if _matching_profiles(pool, current.need) - known:
                    more = True
            if depth == 1 and has_bonus:
                if current.category is None and any(not c.member.double for c in picks):
                    more = True
                elif not more and self._borrows_specialist(chosen):
                    more = True
            if not later and _all_matching_seen(pool, current.need, chosen):
                more = False
        return Advice(picks, not last and more, sum(allocation.missing))

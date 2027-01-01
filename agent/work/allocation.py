"""整轮打工的最小费用流。伙伴共享一份容量，加成只属于该伙伴和该任务的组合。"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from .offers import Requirement
from .roster import Candidate, SLOTS


@dataclass(frozen=True, slots=True)
class Opening:
    need: Requirement
    rank: tuple[int, int]
    # 下标是本任务候选顺序。相同编号表示同一位伙伴，不代表卡面上的位置。
    people: tuple[tuple[int, Candidate], ...]
    amount: int | None = None


@dataclass(frozen=True, slots=True)
class Allocation:
    indices: tuple[tuple[int, ...], ...]
    covered: tuple[int, ...]
    missing: tuple[int, ...]
    # 仅比较同一组任务在不同可见候选下的分值。
    score: int = 0

    @property
    def complete(self) -> bool:
        return not any(self.missing)


@dataclass(slots=True)
class _Edge:
    to: int
    reverse: int
    capacity: int
    cost: int


class _Flow:
    """按最短增广路求解。反向边允许撤回先前的补位，整轮重新分配同一位伙伴。"""

    def __init__(self, size: int):
        self.graph: list[list[_Edge]] = [[] for _ in range(size)]

    def link(self, a: int, b: int, capacity: int, value: int = 0) -> _Edge:
        edge = _Edge(b, len(self.graph[b]), capacity, -value)
        self.graph[b].append(_Edge(a, len(self.graph[a]), 0, value))
        self.graph[a].append(edge)
        return edge

    def solve(self, start: int, end: int) -> int:
        total = 0
        while True:
            distance = [None] * len(self.graph)
            parent = [None] * len(self.graph)
            distance[start] = 0
            pending, queued = deque([start]), {start}
            while pending:
                node = pending.popleft()
                queued.remove(node)
                for edge in self.graph[node]:
                    if not edge.capacity:
                        continue
                    cost = distance[node] + edge.cost
                    if distance[edge.to] is not None and distance[edge.to] <= cost:
                        continue
                    distance[edge.to] = cost
                    parent[edge.to] = (node, edge)
                    if edge.to not in queued:
                        queued.add(edge.to)
                        pending.append(edge.to)
            if distance[end] is None or distance[end] >= 0:
                return total
            total -= distance[end]
            node = end
            while node != start:
                previous, edge = parent[node]
                edge.capacity -= 1
                self.graph[node][edge.reverse].capacity += 1
                node = previous


def allocate(jobs: tuple[Opening, ...], *, sticker_only: frozenset[int] = frozenset(),
             on_screen: frozenset[int] = frozenset()) -> Allocation:
    """只分配实际看过的卡，不把看不到的伙伴或箭头当作可用。

    先满足当前队和整轮条件，按主奖档位从高到低分配双箭头，再按同一顺序保留黄箭头。
    加成都相同才少用 XL、XXL。只允许无加成伙伴占用条件位。通用贴纸和少翻页只用于打破平局。
    两个可选集合只影响已有边的分数，不生成任何候选。
    未覆盖表示现有视野不足，不能当作红字提交或判定玩家没有相应伙伴。
    """
    if not jobs:
        return Allocation((), (), ())
    if any(not j.need.kind or not j.need.count for j in jobs):
        raise ValueError("整轮分配需要确定的条件和人数")
    if any(len({uid for uid, _ in j.people}) != len(j.people) for j in jobs):
        raise ValueError("同一项打工出现重复伙伴")
    people = sorted({person for job in jobs for person, _ in job.people})
    source, sink = 0, 1
    groups = 2 + len(people)
    graph = _Flow(groups + len(jobs) * 2)
    nodes = {person: 2 + i for i, person in enumerate(people)}
    for v in nodes.values():
        graph.link(source, v, 1)
    # 每个分量的全轮上界是全部槽位数。按此进位，低位相加不会冲掉一个高位。
    ranks = sorted({j.rank for j in jobs})
    base = SLOTS * len(jobs) + 1
    tier = {rank: base ** (len(ranks) - i - 1) for i, rank in enumerate(ranks)}
    span = base ** len(ranks)
    # 高位到低位依次为条件覆盖、逐档双、逐档黄、少补位、条件位黄、通用贴纸和同屏。
    # 每位最多占满所有槽。低档双不能挤掉高档双，也不拿高档单黄挤掉另一队的专属技能。
    worker = base**3
    coverage = base**4 * span**2
    edges = []
    for i, job in enumerate(jobs):
        required, spare = groups + i * 2, groups + i * 2 + 1
        graph.link(required, sink, job.need.count)
        graph.link(spare, sink, SLOTS - job.need.count)
        rank = tier[job.rank]
        # 条件优先级：当前队、整轮、各奖励档。所有加成相加也不能抵消一个条件位。
        hard = ((base * span if i == 0 else 0) + span + rank) * coverage
        base_value = rank * base**4
        pair_value = base_value * span
        assignments = []
        for pos, (person, card) in enumerate(job.people):
            bonus = pair_value * card.double + base_value * card.base
            if card.base and person in sticker_only:
                bonus += base
            if i == 0 and person in on_screen:
                bonus += 1
            if card.matches(job.need.kind):
                gain = hard + worker * card.worker + base**2 * card.base + bonus
                assignments.append((pos, True, graph.link(nodes[person], required, 1, gain)))
            if card.base and job.need.count < SLOTS:
                assignments.append((pos, False, graph.link(nodes[person], spare, 1, bonus)))
        edges.append(assignments)
    score = graph.solve(source, sink)
    indices = tuple(tuple(pos for pos, _, edge in row if not edge.capacity) for row in edges)
    covered = tuple(sum(needed for _, needed, edge in row if not edge.capacity) for row in edges)
    missing = tuple(j.need.count - n for j, n in zip(jobs, covered, strict=True))
    return Allocation(indices, covered, missing, score)

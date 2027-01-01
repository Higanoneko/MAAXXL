"""捐赠计划只看个人库存、各色剩余缺口和个人当日余量。索引按蓝、粉、金。"""

from __future__ import annotations

from dataclasses import dataclass, replace

Stars = tuple[int, int, int]


def allocate(stock: Stars, gaps: Stars, remaining: int) -> tuple[int, ...]:
    """一轮每色至多一颗，余数优先给库存最多的颜色。缺货或公会已满则顺延。"""
    if len(stock) != 3 or len(gaps) != 3 or any(
            type(v) is not int or v < 0 for v in (*stock, *gaps, remaining)):
        raise ValueError("许愿星数量无效")
    order: list[int] = []
    left = list(stock)
    capacity = [min(s, g) for s, g in zip(stock, gaps, strict=True)]
    while len(order) < remaining and any(capacity):
        for index in sorted(range(3), key=lambda i: -left[i]):
            if capacity[index] and len(order) < remaining:
                order.append(index)
                capacity[index] -= 1
                left[index] -= 1
    return tuple(order)


@dataclass(frozen=True)
class Donation:
    source: str
    stock: Stars
    used: int
    limit: int
    order: tuple[int, ...]
    pending: int = 0

    @property
    def next_color(self) -> int | None:
        return self.order[self.pending] if self.pending < len(self.order) else None

    @property
    def quantities(self) -> Stars:
        prefix = self.order[:self.pending]
        return prefix.count(0), prefix.count(1), prefix.count(2)

    @property
    def ready(self) -> bool:
        return 0 < self.pending == len(self.order)

    def advance(self) -> Donation:
        if self.next_color is None:
            raise ValueError("本次捐赠已到上限")
        return replace(self, pending=self.pending + 1)

"""纯数字和配额测试可在无账号截图的 CI 运行。"""

from itertools import product
import sys

import pytest
from tests import ROOT

sys.path.insert(0, str(ROOT / "agent"))

from guild.donation import Donation, allocate
from guild.vision import PERSONAL, counter, personal


def test_limits_and_stock_order():
    assert allocate((12, 9, 19), (311, 318, 325), 4) == (2, 0, 1, 2)
    assert allocate((11, 8, 17), (15, 15, 15), 3) == (2, 0, 1)
    assert allocate((19, 5, 4), (9, 9, 9), 4) == (0, 1, 2, 0)
    assert allocate((1, 12, 4), (1, 4, 4), 4) == (1, 2, 0, 1)
    assert allocate((9, 1, 2), (0, 4, 8), 4) == (2, 1, 2)
    assert allocate((0, 0, 7), (4, 4, 4), 4) == (2, 2, 2, 2)
    assert not allocate((0, 0, 0), (4, 4, 4), 4)
    assert not allocate((7, 8, 9), (0, 0, 0), 2)


def test_fill_without_exceeding_personal_or_guild_limits():
    for stock, gaps, left in product(product((0, 1, 3, 4), repeat=3), product((0, 1, 4), repeat=3), range(5)):
        order = allocate(stock, gaps, left)
        capacity = [min(n, gap) for n, gap in zip(stock, gaps)]
        assert len(order) == min(left, sum(capacity))
        assert all(order.count(i) <= cap for i, cap in enumerate(capacity))
        if left and order:
            assert stock[order[0]] == max(n for n, cap in zip(stock, capacity) if cap)


def test_plan_is_immutable_and_no_duplicate_step():
    plan = Donation("Pool", (1, 2, 3), 2, 4, (2, 1))
    waiting = plan.advance()
    assert plan.pending == 0 and plan.next_color == 2
    assert waiting.quantities == (0, 0, 1) and not waiting.ready
    done = waiting.advance()
    assert done.quantities == (0, 1, 1) and done.ready and done.next_color is None
    with pytest.raises(ValueError):
        done.advance()


@pytest.mark.parametrize("invalid", [-1, True, 1.5, None])
def test_invalid_counts_stop(invalid):
    with pytest.raises(ValueError):
        allocate((1, 2, invalid), (2, 2, 2), 3)


@pytest.mark.parametrize("label", ["今日捐赠许愿星数：", "今日捐贈：", "Donated today: ", "本日の寄付回数：", "오늘 기부 횟수: "])
def test_only_counter_suffix_is_used(label):
    assert counter(lambda _: label + "1＋2／4") == (1, 2, 4)
    assert counter(lambda _: label + "0 / 3") == (0, 0, 3)
    assert counter(lambda _: label + "1  +  / 4") is None
    assert counter(lambda _: label + "1/4 2/4") is None
    values = iter(("1+2/4", "1+3/4"))
    assert counter(lambda _: next(values)) is None


def test_wish_requires_all_own_positive_goals():
    def recognize(*values):
        def read(roi):
            x, y, _, _ = roi
            return next(v for v, (a, b, _, _) in zip(values, PERSONAL) if a <= x <= a+2 and b <= y <= b+1)
        return personal(read)

    assert recognize("0/0", "0/0", "0/0") == "new"
    assert recognize("10/10", "10/10", "10/10") == "ready"
    assert recognize("20/20", "20/20", "19/20") == "waiting"
    assert recognize("10/10", "10/10", "0/0") == "waiting"
    assert recognize("20/20", "20/20", "20/2") == "unknown"
    assert recognize("20/20", "20/20", "") == "unknown"

"""商品清单缓存（`market.catalog`）：编号、去重、跨屏累积、新鲜度。

用户 2026-09-20 定稿的做法：**先在程序内部把整屏商品读全（编号列表），再按可购买表逐件买**。
这样买 N 件只需要读一屏——逐格读一屏约 4.5 秒，而购买循环每买一件都要回选品节点一次。

缓存成立的前提是「隐藏已售完商品」被取消勾选：售完的商品仍然占着原来的格子，点击点不变。
所以这里同时钉住「买完一件之后**不作废**清单」这条语义。
"""

from __future__ import annotations

import pytest

from market.catalog import Catalog, overlap_length, screen_key
from market.infra.grid import CellRect, GridLayout
from market.infra.layout import DAILY_ITEM_TOTAL, PASS_ITEM_TOTAL
from market.infra.text import ZONE_FREE, ZONE_FULL_PRICE
from market.items import MarketItem


def make_items(names: list[str], *, cols: int = 5, row: int = 0) -> list[MarketItem]:
    items = []
    for index, name in enumerate(names, start=1):
        col = (index - 1) % cols
        items.append(
            MarketItem(
                index=index,
                cell=CellRect(x=col * 142, y=438, w=142, h=166, row=row, col=col),
                name=name,
                zone=ZONE_FULL_PRICE,
                price=10,
                click=(col * 142 + 70, 500),
            )
        )
    return items


def make_layout(items: list[MarketItem]) -> GridLayout:
    return GridLayout(
        cells=[item.cell for item in items],
        col_pitch=142,
        scale=1.0,
        price_tops=[572],
    )


@pytest.fixture
def catalog() -> Catalog:
    return Catalog()


# ---------------------------------------------------------------------------
# 编号与「已处理」
# ---------------------------------------------------------------------------


def test_numbering_follows_reading_order(catalog):
    items = make_items(["特卖型录", "速通票", "金酒铃"])
    screen = catalog.absorb(make_layout(items), items)
    assert [item.index for item in screen.items] == [1, 2, 3]
    assert [item.name for item in catalog.flatten()] == ["特卖型录", "速通票", "金酒铃"]


def test_done_is_tracked_per_cell_not_per_name(catalog):
    """实测同屏会出现两件同名商品（第一行与第三行都卖 `特卖型录`），
    所以「已处理」必须按**格**记，按名字记会连带跳过另一格。"""
    items = make_items(["特卖型录", "速通票", "特卖型录"])
    screen = catalog.absorb(make_layout(items), items)
    catalog.mark_done(screen, items[0])
    pending = [item.index for item in catalog.pending(screen)]
    assert pending == [2, 3], "同名但不同格的那一件必须还在待处理里"


def test_pending_is_fresh_after_absorb(catalog):
    items = make_items(["特卖型录"])
    screen = catalog.absorb(make_layout(items), items)
    assert len(catalog.pending(screen)) == 1
    catalog.mark_done(screen, items[0])
    assert catalog.pending(screen) == []


# ---------------------------------------------------------------------------
# 新鲜度：买完一件不作废，我们自己滑动了才作废
# ---------------------------------------------------------------------------


def test_absorb_makes_the_catalog_fresh(catalog):
    assert catalog.fresh is False
    catalog.absorb(make_layout(make_items(["特卖型录"])), make_items(["特卖型录"]))
    assert catalog.fresh is True


def test_buying_does_not_invalidate_the_cache(catalog):
    """买完一件商品后那一格会变成「已售完」，但格子没动 —— 清单必须继续有效。"""
    items = make_items(["特卖型录", "速通票"])
    screen = catalog.absorb(make_layout(items), items)
    catalog.mark_done(screen, items[0])
    # 重读同一屏：只把那一格标成售完，名字不变
    refreshed = make_items(["特卖型录", "速通票"])
    refreshed[0].sold_out = True
    catalog.absorb(make_layout(refreshed), refreshed)
    assert catalog.fresh is True
    assert len(catalog.screens) == 1, "同一屏原地更新，不该新增一屏"
    assert catalog.pending() == [refreshed[1]]


def test_invalidate_forces_a_reread(catalog):
    catalog.absorb(make_layout(make_items(["特卖型录"])), make_items(["特卖型录"]))
    catalog.invalidate()
    assert catalog.fresh is False


# ---------------------------------------------------------------------------
# 内容指纹：不含价格与售完状态
# ---------------------------------------------------------------------------


def test_screen_key_ignores_price_and_sold_out():
    before = make_items(["特卖型录", "速通票"])
    after = make_items(["特卖型录", "速通票"])
    for item in after:
        item.sold_out = True
        item.price = 0
    assert screen_key(before) == screen_key(after)


def test_screen_key_changes_when_the_content_changes():
    assert screen_key(make_items(["特卖型录"])) != screen_key(make_items(["速通票"]))


def test_only_consecutive_unchanged_swipes_count_and_overlap_preserves_done(catalog):
    first = make_items(["A", "B", "C", "D", "E", "F", "G", "H"], cols=4)
    screen = catalog.absorb(make_layout(first), first)
    catalog.mark_done(screen, first[4])
    catalog.before_swipe(screen)
    catalog.absorb(make_layout(first), first)
    assert catalog.unchanged_swipes == 1
    catalog.before_swipe(screen)
    second = make_items(["E", "F", "G", "H", "I", "J", "K", "L"], cols=4)
    new_screen = catalog.absorb(make_layout(second), second)
    assert catalog.unchanged_swipes == 0
    assert catalog.is_done(new_screen, second[0])
    assert not catalog.is_done(new_screen, second[4])


# ---------------------------------------------------------------------------
# 滑动后的重叠去重
# ---------------------------------------------------------------------------


def test_overlap_removes_the_rows_shared_by_two_screens():
    """滑一屏后，上一屏的尾部与这一屏的首部会重叠。"""
    first = make_items(["A", "B", "C", "D", "E", "F", "G", "H"], cols=4)
    # 滑一行之后：首部是上一屏的最后一行（E~H），后面接新的一行
    second = make_items(["E", "F", "G", "H", "I", "J", "K", "L"], cols=4)
    assert overlap_length(first, second) == 4
    catalog = Catalog()
    catalog.absorb(make_layout(first), first)
    catalog.absorb(make_layout(second), second)
    assert [item.name for item in catalog.flatten()] == [
        "A", "B", "C", "D", "E", "F", "G", "H", "I", "J", "K", "L",
    ]
    assert catalog.covered() == 12


def test_overlap_shorter_than_a_row_is_not_accepted():
    """少于一行时更可能是「两屏恰好有同名商品」，不是真重叠——少算一件比合错一件安全。"""
    first = make_items(["A", "B", "C", "D"], cols=4)
    second = make_items(["D", "E", "F", "G"], cols=4)
    assert overlap_length(first, second) == 0


def test_no_overlap_when_the_screens_are_unrelated():
    first = make_items(["A", "B", "C", "D"], cols=4)
    second = make_items(["W", "X", "Y", "Z"], cols=4)
    assert overlap_length(first, second) == 0


def test_complete_stops_at_the_daily_total():
    """当日总量是滑动浏览的停止条件之一：凑够就不必再滑。"""
    catalog = Catalog(total=3)
    items = make_items(["A", "B", "C"])
    catalog.absorb(make_layout(items), items)
    assert catalog.covered() == 3
    assert catalog.complete
    smaller = Catalog(total=DAILY_ITEM_TOTAL)
    smaller.absorb(make_layout(items), items)
    assert not smaller.complete


def test_pass_requires_verified_overlap_and_preserves_processed_items(catalog):
    first = make_items([str(n) for n in range(15)])
    top = catalog.absorb(make_layout(first), first, unread_row=True)
    assert not catalog.complete and catalog.total == PASS_ITEM_TOTAL
    catalog.mark_done(top, first[5])
    catalog.before_swipe(top)
    last = make_items([str(n) for n in range(5, 18)])
    bottom = catalog.absorb(make_layout(last), last)
    assert catalog.complete and catalog.covered() == 18
    assert catalog.is_done(bottom, last[0]) and not catalog.is_done(bottom, last[10])
    assert catalog.flatten()[-3:] == last[-3:]


def test_pass_rejects_a_fake_bottom_or_mismatched_row(catalog):
    first = make_items([str(n) for n in range(15)])
    for item in first[1:9]:
        item.zone = "discount"
    top = catalog.absorb(make_layout(first), first)
    assert not catalog.complete and catalog.total == PASS_ITEM_TOTAL
    for second in (["X", "Y", "Z"], ["?", *map(str, range(6, 18))], list(map(str, range(5, 17)))):
        last = make_items(second)
        catalog.before_swipe(top)
        catalog.absorb(make_layout(last), last)
        assert not catalog.complete


def test_complete_is_not_satisfied_by_junk_screens():
    """**真实事故的回归**：购买面板没关干净时整体重读，布局在面板上读出「1 行 × 6 列」的垃圾
    （商品名读成 `难模式`/`场券`）。垃圾清单会把「累计件数」顶到 15，于是当场判定
    「已收全当日 15 件」并收工——剩下的可购买项一件都没买（少买是静默失败）。

    判据因此改成「**当前这一屏自己**就有当日总量」，累计值不再参与。
    """
    catalog = Catalog(total=DAILY_ITEM_TOTAL)
    real = make_items([f"商品{i}" for i in range(1, 15)])
    catalog.absorb(make_layout(real), real)
    assert catalog.covered() == 14
    assert not catalog.complete
    # 一屏垃圾：6 格，累计到 20 —— 旧判据（covered >= 15）会把它当成收全
    junk = make_items(["难模式", "场券"], cols=6, row=1)
    catalog.absorb(make_layout(junk), junk)
    assert catalog.covered() >= DAILY_ITEM_TOTAL, "累计件数确实被顶到了 15 以上"
    assert not catalog.complete, "但「当前屏自己收全」不成立，所以不能收工"
    # 反过来：真的有一屏装下当日全部（15 件）时，照样立刻成立（优化没有被削弱）
    full = make_items([f"商品{i}" for i in range(1, 16)])
    catalog.absorb(make_layout(full), full)
    assert catalog.complete
    # 而重新读回**之前那一屏**时，「当前屏」要跟着回去，不能还停在那屏垃圾上
    catalog.absorb(make_layout(real), real)
    assert catalog.current().items == real
    assert not catalog.complete


def test_describe_lists_every_item_with_its_zone(catalog):
    items = make_items(["碎片重洗牌", "速通票"])
    items[0].zone = ZONE_FREE
    items[0].price = 0
    catalog.absorb(make_layout(items), items)
    text = catalog.describe()
    assert "#1 碎片重洗牌 免费 0" in text
    assert "#2 速通票 原价 10" in text

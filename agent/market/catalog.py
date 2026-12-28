"""一屏商品的**清单缓存**（用户 2026-09-20 定稿的「编号列表」做法）。

用户的原话：**先在程序内部把全部商品的信息读全（是否免费 / 是否打折 / 是否金币 / 名称），
再按用户定义的可购买表逐个购买**。

这么做的直接好处是省掉重复识别：逐格读一屏约 4.5 秒（15 格 × 0.3s），而购买循环每买一件
都要回到选品节点一次。若每轮重读整屏，买 5 件就是 5 遍识别；缓存之后**一屏只读一次**，
之后每轮只复核「这一件现在还能不能买」（一次 OCR）。

## 缓存为什么是安全的

买完一件商品后，它的格子会变成「已售完」，但**格子的位置不会动**——因为任务开始时已经
取消勾选「隐藏已售完商品」（`DailyMarketHideSoldFix`），售完的商品仍然占着原来的格子。
所以缓存的点击点在整屏期间一直有效。

**去掉那个勾选是这个缓存成立的前提。** 若「隐藏已售完商品」是开着的，买完一件商品整屏
会重排，缓存的点击点立刻全部失效——所以两件事是一套的，不能只做一件。

## 缓存的失效条件

- 我们自己滑动了商品区（换了一屏）；
- 复核目标格时发现「名字对不上」或「已经售完」——说明画面被别的东西改过（弹窗、误点），
  下一次整体重读。

## 编号与去重

`MarketItem.index` 是**屏内编号**（从左到右、从上到下，1 起）；`Catalog.flatten()` 再按屏的
顺序串成全局清单，并把滑动造成的**重叠格去掉**（按「上一屏的尾部 = 这一屏的首部」匹配，
匹配长度至少一整行才认）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .infra.layout import DAILY_ITEM_TOTAL, GridLayout
from .items import MarketItem
from .payment import Order


@dataclass
class Screen:
    """一屏的识别结果。"""

    key: str
    ordinal: int
    layout: GridLayout
    items: list[MarketItem] = field(default_factory=list)


def screen_key(items: list[MarketItem]) -> str:
    """一屏的内容指纹：逐格的「列 + 名字」串起来。

    **刻意不含价格与是否售完**：买完一件商品后那一格会变成「已售完」，指纹要能不受影响
    ——否则缓存会把自己当成新的一屏，编号与「已处理」标记全部作废。
    """
    return "|".join(f"{col}:{name}" for col, name in (item.signature_key() for item in items))


def overlap_length(previous: list[MarketItem], current: list[MarketItem]) -> int:
    """上一屏的尾部与这一屏的首部有多少格是同一批商品（滑动后的重叠）。

    取**最大**的 k（k ≤ 两屏格数较小者），要求上一屏最后 k 格的指纹等于这一屏前 k 格。
    另要求 k 至少是**一整行**——少于一行时更可能是「两屏恰好有同名商品」而不是真重叠，
    少算一件比把两件不同的商品合成一件安全。
    """
    if not previous or not current:
        return 0
    cols = max(1, max(item.cell.col for item in previous) + 1)
    limit = min(len(previous), len(current))
    for k in range(limit, 0, -1):
        if k < cols:
            break
        tail = [item.signature_key() for item in previous[-k:]]
        head = [item.signature_key() for item in current[:k]]
        if tail == head:
            return k
    return 0


class Catalog:
    """一次任务内读到的商品清单。挂在运行态上（`utils.session.Session.catalog`）。

    **不做持久化、不跨任务**：它是「本次运行读了什么」的局部变量，任务结束即失效。
    """

    def __init__(self, total: int | None = DAILY_ITEM_TOTAL) -> None:
        self.total = total
        self.screens: list[Screen] = []
        # 已经处理过的格（屏指纹, 屏内编号）。**按格而不是按名字**——同名商品同屏可能出现
        # 两次（实测第一行与第三行都卖 `特卖型录`），按名字会连带跳过另一格。
        self.done: set[tuple[str, int]] = set()
        # 当前屏是否**就是**缓存里那一屏且没被我们自己滑动过。
        # 买完东西后仍然为 True（格子没动），所以购买循环不需要重读整屏。
        self.fresh: bool = False
        self.order: Order | None = None
        self.swipes: int = 0
        self.unchanged_swipes = 0
        self._before_swipe: str | None = None
        self.notes: list[str] = []
        # 「当前屏」由 `absorb` 记账，不由 `screens[-1]` 推：重新读到一屏**见过**的画面时
        # 指纹会命中已有那一屏（原地更新，不新增一屏），此时 `screens[-1]` 还是上一次的新屏，
        # 拿它当「当前屏」就会挑到已经滑走的那一屏的格子。
        self._current: Screen | None = None

    # -- 写入 -----------------------------------------------------------------

    def absorb(self, layout: GridLayout, items: list[MarketItem]) -> Screen:
        """登记一屏的识别结果；已见过的屏原地更新（不新增屏、不改编号）。

        屏的身份用**内容指纹**（每格的「列 + 名字」），不是滚动位置：滑动后格子会重新对齐，
        纵向坐标可能一模一样，只有内容能区分两屏。
        """
        key = screen_key(items)
        if self._before_swipe is not None:
            self.unchanged_swipes = self.unchanged_swipes + 1 if self._before_swipe == key else 0
            self._before_swipe = None
        for screen in self.screens:
            if screen.key == key:
                screen.layout = layout
                screen.items = items
                self.fresh = True
                self._current = screen
                return screen
        screen = Screen(key=key, ordinal=len(self.screens) + 1, layout=layout, items=items)
        overlap = overlap_length(self.screens[-1].items, items) if self.screens else 0
        if overlap:
            self.notes.append(f"第 {screen.ordinal} 屏与上一屏重叠 {overlap} 格（滑动后的正常重叠）")
            previous = self.screens[-1]
            for old, new in zip(previous.items[-overlap:], items[:overlap]):
                if self.is_done(previous, old):
                    self.mark_done(screen, new)
        self.screens.append(screen)
        self.fresh = True
        self._current = screen
        return screen

    def before_swipe(self, screen: Screen) -> None:
        """记录滑动前的内容。Pipeline 完成手势后，由下一帧的 absorb 比对。"""
        self.swipes += 1
        self._before_swipe = screen.key
        self.invalidate()

    def invalidate(self) -> None:
        """作废「当前屏就是缓存里那一屏」的判断，下一轮整体重读。"""
        self.fresh = False

    def mark_done(self, screen: Screen, item: MarketItem) -> None:
        self.done.add((screen.key, item.index))

    def is_done(self, screen: Screen, item: MarketItem) -> bool:
        return (screen.key, item.index) in self.done

    # -- 读取 -----------------------------------------------------------------

    def current(self) -> Screen | None:
        return self._current

    def pending(self, screen: Screen | None = None) -> list[MarketItem]:
        """这一屏里还没处理过的格。"""
        screen = screen or self.current()
        if screen is None:
            return []
        return [item for item in screen.items if not self.is_done(screen, item)]

    def flatten(self) -> list[MarketItem]:
        """全局清单：按屏的顺序串起来，去掉滑动造成的重叠。**这就是「编号列表」。**"""
        flat: list[MarketItem] = []
        for index, screen in enumerate(self.screens):
            items = screen.items
            if index:
                items = items[overlap_length(self.screens[index - 1].items, items) :]
            flat.extend(items)
        return flat

    def covered(self) -> int:
        """去重后一共读到多少件商品。"""
        return len(self.flatten())

    @property
    def complete(self) -> bool:
        """**当前这一屏自己**是不是已经把当日总量读全了（滑动浏览的停止条件之一）。

        判据刻意用「这一屏的格数」，不用「累计去重后的件数」：累计值会被**读坏的一屏**
        灌水——实测过一次真实事故：购买面板还没关掉时整体重读，布局在面板上读出
        「1 行 × 6 列」的垃圾（商品名读成 `难模式`/`场券`），那两件垃圾把累计件数顶到了 15，
        于是**当场判定「已收全当日 15 件」并收工**，剩下的可购买项一件都没买。
        少买是静默失败，比多滑一屏贵得多。

        受支持的 16:9 基线一屏正好是 15 件；垃圾屏只有几格，因此不会误判完成。
        """
        screen = self.current()
        return self.total is not None and screen is not None and len(screen.items) >= self.total

    def describe(self) -> str:
        """一行清单，写进日志（用户要的「编号列表」在这里可见）。"""
        return "；".join(item.summary(number=i) for i, item in enumerate(self.flatten(), 1))

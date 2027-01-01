"""每日市集的识别流程：**先读全清单，再按用户规则逐件买**（用户 2026-09-20 定稿的顺序）。

## 一轮里发生什么

```
复核每日市集页签
   ↓
┌─ 清单是新鲜的吗？不是 → 逐格读这一屏 → 记进 catalog（编号列表）
│        ↓
│  按购买规则从**当前屏**待处理的格里挑一件
│        ↓ 挑到了 → 返回点击点（动作侧点它）
│        ↓ 没挑到
│  复核发现画面变了？ → 清单作废、整体重读（不消耗滑动次数）
│  还能滑？ → 请求 Pipeline 滑动一次 → 取新帧并重新识别
└─ 滑不动 = 到底 → 以「收工」命中返回
```

「清单新鲜」由 `catalog.fresh` 表示。滑动或当前格复核不符时作废。购买后仍可复用清单，
因为取消勾选「隐藏已售完商品」之后，售完的商品仍然占着原来的格子。
这也是为什么「取消勾选」与「清单缓存」是一套的（见 `catalog` 的模块注释）。

## 为什么「没有可买的目标」是一次成功识别

本节点识别不命中时，框架会让父节点继续重试 `next`，不会直接进入本节点的 `on_error`。
所以收工判据必须作为一次成功识别返回，由同一节点上的动作据 `detail["done"]` 结束任务。

## 页面身份、购买面板、弹窗、`next` 分流留在 Pipeline

这里只做「框架字段表达不了的判断」：同帧的复杂识别、跨轮的清单累积、组合取舍。
"""

from __future__ import annotations

import traceback
from dataclasses import dataclass
from time import perf_counter

from maa.context import Context

from utils.game_text import KOREAN_MODEL
from utils.params import as_bool, node_field
from utils.session import Session, session_of
from utils.status import Status

from .catalog import Catalog
from .currency import ESSENCE, list_currency
from .cycle import Phase
from .fragments import match_fragment
from .wallet import balance
from .art import match_cell_art
from .infra.badge import load_badge_templates
from .infra.grid import GridLayout
from .infra.layout import has_unread_row, visible_grid
from .infra.text import (
    SOLDOUT_KOREAN, Token, ZONE_COIN, ZONE_DISCOUNT, ZONE_ESSENCE, ZONE_FREE, ZONE_FULL_PRICE, ZONE_WORK,
    is_sold_out,
)
from .items import (
    DEFAULT_THRESHOLD, MarketItem, OverlapPrices, cell_regions, complete_work_price, price_number_min_x,
    price_text_box, read_cell, read_items,
)
from .ocr import read_tokens
from utils.paths import IMAGE_DIR
from .work import describe_work_item, unselected_singles, weekly_stock_complete
from .rules import COIN_PREFIX, DISCOUNT_PREFIX, BuyRules, rules_from_attach

# attach 的兜底值（只在载体节点缺键时用到；权威值在 `pipeline/market/daily.json`）。
DEFAULT_BADGE_ROI = (0, 410, 720, 716)
DEFAULT_GRID_ROI = (0, 415, 720, 655)

# 「收工」时返回的框：屏幕左上角的 40×40。这里没有可点元素，动作节点也不会真去点
# （它据 `done` 直接分流），选这个位置只是为了让返回的框远离任何商品格。
EXIT_BOX = (0, 0, 40, 40)

# 保护上限只用于报告异常，不能作为到底的依据。
MAX_SWIPES = 6

# 徽标母版进程内缓存一次（读盘 + 缩放）。
_TEMPLATES: dict | None = None


@dataclass
class PickOutcome:
    """一次选品的结果。**框架无关**，由 `custom/reco/daily_market.py` 转成 `AnalyzeResult`。"""

    done: bool = False
    failed: bool = False
    scroll: bool = False
    unhide: bool = False
    check_tickets: bool = False
    money: int | None = None
    reason: str = ""
    item: MarketItem | None = None
    click: tuple[int, int] | None = None
    bought_anything: bool = False
    screen: int = 0

    @property
    def box(self) -> tuple[int, int, int, int]:
        """返回给框架的框：点中心的 4×4（点在哪由识别算出来，不是固定坐标）。"""
        if self.done or self.click is None:
            return EXIT_BOX
        x, y = self.click
        return x - 2, y - 2, 4, 4

    def detail(self) -> dict:
        return {
            "done": self.done,
            "failed": self.failed,
            "scroll": self.scroll,
            "unhide": self.unhide,
            "check_tickets": self.check_tickets,
            "money": self.money,
            "reason": self.reason,
            "item": self.item.display if self.item else "",
            "zone": self.item.zone if self.item else "",
            "zone_text": self.item.zone_text() if self.item else "",
            "price": self.item.price if self.item else None,
            "currency": self.item.currency if self.item else "",
            "stock": self.item.stock_text() if self.item else "",
            "screen": self.screen,
            "index": self.item.index if self.item else 0,
            "click": list(self.click) if self.click else None,
        }


def analyze(context: Context, argv, node_name: str) -> PickOutcome | None:
    """Custom 识别的入口：带上异常兜底（框架的 Python 绑定会把异常吞成「这次不命中」）。"""
    status = Status(context, node_name)
    try:
        return pick(
            context,
            node_name=node_name,
            image=argv.image,
            session=session_of(int(getattr(argv.task_detail, "task_id", 0) or 0)),
            status=status,
        )
    except Exception as error:  # noqa: BLE001 - 兜底：异常必须出现在日志里
        traceback.print_exc()
        status.warn(f"识别抛异常：{type(error).__name__}: {error}")
        return PickOutcome(failed=True, reason="识别异常，停止购买")


def pick(
    context: Context,
    *,
    node_name: str,
    image,
    session: Session,
    status: Status,
) -> PickOutcome:
    """选一件该买的商品；没有可买的时候返回「收工」。

    `image` 必须是 **BGR**（与 `cv2.imread` 一致）：币种判据看的是蓝通道。
    """
    node = context.get_node_data(node_name) or {}
    attach = read_attach(context, node, session)
    status.debug(attach_summary(attach))
    rules = rules_from_attach(attach, as_bool=as_bool)
    if node_name != rules.market + "Pick":
        return PickOutcome(failed=True, reason="市集类型与选品入口不一致")
    if rules.essence_market:
        status.debug(f"精华市集：名单包含 {len(rules.fragment_names)} 种碎片")
    elif rules.work_market:
        status.note(f"打工市集：购买{'开' if rules.buy_work else '关'}，勾选 {len(rules.work_names)} 项")
    else:
        status.debug(
            f"购买规则：免费必买；打折 {'开' if rules.buy_discount else '关'}"
            f"（{len(rules.discount_names)} 项）；金币 {'开' if rules.buy_coin else '关'}"
            f"（{len(rules.coin_names)} 项）"
        )

    if not page_ok(context, image, attach, status):
        market = "打工" if rules.work_market else "精华" if rules.essence_market else "每日"
        return PickOutcome(failed=True, reason=f"未确认{market}市集页签，停止购买")

    catalog = catalog_of(session)
    preview = as_bool(attach.get("preview_only"))
    cycle = session.market_cycle
    if cycle:
        if node_name != cycle.limits.market + "Pick" or preview:
            return PickOutcome(failed=True, reason="刷新任务类型不一致或处于预览模式")
        if cycle.phase is not Phase.STOP:
            cycle.check_money(balance(image, cycle.limits.currency))
        if cycle.phase is Phase.STOP:
            status.note(f"停止刷新：{cycle.reason}，已确认换货 {cycle.rounds} 次")
            return PickOutcome(done=True, reason=cycle.reason)
        if cycle.phase in (Phase.PROBE, Phase.RECEIPT):
            return PickOutcome(check_tickets=True)
        if cycle.phase is not Phase.SHOP:
            return PickOutcome(failed=True, reason="尚未确认扣券或购买余额")
    if rules.essence_market:
        # 实拍为 5 + 5 + 2，存在不可见商品行时仍继续读下一屏。
        catalog.total = 12
    work_preview = rules.work_market and (preview or not rules.has_paid_targets)
    if rules.work_market:
        catalog.total = None  # 由完整周商品表或连续滑动后的内容判定到底。
        if not work_preview:
            checked = context.run_recognition("DailyMarketCheckedBox", image)
            unchecked = context.run_recognition("DailyMarketUncheckedBox", image)
            if bool(checked and checked.hit) == bool(unchecked and unchecked.hit):
                return PickOutcome(failed=True, reason="无法确认隐藏已售完状态")
            if checked and checked.hit:
                if session.hide_sold_toggled:
                    return PickOutcome(failed=True, reason="隐藏设置在购买期间发生变化")
                return PickOutcome(unhide=True)
    pool = list(rules.pool)
    allow_scroll = as_bool(attach.get("allow_scroll"), default=True)

    while True:
        read_this_round = False
        if not catalog.fresh:
            problem = absorb_screen(context, image, attach, rules, catalog, status, work_preview=work_preview,
                                    full_prices=bool(preview or cycle or work_preview))
            if problem is not None:
                return problem
            read_this_round = True

        screen = catalog.current()
        if screen is None:  # pragma: no cover - absorb_screen 保证非空
            return PickOutcome(failed=True, reason="商品清单为空")

        if cycle and read_this_round:
            if cycle.previous:
                cycle.check_stock(stock_names(screen))
                if cycle.phase is Phase.STOP:
                    return PickOutcome(failed=True, reason=cycle.reason)
                status.note(f"已确认第 {cycle.rounds} 次换货，剩余 {cycle.tickets} 张刷新券")
            for item in screen.items:
                # 目标已出现却不能核价时不得把它刷走。售完的格子不在此列。
                targeted = (item.name in rules.fragment_names if rules.essence_market
                            else rules.permits_paid(item.zone, item.name))
                if targeted and not item.sold_out and not rules.payment_matches(item):
                    return PickOutcome(failed=True, reason=f"未确认「{item.display}」价格，停止刷新")

        if preview or work_preview:
            status.note(f"市集仅预览，本屏 {len(screen.items)} 格，去重后已读 {catalog.covered()} 格")
            target, stale = None, False
        else:
            target, stale = choose_target(
                context, image, catalog, screen, rules, pool, attach, status,
                verify=not read_this_round,
            )
        if target is not None:
            money = None
            if cycle and target.currency == cycle.limits.currency and target.zone != ZONE_FREE:
                money = cycle.money
                if money is None or money - target.price < cycle.limits.money:
                    cycle.stop(f"购买「{target.display}」将低于保留量，保留当前货架")
                    status.note(cycle.reason)
                    return PickOutcome(done=True, reason=cycle.reason)
            elif rules.essence_market:
                money = balance(image, ESSENCE)
                if money is None:
                    return PickOutcome(failed=True, reason="未确认精华余额")
                if target.price > money:
                    status.note(f"精华不足，跳过「{target.display}」")
                    continue
            return PickOutcome(
                item=target,
                money=money,
                click=target.click,
                bought_anything=bool(session.bought),
                screen=screen.ordinal,
            )
        if stale:
            # 复核发现画面与缓存对不上（弹窗、误点、别的进程改了画面）：整体重读，
            # **不消耗滑动次数**——这不是「这一屏没有可买的」。
            continue

        # 收工判据按顺序判，并把**具体是哪一条**写进日志：只说「没有可买的目标」时
        # 看不出是「已经买完了」还是「滑动被关掉了」还是「到底了」。
        # 周表限定每个名字的全部规格。只在已逐格处理或售罄时提前结束，预览仍读完整货架。
        if rules.work_market and not work_preview and weekly_stock_complete(screen.items, names=rules.work_names):
            selected = (i for i in screen.items if i.display in rules.work_names)
            if all(i.sold_out or (catalog.is_done(screen, i) and rules.wants(i)) for i in selected):
                reason = "打工市集已核齐勾选商品的全部规格，无需继续翻页"
                break
        unread = has_unread_row(image, screen.layout)
        if rules.work_market and not unread and weekly_stock_complete(catalog.flatten()):
            reason = f"打工市集已核对 {catalog.covered()} 个货位，无需重复滑动"
            break
        if catalog.complete and not unread:
            reason = f"已收全当日 {catalog.total} 件商品，没有可买的目标了"
            break
        if not allow_scroll:
            reason = "节点配置关掉了纵向滑动（allow_scroll=false），本屏没有可买的目标"
            break
        if not any(item.name or item.raw_text for item in screen.items):
            return PickOutcome(failed=True, reason="缺少可核对的商品名称，无法判断到底")
        if catalog.unchanged_swipes >= 2:
            if unread:
                kind = "打工" if rules.work_market else "每日市集"
                return PickOutcome(failed=True, reason=f"滑动未生效，仍有未读的{kind}商品行")
            reason = "商品区已到底（连续两次滑动后商品内容均未变化）"
            break
        if catalog.swipes >= MAX_SWIPES:
            return PickOutcome(failed=True, reason="达到滑动上限，仍未确认到底")
        catalog.before_swipe(screen)
        status.note(f"当前屏无可买目标，请求第 {catalog.swipes} 次滑动")
        return PickOutcome(scroll=True, screen=screen.ordinal)

    if preview and not rules.work_market:
        candidates = [item.display for item in rules.plan(catalog.flatten())]
        reason = f"仅预览 {catalog.covered()} 件，候选商品：{candidates}，不打开购买面板"
    if work_preview:
        status.note(f"打工市集去重清单（{catalog.covered()} 格）：{catalog.describe()}")
    if cycle:
        if session.failed:
            cycle.stop("本轮有未确认的购买，保留当前货架")
        elif not catalog.complete:
            cycle.stop("未能核对完整货架，停止用券")
        elif any(rules.unresolved(item) for item in catalog.flatten()):
            cycle.stop("有未识别的可售商品或报价，保留当前货架")
        else:
            cycle.ready(stock_names(catalog.screens[0]))
        if cycle.phase is Phase.RENEW:
            return PickOutcome(check_tickets=True)
        reason = f"{cycle.reason}，已确认换货 {cycle.rounds} 次"
    status.note(f"收工：{reason}")
    return PickOutcome(
        done=True,
        reason=reason,
        bought_anything=bool(session.bought),
        screen=catalog.current().ordinal if catalog.current() else 0,
    )


def stock_names(screen) -> tuple[str, ...]:
    """按格子对齐前两排。空位保留位置，售罄格只取展示名。"""
    names = {i.cell.row * 5 + i.cell.col: i.name or i.raw_text for i in screen.items}
    return tuple(names.get(index, "") for index in range(10))


# ---------------------------------------------------------------------------
# 一屏：逐格读 + 登记进清单
# ---------------------------------------------------------------------------


def absorb_screen(
    context: Context,
    image,
    attach: dict,
    rules: BuyRules,
    catalog: Catalog,
    status: Status,
    *,
    work_preview: bool = False,
    full_prices: bool = False,
) -> PickOutcome | None:
    """只读取当前识别帧。无布局或无内容时中断，避免误报正常收工。"""
    started = perf_counter()
    layout = visible_grid(image)
    work = attach.get("market") == "work"
    essence = attach.get("market") == "essence"
    if not layout.cells:
        status.warn(f"没有检出商品格（{layout.note}），无法逐格识别")
        return PickOutcome(failed=True, reason=f"没有检出商品格：{layout.note}")
    status.debug(f"布局：{layout.summary()}")

    threshold = float(attach.get("ocr_threshold") or DEFAULT_THRESHOLD)
    badge_roi = tuple(int(v) for v in (attach.get("badge_roi") or DEFAULT_BADGE_ROI))
    read = make_ocr(context, image)
    ocr_seconds = 0.0
    price_reads = 0

    def ocr(roi, expected, threshold):
        nonlocal ocr_seconds, price_reads
        price_reads += 1
        before = perf_counter()
        tokens = read(roi, expected, threshold)
        ocr_seconds += perf_counter() - before
        return tokens

    defer = frozenset()
    if not full_prices and work:
        defer = unselected_singles(rules.work_names)
    elif not full_prices and essence:
        defer = frozenset(rules.pool).difference(rules.fragment_names)
    elif not full_prices:
        excluded = frozenset(rules.discount_names if rules.buy_discount else ()).union(
            rules.coin_names if rules.buy_coin else ())
        if not catalog.overlap_prices or catalog.overlap_prices.excluded != excluded:
            catalog.overlap_prices = OverlapPrices(excluded)
    prices = None if full_prices or work or essence else catalog.overlap_prices
    before_hits = prices.hits if prices else 0
    items = read_items(
        image,
        layout,
        ocr=ocr,
        pool=list(rules.pool),
        templates=None if work or essence else badge_templates(),
        badge_roi=badge_roi,
        threshold=threshold,
        free_by_price=not (work or essence) and as_bool(attach.get("free_by_price"), default=True),
        fragments=essence,
        work=work,
        defer_names=defer,
        overlap_prices=prices,
    )
    if work:
        if (defer and (not weekly_stock_complete(items, names=rules.work_names)
                       or any(not i.sold_out and i.display in rules.work_names and not rules.wants(i) for i in items))):
            items = [complete_work_price(image, layout, item, ocr, threshold) for item in items]
        items = [
            describe_work_item(image, layout, item, preview=work_preview, ocr=ocr, threshold=threshold)
            for item in items
        ]
    if not items:
        return PickOutcome(failed=True, reason="检出网格但未读到商品")
    screen = catalog.absorb(layout, items, unread_row=has_unread_row(image, layout))
    # 价格 OCR 和图片比对有重叠，用总时间和 OCR 时间分别定位瓶颈。
    status.debug(
        f"读货架第 {screen.ordinal} 屏 {len(items)} 格用时 {perf_counter() - started:.2f} 秒，"
        f"其中价格 OCR {ocr_seconds:.2f} 秒，读价 {price_reads} 格，"
        f"略过 {sum(i.price_deferred for i in items)} 格，复用 {prices.hits - before_hits if prices else 0} 格"
    )
    log_screen(items, status)
    return None


def log_screen(items: list[MarketItem], status: Status) -> None:
    """把这一屏读到的清单写进日志（用户要的「编号列表」就长这样）。

    分类汇总写入文件，逐格明细只在 DEBUG 模式下记录。
    """
    free = [item.display for item in items if item.zone == ZONE_FREE]
    fifty = [item.display for item in items if item.zone == ZONE_DISCOUNT and item.discount == 50]
    twenty = [item.display for item in items if item.zone == ZONE_DISCOUNT and item.discount == 20]
    other_discount = [
        item.display for item in items if item.zone == ZONE_DISCOUNT and item.discount not in (20, 50)
    ]
    coin = [item.display for item in items if item.zone == ZONE_COIN]
    full = [item.display for item in items if item.zone == ZONE_FULL_PRICE and not item.sold_out]
    sold = [item.display for item in items if item.sold_out]
    work = [item.display for item in items if item.zone == ZONE_WORK]
    shards = [item.display for item in items if item.zone == ZONE_ESSENCE]
    if shards:
        status.note(f"精华市集碎片：{shards}")
    if work:
        status.note(f"打工代币商品：{work}")
    if free:
        status.note(f"免费（FREE 徽标或价格 0）：{free}")
    if fifty:
        status.note(f"打折 50%：{fifty}")
    if twenty:
        status.note(f"打折 20%：{twenty}")
    if other_discount:
        status.note(f"打折（百分比没读出）：{other_discount}")
    if coin:
        status.note(f"金币商品（已确认金币图标）：{coin}")
    status.debug(f"原价（不买）：{full}")
    if sold:
        status.note(f"已售完：{sold}")
    status.debug("编号清单：" + "；".join(item.summary() for item in items))


# ---------------------------------------------------------------------------
# 选一件
# ---------------------------------------------------------------------------


def choose_target(
    context: Context,
    image,
    catalog: Catalog,
    screen,
    rules: BuyRules,
    pool: list[str],
    attach: dict,
    status: Status,
    *,
    verify: bool,
) -> tuple[MarketItem | None, bool]:
    """从**当前屏**挑一件该买的。返回 `(目标, 是否需要整体重读)`。

    只从当前屏挑：清单里早先几屏的格子已经滑出画面，缓存的点击点不再指向那一件。

    `verify=True` 时（这一轮用的是缓存、没有重读整屏）**先复核目标格**：复核一次只花一次
    价格 OCR 与图片复核，而它挡住的是「点错商品」——清单是上一轮读的，中间可能弹过窗、被别的进程改过画面。
    """
    pending = catalog.pending(screen)
    target = rules.pick(pending)
    if target is None:
        for item in pending:
            reason = rules.reason(item)
            if reason:
                status.debug(f"不买「{item.display}」：{reason}")
        return None, False

    if verify:
        threshold = float(attach.get("ocr_threshold") or DEFAULT_THRESHOLD)
        if not cell_still_matches(image, screen.layout, target, make_ocr(context, image), pool, threshold):
            status.warn(
                f"复核「{target.display}」时发现该格与清单对不上（画面被改过？），整体重读这一屏"
            )
            catalog.invalidate()
            return None, True

    status.note(
        f"选中「{target.display}」（{target.zone_text()}，{target.price_text()}"
        + (f"，{target.stock_text()}" if target.stock_text() else "")
        + f"），点 {target.click}"
    )
    catalog.mark_done(screen, target)
    return target, False


def cell_still_matches(
    image,
    layout: GridLayout,
    item: MarketItem,
    ocr,
    pool: list[str],
    threshold: float,
) -> bool:
    """这一格现在还是不是清单里那一件（且还能买）。**纯比对，不改状态。**"""
    _roi, price_roi = cell_regions(image, layout, item.cell)
    price_roi = price_text_box(price_roi, item.name, work=item.zone == ZONE_WORK)
    parsed = read_cell(
        ocr(price_roi, [".+"], threshold), [], price_box=price_roi,
        price_min_x=price_number_min_x(price_roi, item.cell),
    )
    if parsed["sold_out"] or parsed["limit"] == 0 or parsed["price"] != item.price:
        return False
    if list_currency(image, layout, item.cell, price_roi) != item.currency:
        return False
    match = match_fragment if item.zone == ZONE_ESSENCE else match_cell_art
    art = match(image, layout, item.cell)
    return bool(art.name and art.name == item.display)


# ---------------------------------------------------------------------------
# 与框架 / 节点配置的接口
# ---------------------------------------------------------------------------


def make_ocr(context: Context, image):
    """把框架的 `run_recognition_direct` 包成 `market.items.Ocr`（注入式，便于测试）。"""

    def ocr(roi: tuple[int, int, int, int], expected: list[str], threshold: float) -> list[Token]:
        tokens = read_tokens(context, image, roi, expected, threshold)
        # 默认模型在已售完的韩语格上读到低分的「苦」。补查只允许将格子标为售完，
        # 不能把另一模型的猜测当价格，也不必在每个数字格上做第二遍 OCR。
        if any(is_sold_out(t.text) or any(c.isdigit() for c in t.text) for t in tokens):
            return tokens
        sold = read_tokens(context, image, roi, [SOLDOUT_KOREAN], max(threshold, 0.90), model=KOREAN_MODEL)
        return [t for t in sold if is_sold_out(t.text)] or tokens

    return ocr


def read_attach(context: Context, node: dict, session: Session) -> dict:
    """读节点自己的 `attach`；填了 `carrier` 时改为读那个数据载体节点。

    载体节点名记进运行态：`attach` 的顶层是扁平参数，把 `carrier` 留在里面会和业务参数混在
    一起。
    """
    attach = node_field(node, "attach") or {}
    carrier = attach.get("carrier")
    if not carrier:
        return attach
    session.carrier = str(carrier)
    carrier_attach = node_field(context.get_node_data(str(carrier)) or {}, "attach") or {}
    merged = dict(carrier_attach)
    merged.update({k: v for k, v in attach.items() if k != "carrier"})
    return merged


def attach_summary(attach: dict) -> str:
    """`attach` 的体检行：载体读不到、或 PI 的勾选没被应用时，能一眼看出来。

    实测踩过：`carrier` 指向的节点没在 bundle 里时 `get_node_data` 返回 None，读到的
    `attach` 是空字典，于是两份名单都成了空的——**画面上一切正常，只是什么都不买**，
    属于最难发现的一类失败。

    两个数字都要看：
    - `pool` 是**权威全名表**（写在载体节点里），它正常说明载体读到了；
    - `pick_*` 是**逐件勾选的结果**（由 PI 的 checkbox case 注入），它才是规则真正的输入。
      直接跑 `tools/device.py run DailyMarketPick` 而不带 PI 覆盖时它必然是 0——那不是 bug，
      是「用户一件都没勾」。
    """
    discount = sum(1 for key in attach if str(key).startswith(DISCOUNT_PREFIX))
    coin = sum(1 for key in attach if str(key).startswith(COIN_PREFIX))
    work = sum(1 for key in attach if str(key).startswith("pick_work_") and attach[key] is True)
    return (
        f"attach 键 {sorted(attach) or '（空——载体节点没读到）'}；"
        f"商品池 {len(attach.get('pool') or [])} 项；"
        f"逐件勾选 打折 {discount} / 金币 {coin} / 打工 {work} 项"
    )


def catalog_of(session: Session) -> Catalog:
    """取本次任务的商品清单缓存（第一次调用时建）。"""
    if session.catalog is None:
        session.catalog = Catalog()
    return session.catalog


def badge_templates() -> dict:
    """三张徽标母版（进程内缓存一次）。"""
    global _TEMPLATES
    if _TEMPLATES is None:
        _TEMPLATES = load_badge_templates(IMAGE_DIR)
    return _TEMPLATES


def page_ok(context: Context, image, attach: dict, status: Status) -> bool:
    """页面身份判据（每次选商品前都要确认）。

    上一代实测过页签校验失败时在别的市集按商品名命中同名商品、按其上限买走的后果。
    """
    page_node = attach.get("page_node")
    if not page_node:
        status.warn("未配置市集身份节点，停止购买")
        return False
    # 调用同一 Pipeline 识别定义，仅核对当前帧，不执行动作或后继。
    detail = context.run_recognition(str(page_node), image)
    if detail is not None and detail.hit:
        return True
    status.warn(f"当前帧未命中市集身份节点 {page_node}")
    return False

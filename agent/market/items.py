"""逐格读出商品信息（用户定稿的识别顺序：**先框定商品，再逐商品框识别详细**）。

## 为什么改成逐格

早期是「整屏一遍 OCR，再按坐标把文字配到格子」。那条路上抓到的 bug **全部是归属错配**：

- 徽标跨行：第 1 行的 `FREE!` 配给了第 2 行一件 20% OFF 的商品 → **把收费商品当免费的买**；
- 徽标错开一列：第 2~5 格的徽标全判给第 1~4 格（端到端只数「有几个」，计数照样对得上，
  所以藏了很久）；
- 价格落进下一行的限购窗口：第一行某格的价格被当成下一行第一格的限购。

要配得准，就得写一堆 `BADGE_BAND_TOP` / `COLUMN_TOLERANCE` / `LIMIT_ABOVE` 这类「靠相对
位置猜」的常量，而每加一条就多一处跨设备会失准的假设。

**逐格识别把这一整类问题从根上消掉**：文字是在**那一格自己的范围里**读出来的，读到就是
这一格的，不需要归属。用户 2026-09-20 指定这条路：先在商品区里定出商品框（`layout`），
再逐个商品框识别详细信息。

## 逐格的 ROI 与「不向下溢出」

一格一个 ROI，取**商品名 + 价格那一条带**（`cell_text_roi`）：上界在商品名上方留一点余量，
下界到价格框下沿。

**它天然不会向下溢出**（用户对「已售完」特别点出的风险）：格高 168、行距 185.5，本格下沿
距下一格上沿还有 18px；而这条带的下沿还要再往上收，所以「已售完」只可能读到本格的。

也**不向上溢出**：这条带的上界在价格框上沿往上 50px，距上一格的下沿还有 102px。因此
「已售完」「价格」「商品名」三样都不会串行——**这正是逐格相对整屏的价值**。

## 复合判断

徽标（免费 / 20% / 50%）是**图**，由 `badge.find_badges` 用模板匹配读；它按
**完整商品框**（检出框向上延伸 36px，见 `grid.COMPLETE_FRAME_UP`）归属到格子——徽标有
一半探出卡片上缘，向上延伸之后「这一格有没有徽标」就在同一格的范围里成立。于是
「免费（徽标）」「免费（价格 0）」「金币（价格区无蓝）」「已售完（文字）」四路证据都落在
**同一个格子对象**上，结论不需要再跨格拼。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from functools import partial
from typing import Callable

import numpy as np

from .infra import badge as badge_mod
from .infra import text as text_mod
from .art import match_cell_art
from .currency import COIN, ESSENCE, WORK, list_currency
from .fragments import match_fragment
from .payment import parse_amount
from .infra.grid import CellRect, GridLayout
from .infra.price import find_price_bar
from .infra.text import Token, ZONE_COIN, ZONE_DISCOUNT, ZONE_ESSENCE, ZONE_FREE, ZONE_FULL_PRICE, ZONE_WORK

# 逐格 ROI 的形状（720 基准，按列周期缩放）。
#
# **上界**：价格框上沿往上 `TEXT_BAND_ABOVE`。商品名实测在价格框上沿往上 33px
# （名框 y 539、价格框上沿 572，三行一致），名框高 22，所以 50 留了 17px 余量。
TEXT_BAND_ABOVE = 50
# **下界**：价格框下沿往下 4px。价格框实测高 25，下沿 596，本格下沿 604 —— 还剩 8px。
TEXT_BAND_BELOW = 4

# 价格/售完文字 OCR 的默认置信度。
DEFAULT_THRESHOLD = 0.7

# 价格框内一次读出价格或已售完，不读取商品名。
OCR_EXPECTED = [".+"]

# 一次 OCR 返回的结果类型：`(roi, expected, threshold) -> [Token]`。
# 由调用方注入（生产走框架的 `run_recognition_direct`，测试直接给固件），
# 所以本模块不依赖框架，可以直接对证据图跑。
Ocr = Callable[[tuple[int, int, int, int], list[str], float], list[Token]]


@dataclass
class MarketItem:
    """一格商品的完整结论。**所有判据都落在同一个对象上**，不再跨格拼。"""

    index: int  # 本屏从左到右、从上到下的编号（1 起）
    cell: CellRect
    name: str = ""  # 池内商品名；池里没有时为空串
    name_source: str = "template"  # template / unmatched
    raw_text: str = ""  # 池外已识别的美术名称；不保存 OCR 商品名
    zone: str = ZONE_FULL_PRICE
    discount: int | None = None
    price: int | None = None
    sold_out: bool = False
    limit: int | None = None
    total: int | None = None
    badge_score: float = -1.0
    blue_pixels: int = 0
    currency: str = ""
    click: tuple[int, int] = (0, 0)
    click_source: str = "cell"
    tokens: tuple[Token, ...] = field(default_factory=tuple)
    preview_price: int | None = None  # 仅打工预览日志，不能用来生成订单
    price_deferred: bool = False  # 已认出图案和币种，名单以外的商品不出价

    @property
    def known(self) -> bool:
        """这个商品名在池里认不认识。池外的名字一律不买（也不参与名单匹配）。"""
        return bool(self.name)

    @property
    def display(self) -> str:
        return self.name or self.raw_text or "（名字没读出来）"

    @property
    def buyable_now(self) -> bool:
        """只判「这一格现在能不能下单」，不考虑用户名单——名单在 `rules` 里判。"""
        return not self.sold_out and not self.price_deferred

    def signature_key(self) -> tuple[int, str]:
        """内容指纹的一格：列 + 名字（名字不在池里时用美术识别出的名称）。

        **刻意不含价格与是否售完**：买完一件商品后那一格会变成「已售完」，
        指纹要能不受影响（见 `catalog.Screen`）。
        """
        return self.cell.col, self.name or self.raw_text

    def zone_text(self) -> str:
        if self.zone == ZONE_FREE:
            return "免费"
        if self.zone == ZONE_DISCOUNT:
            return f"打折 {self.discount}%" if self.discount else "打折"
        if self.zone == ZONE_COIN:
            return "金币"
        if self.zone == ZONE_WORK:
            return "打工代币"
        if self.zone == ZONE_ESSENCE:
            return "精华"
        return "原价"

    def price_text(self) -> str:
        if self.price_deferred:
            return "未选，略过报价"
        if self.sold_out:
            return "已售完"
        if self.price is None:
            if self.preview_price is not None:
                return f"{self.preview_price:,}（预览补读）"
            return "价格未读出"
        return f"{self.price:,}"

    def stock_text(self) -> str:
        if self.limit is None and self.total is None:
            return ""
        if self.total is None:
            return f"剩 {self.limit}"
        if self.limit is None:
            return f"限购 ?/{self.total}"
        return f"限购 {self.limit}/{self.total}"

    def summary(self, *, number: int | None = None) -> str:
        parts = [f"#{self.index if number is None else number}", self.display, self.zone_text(), self.price_text()]
        stock = self.stock_text()
        if stock:
            parts.append(stock)
        return " ".join(parts)


def cell_regions(
    screen, layout: GridLayout, cell: CellRect, *, scale: float | None = None
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """一格的 `(文本带 ROI, 价格框 ROI)`。

    **文本带**：商品名 + 价格（或「已售完」）。上界取 `价格框上沿 − TEXT_BAND_ABOVE`，
    下界取 `价格框下沿 + TEXT_BAND_BELOW`。价格框上沿来自 `GridLayout.price_tops`（全局判据
    定出来的），所以这条带不含任何「格高」假设；已售完的格子价格框定位会退化
    （`found=False`），但退化 ROI 仍然给出「上沿 + 典型框高」，这条带照样成立。

    **价格框**：单独返回，因为**只有落在这个框里的数字才算价格**——格内还有别的数字
    （实测商品美术下方那个深色小圆牌上有一个数字，dy≈81，而价格在 dy≈133），
    不设这条边界就会把美术上的数字当成价格，而价格又要用来判「价格为 0 ⇒ 免费」，
    错一次就是把收费商品当免费的买。

    没有行锚点时（横线回落路径）退回用格顶起算，调用方的日志会说明。
    """
    price_top = layout.row_price_top(cell.row)
    if price_top is None:
        price_top = cell.y
    bar = find_price_bar(screen, cell, price_top=price_top, scale=scale)
    bar_height = bar.box[3] if bar.found else max(1, int(round(cell.h * 0.15)))
    height, width = screen.shape[:2]
    x0 = max(0, cell.x)
    x1 = min(width, cell.x + cell.w)
    y0 = max(0, price_top - TEXT_BAND_ABOVE)
    # **下界一律收到本格下沿**：这是「已售完不会向下溢出」的硬保证。价格框定位在**空位**上
    # 会退化（那里是页面背景，与价格底色几乎同色，实测会给出 36px 的假条，而真价格框 25px），
    # 不夹这一下，带子就会伸进下一行。
    y1 = min(height, cell.y + cell.h, price_top + bar_height + TEXT_BAND_BELOW)
    if x1 <= x0 or y1 <= y0:
        return (cell.x, cell.y, cell.w, cell.h), bar.box

    # price_top 已从布局或格顶取得，bar.box 同时覆盖正常与售罄的退化价格框。
    return (x0, y0, x1 - x0, y1 - y0), bar.box


def cell_text_roi(
    screen, layout: GridLayout, cell: CellRect, *, scale: float | None = None
) -> tuple[int, int, int, int]:
    """一格的文本带 ROI（只要一条带子时用这个；两条都要时用 `cell_regions`）。"""
    return cell_regions(screen, layout, cell, scale=scale)[0]


def price_number_min_x(price_box: tuple[int, int, int, int], cell: CellRect) -> int:
    """价格**数字**区的左界：价格框内跳过左端的币种图标。

    与 `price.price_text_roi` 同一个切法（切在 0.20 格宽），但这里要的是「一个数字的下界」，
    所以直接给绝对 x。实测（本设备这一帧，15 格）：币种图标读出来的 token 右缘都停在
    价格框 +26 以内（`0@(20,572,26,24)`、`5@(307,575,20,19)`、`国@(309,947,16,16)`），
    而真正的价格数字从 +55 起（两位）到 +2 起（6 位，与图标并成一个 token）。
    所以判据用 token 的**中心**而不是左缘：中心在图标区的那个必被排除，
    而 6 位价格与图标合并成一个 token 时它的中心远在右侧，照样收得进来。
    """
    return price_box[0] + round(cell.w * 0.20)


def read_price(
    tokens: list[Token],
    *,
    price_box: tuple[int, int, int, int] | None = None,
    price_min_x: int | None = None,
) -> int | None:
    """从若干条文本里读出价格。**只认价格框里的那个数字**（见 `_in_price_box`）。

    只接受单个完整数字。多个数字、混杂文字或缺失千分位时不能据此授权购买。
    """
    prices = []
    for token in tokens:
        if text_mod.is_sold_out(token.text):
            continue
        if text_mod.limit_rank(token.text) > 0:
            continue
        if not _in_price_box(token, price_box, price_min_x):
            continue
        prices.append(token.text.strip())
    if prices == ["0"]:
        return 0
    return parse_amount(prices)


def read_cell(
    tokens: list[Token],
    pool: list[str],
    *,
    price_box: tuple[int, int, int, int] | None = None,
    price_min_x: int | None = None,
) -> dict:
    """把一格里的若干条 OCR 文本解析成结构化字段（**纯函数**，单独可测）。

    一格里可能有：商品名、价格（或「已售完」）、偶尔混进来的限购文本与商品美术上的杂字。
    逐条分类即可，因为**归属已经由 ROI 保证**——不需要按坐标去别处找。

    **价格那一条要再收一次边界**（`price_box` + `price_min_x`）：格内不止一个数字，
    「第一个数字就是价格」会读错，而价格错一次就可能把收费商品判成免费。
    """
    name: str | None = None
    raw_name = ""
    sold_out = False
    limit: int | None = None
    total: int | None = None
    price = read_price(tokens, price_box=price_box, price_min_x=price_min_x)

    for token in tokens:
        raw = token.text
        if text_mod.is_sold_out(raw):
            sold_out = True
            continue
        parsed = text_mod.parse_limit(raw)
        if parsed is not None and text_mod.limit_rank(raw) > 0:
            # 限购文本落到这条带里是可能的（格子上下沿的抗锯齿），按证据强度挑。
            limit, total = text_mod.merge_limit((limit, total), parsed)
            continue
        if name is None:
            candidate = text_mod.resolve_name(raw, pool)
            if candidate is not None:
                name = candidate
                raw_name = raw
                continue
            if (
                not raw_name
                # **价格框里那条不算名字的回落**：否则「名字没读出来」时 `raw_name` 会变成
                # 价格字符串，日志会把价格当商品名显示，内容指纹也跟着变成价格。
                and not _in_price_box(token, price_box, price_min_x)
                # **至少两个字**：单字符的回落几乎全是商品美术上的杂字（实测 `T`/`A`/`C`），
                # 把它当商品名显示只会误导排查。
                and len(raw.strip()) >= 2
                and any(ch.isalnum() or "\u4e00" <= ch <= "\u9fff" for ch in raw)
            ):
                # 池外/没读准的名字也留一份原文：日志里能看到「读到了什么」，
                # 而「池外」本身就是一条结论（不买）。
                raw_name = raw

    return {
        "name": name or "",
        "raw_name": raw_name,
        "price": price,
        "sold_out": sold_out,
        "limit": limit,
        "total": total,
    }


def _in_price_box(
    token: Token, price_box: tuple[int, int, int, int] | None, price_min_x: int | None
) -> bool:
    """这个 token 是不是「价格框里的那个数字」。没有价格框信息时一律放行（退回旧行为）。"""
    if price_box is None:
        return True
    cx, cy = token.center
    x, y, w, h = price_box
    if not (y <= cy <= y + h):
        return False
    if price_min_x is not None and cx < price_min_x:
        return False
    return x <= cx <= x + w


def price_text_box(box, name: str, *, work: bool):
    """打工市集精华格的右边框被读成 12,500]。其他规格保留完整价格框。"""
    x, y, w, h = box
    # tools/measure/market_cycles.py --prices。银酒铃三件装收窄后反而误读。
    return (x, y, w - 4, h) if work and name == "精华" and w > 4 else box


def _shelf_art(screen, layout, match):
    """同一帧的图案比对与逐格 OCR 重叠，按原格顺序取结果。工作线程不接触 Maa。"""
    cells = layout.cells
    if not cells:
        return
    identify = partial(match, screen, layout)
    # 首格在调用线程加载共享图鉴，避免冷启动时重复解码。
    first = identify(cells[0])
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="market-art") as workers:
        rest = workers.map(identify, cells[1:])
        yield first
        yield from rest


@dataclass
class OverlapPrices:
    """仅复用同一货架上逐像素相同的正数价格条。图案、币种、徽标和格位始终重认。"""

    excluded: frozenset[str]
    known: dict[tuple, Token] = field(default_factory=dict, repr=False)
    hits: int = 0

    def read(self, image, box, cell, name, ocr, threshold):
        if not name or name in self.excluded:
            return ocr(box, OCR_EXPECTED, threshold)
        x, y, w, h = box
        key = (name, cell.col, cell.w, w, h, threshold, image[y:y+h, x:x+w].tobytes())
        previous = self.known.get(key)
        if previous:
            self.hits += 1
            dx, dy, tw, th = previous.box
            return [Token(previous.text, (x + dx, y + dy, tw, th))]
        tokens = ocr(box, OCR_EXPECTED, threshold)
        if len(tokens) == 1 and read_price(tokens, price_box=box, price_min_x=price_number_min_x(box, cell)):
            left, top, tw, th = tokens[0].box
            self.known[key] = Token(tokens[0].text, (left - x, top - y, tw, th))
        return tokens


def _quote(tokens, box, cell):
    parsed = read_cell(tokens, [], price_box=box, price_min_x=price_number_min_x(box, cell))
    return dict(tokens=tuple(tokens), price=parsed["price"], limit=parsed["limit"], total=parsed["total"],
                sold_out=parsed["sold_out"] or parsed["limit"] == 0)


def complete_work_price(image, layout, item, ocr, threshold):
    """勾选规格尚不齐全时，整张周表可能参与判底。仅补查本帧未读的单规格。"""
    if not item.price_deferred:
        return item
    box = price_text_box(cell_regions(image, layout, item.cell)[1], item.name, work=True)
    quote = _quote(ocr(box, OCR_EXPECTED, threshold), box, item.cell)
    if quote["sold_out"]:
        quote.update(currency="", zone=ZONE_FULL_PRICE)
    return replace(item, price_deferred=False, **quote)


def read_items(
    screen: np.ndarray,
    layout: GridLayout,
    *,
    ocr: Ocr,
    pool: list[str],
    templates: dict | None = None,
    badge_roi: tuple[int, int, int, int] | None = None,
    threshold: float = DEFAULT_THRESHOLD,
    free_by_price: bool = True,
    keep_blank: bool = False,
    fragments: bool = False,
    work: bool = False,
    defer_names: frozenset[str] = frozenset(),
    overlap_prices: OverlapPrices | None = None,
) -> list[MarketItem]:
    """逐格读出商品信息。

    `screen` 必须是 **BGR**（与 `cv2.imread` 一致）：币种判据看的是蓝通道。

    顺序（用户定稿）：**先框定商品（`layout` 由调用方先算好）→ 逐商品框识别详细**：

    1. 徽标：三张母版在商品区里全局搜索一次，按**完整商品框**归属到格子（模板匹配只跑一遍，
       不是每格跑一遍——相关匹配的分数对窗口几何极敏感，逐格开窗口实测 15 格只认出 5 格）；
    2. 每格按原始透明美术做彩色掩膜模板匹配（包含营养包），只 OCR 价格框；
    3. 图片未达阈值或候选接近时不定名，不进入付费购买规则；
    4. 免费：徽标（模板）**或**价格为单个 `0`（文字），两条互相印证，只提升不降级；
    5. 金币：仍是原价、且没售完的格子须正向匹配金币图标，额外排除钻石蓝像素。
       这一步是必须的：`buy_coin` 的名单只对 `zone == coin` 的格子生效，不标出来
       「金币商品」永远买不到。

    `keep_blank=True` 时连**空位**也返回（当日上架不足满排时最后一行会空出格子）。
    默认剔除，因为空位不是商品，留着它会把编号与「当日共几件」算错。做分区统计
    （不需要 OCR，见 `tools/measure/market_scan.py`）时传 True，才看得到完整的几何网格。

    图案比对可以提前处理后续格。价格 OCR、徽标归属和清单登记始终按格序执行。
    选品沿用本屏清单，翻页、换货或复核冲突后重新读取。
    """
    items: list[MarketItem] = []
    badges = badge_mod.find_badges(screen, layout, templates, badge_roi) if templates else {}

    match = match_fragment if fragments else match_cell_art
    artwork = _shelf_art(screen, layout, match)
    for position, (cell, art) in enumerate(zip(layout.cells, artwork, strict=True), start=1):
        _, price_box = cell_regions(screen, layout, cell)
        price_box = price_text_box(price_box, art.name, work=work)
        # 商品身份只来自图像；OCR 只扫描价格框，不读名称、不作未命中回退。
        # 每日市集的零价也是免费证据。其他市集仅对未勾选、图案与币种均明确的格子延后读价。
        currency = ""
        if (not free_by_price and (work or fragments) and art.name and art.name in pool
                and art.name in defer_names and position - 1 not in badges):
            currency = list_currency(screen, layout, cell, price_box)
        deferred = currency == (WORK if work else ESSENCE)
        quote = {}
        if not deferred:
            if overlap_prices and art.name in pool and position - 1 not in badges:
                tokens = overlap_prices.read(screen, price_box, cell, art.name, ocr, threshold)
            else:
                tokens = ocr(price_box, OCR_EXPECTED, threshold)
            quote = _quote(tokens, price_box, cell)
        item = MarketItem(
            index=position,
            cell=cell,
            name=art.name if art.name in pool else "",
            name_source="template" if art.name else "unmatched",
            raw_text=art.name,
            price_deferred=deferred,
            **quote,
        )

        # 徽标（模板匹配，按完整商品框归属）：格子下标 = position - 1
        hit = badges.get(position - 1) if badges else None
        if hit is not None:
            key, score, _box = hit
            item.badge_score = score
            if key == ZONE_FREE:
                item.zone = ZONE_FREE
            elif key.startswith(f"{ZONE_DISCOUNT}:"):
                item.zone = ZONE_DISCOUNT
                percent = key.split(":", 1)[1]
                item.discount = int(percent) if percent.isdigit() else None

        # 免费的第二条判据：价格是单个 `0`。**只提升、不降级**——价格 OCR 偶尔把 `0`
        # 读成 `O`，那只该让这次判断落空、退回徽标，而不该把一件真免费的商品踢掉。
        if free_by_price and item.price == 0:
            item.zone = ZONE_FREE

        # 空位（当日上架不足满排时最后一行空出来的那一格）里什么都读不到，不能当成一件
        # 「原价商品」混进清单——那会把编号与「当日共几件」都算错。
        #
        # **判据只能用内容，不能用商品框描边。** 实测过（2026-09-20，`checkbox-unchecked.png`）：
        # 「已售完」的卡片描边会**变暗**，亮饱和像素占比掉到 0.013~0.062，而正常卡片是
        # 0.15~0.39——用「有没有亮描边」当判据会把**已售完的格子整批丢掉**，而「已售完」
        # 恰恰是用户要求用 OCR 读出来的东西。真正的空位是干干净净的 0.000，
        # 但那点差别撑不起一条稳的判据。
        #
        # 内容判据不会误伤已售完：它的 `已售完` 就是内容。
        if not keep_blank and _is_blank(item):
            continue

        if not item.sold_out:
            item.currency = currency or list_currency(screen, layout, cell, price_box)
        # 未匹配到币种不等于金币。标记原价且保留空币种，不能进入付费流程。
        if item.zone == ZONE_FULL_PRICE and not item.sold_out:
            item.blue_pixels = badge_mod.blue_pixels(
                screen, cell, price_top=layout.row_price_top(cell.row)
            )
            if fragments and item.currency == ESSENCE:
                item.zone = ZONE_ESSENCE
            elif item.currency == COIN and item.blue_pixels < badge_mod.BLUE_MIN_PIXELS:
                item.zone = ZONE_COIN
            elif item.currency == WORK:
                item.zone = ZONE_WORK

        if art.name:
            x, y, w, h = art.box
            item.click = (x + w // 2, y + h // 2)
            item.click_source = "template"
        else:
            item.click = (cell.x + cell.w // 2, cell.y + cell.h // 2)
            item.click_source = "cell"

        items.append(describe_sold_item(screen, layout, item, match))

    # 编号按**去空位后**的顺序重排：清单上的「第 N 件」要与用户数商品时数到的一致。
    for order, item in enumerate(items, start=1):
        item.index = order
    return items


def describe_sold_item(image, layout: GridLayout, item: MarketItem, match=match_cell_art) -> MarketItem:
    """售罄图案只补显示名来维护跨屏指纹，不能重新获得购买资格。"""
    if item.sold_out and not (item.name or item.raw_text):
        art = match(image, layout, item.cell, sold_out=True)
        if art.name:
            return replace(item, raw_text=art.name, name_source="sold-out-template")
    return item


def _is_blank(item: MarketItem) -> bool:
    """这一格是不是**真的什么都没有**（当日上架不足满排时空出来的那一格）。

    只要读到任何一样东西（名字、价格、已售完、徽标、限购）就算有商品——**宁可多留一格
    空的，也不能把一件读得不全的真商品丢掉**：少买是静默失败。
    """
    return not (
        item.name
        or item.raw_text
        or item.price is not None
        or item.sold_out
        or item.limit is not None
        or item.badge_score > 0
    )

"""市集付费订单。列表只授权一种币种及单价，提交必须核对当前面板的完整合计。"""

from __future__ import annotations

from dataclasses import dataclass
import re

from utils.game_text import variants
from .ocr import read_lines
from .currency import COIN, DIAMOND, ESSENCE, WORK, PANEL_PRICE, panel_currency
from .infra.text import ZONE_COIN, ZONE_DISCOUNT, ZONE_ESSENCE, ZONE_WORK

PAID_CURRENCIES = {ZONE_COIN: COIN, ZONE_DISCOUNT: DIAMOND, ZONE_WORK: WORK, ZONE_ESSENCE: ESSENCE}
QUANTITY_ROI = (280, 655, 230, 50)
QUANTITY_PREFIX = "|".join(r"\s*".join(map(re.escape, text.split())) for text in variants()["text", "quantity"])
QUANTITY = re.compile(
    rf"(?:(?:{QUANTITY_PREFIX})\s*)?" + r"([1-9][0-9]{0,2})\s*/\s*([1-9][0-9]{0,2})", re.I
)
AMOUNT = re.compile(r"[1-9][0-9]*|[1-9][0-9]{0,2}(?:,[0-9]{3})+")


@dataclass(frozen=True)
class Order:
    name: str
    currency: str
    unit_price: int
    node: str
    quantity: int | None = None
    # 受保留量约束时以打开面板前的余额为准，提交时须再次一致。
    balance: int | None = None
    reserve: int = 0
    panel_limit: int | None = None

    def allowed_count(self, cap: int) -> int:
        if self.balance is None:
            return cap
        if self.unit_price <= 0 or self.reserve < 0:
            return 0
        return min(cap, max(0, self.balance - self.reserve) // self.unit_price)


def parse_amount(lines: list[str]) -> int | None:
    """只接受单个完整价格，拒绝混杂字母、截断千分位与多个候选。"""
    if len(lines) != 1:
        return None
    text = lines[0].strip().replace("，", ",")
    return int(text.replace(",", "")) if AMOUNT.fullmatch(text) else None


def parse_quantity(lines: list[str]) -> tuple[int | None, int | None]:
    # 同一行的「购买数量 4/5」有时拆成两个框。只合并完整标签和完整比例，
    # 防止把两笔数量或被截开的数字拼成新的订单。
    if len(lines) == 2 and re.fullmatch(QUANTITY_PREFIX, lines[0].strip(), re.I):
        lines = [" ".join(lines)]
    if len(lines) == 1 and (match := QUANTITY.fullmatch(lines[0].strip())):
        count, cap = map(int, match.groups())
        if count <= cap:
            return count, cap
    return None, None


def read_quantity(context, image):
    return parse_quantity(read_lines(context, image, QUANTITY_ROI))


def light_digit_pixels(image, roi) -> int:
    """确认金额数字为浅色。当前浅色面板至少 57 像素，红字对照 0。"""
    x, y, w, h = roi
    area = image[y:y+h, x:x+w]
    low, high = area.min(axis=2), area.max(axis=2)
    return int(((low >= 200) & (high - low <= 50)).sum())


def price_matches(context, image, order: Order, count: int) -> bool:
    icon = panel_currency(image)
    if icon is None or icon.name != order.currency or count <= 0 or order.unit_price <= 0:
        return False
    x, y, w, h = PANEL_PRICE
    # 价格数字紧随居中的币种图标。固定从右半边截取会丢失多位总价的首位。
    start = icon.right + 1
    if start >= x + w:
        return False
    roi = (start, y, x + w - start, h)
    if light_digit_pixels(image, roi) < 20:
        return False
    lines = read_lines(context, image, roi)
    return parse_amount(lines) == order.unit_price * count

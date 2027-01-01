"""打工市集周限购物价表及只读清单的补充识别。"""

import csv
from collections import Counter
from dataclasses import replace
from functools import lru_cache

from .infra.text import ZONE_WORK
from .items import OCR_EXPECTED, MarketItem, Ocr, cell_regions, price_number_min_x, read_price
from utils.paths import IMAGE_DIR


@lru_cache(maxsize=1)
def offers() -> dict[tuple[str, int], tuple[int, int]]:
    """同名的组合装与单件装分别核价。周限购是参考资料，兑换数量只由游戏面板决定。"""
    with (IMAGE_DIR / "market/work_offers.csv").open(encoding="utf-8-sig", newline="") as source:
        return {(row["item"], int(row["unit_price"])): (int(row["quantity"]), int(row["weekly_limit"]))
                for row in csv.DictReader(source)}


def unselected_singles(names: tuple[str, ...]) -> frozenset[str]:
    """多规格须逐格核价，即使未选中也不能按同名合并。"""
    counts = Counter(name for name, _ in offers())
    return frozenset(name for name, count in counts.items() if count == 1 and name not in names)


def weekly_stock_complete(items: list[MarketItem], *, names: tuple[str, ...] | None = None) -> bool:
    """按完整周表或指定名单核对所有规格。售罄格可补齐同名数量，不能授权订单。"""
    table = offers()
    if names is not None:
        selected = set(names)
        table = {key: value for key, value in table.items() if key[0] in selected}
        if not table or {name for name, _ in table} != selected:
            return False
        items = [item for item in items if item.display in selected]
    if len(items) != len(table) or Counter(i.display for i in items) != Counter(n for n, _ in table):
        return False
    active = [(i.display, i.price if i.price is not None else i.preview_price)
              for i in items if not i.sold_out]
    return len(set(active)) == len(active) and all(spec in table for spec in active)


def describe_work_item(image, layout, item: MarketItem, *, preview: bool, ocr: Ocr, threshold: float):
    """只修正清单上的显示，不改授权商品名、原始单价、币种和售罄判据。"""
    if preview and not item.sold_out and item.zone == ZONE_WORK and item.price is None:
        # 63 的精华原框把右侧边框认成了 ]。预览将右侧收进 4px，再按原规则完整解析。
        x, y, w, h = cell_regions(image, layout, item.cell)[1]
        if w > 4:
            box = (x, y, w - 4, h)
            price = read_price(
                ocr(box, OCR_EXPECTED, threshold),
                price_box=box,
                price_min_x=price_number_min_x(box, item.cell),
            )
            return replace(item, preview_price=price)
    return item

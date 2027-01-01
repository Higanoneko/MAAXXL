"""各市集的购买面板标题。按完整名称核对，碎片另查商品图标。"""

from __future__ import annotations

from maa.context import Context

from utils.game_text import KOREAN_MODEL
from .art import title_key, titles_by_locale
from .currency import ESSENCE
from .fragments import panel_fragment
from .ocr import read_lines
from .payment import Order

TITLE_ROI = (130, 355, 460, 75)
TITLE_ALIASES = {"入内营养惊喜包": "入门营养惊喜包", "入内营养自选包": "入门营养自选包",
                 "心得兑换卷": "心得兑换券"}


def _canonical(title: str) -> str | None:
    title = title_key(title)
    return titles_by_locale().get(TITLE_ALIASES.get(title, title))


def confirmed_item(image, titles: list[str], item: str, order: Order | None) -> str:
    if not order or order.currency != ESSENCE:
        return match_unique(titles, item)
    # 长名称可能被压缩。碎片须独立确认面板图标，任何可识别的其它标题均否决。
    if order.name != item or panel_fragment(image).name != item:
        return ""
    return "" if any(_canonical(t) not in (None, item) for t in titles) else item


def matches(title: str, item: str) -> bool:
    """避免「金酒铃」命中「金酒铃小福袋」或不同等级的营养包。"""
    return bool(item and _canonical(title) == item)


def match_unique(titles: list[str], item: str) -> str:
    """同屏出现两种有效商品名、词表重名或内容截断时不放行。"""
    candidates = {name for text in titles if (name := _canonical(text)) is not None}
    if not item or candidates != {item}:
        return ""
    return next(text for text in titles if matches(text, item))


def read_titles(context: Context, image) -> list[str]:
    """先读默认模型。已识别为其他商品时不再尝试用另一模型改写结果。"""
    titles = read_lines(context, image, TITLE_ROI)
    if any(_canonical(t) is not None for t in titles):
        return titles
    # 仅接受含谚文的补读。韩语模型也能输出英文，不能借此放宽其他语言的阈值。
    return titles + [t for t in read_lines(context, image, TITLE_ROI, model=KOREAN_MODEL)
                     if any("가" <= c <= "힣" for c in t)]

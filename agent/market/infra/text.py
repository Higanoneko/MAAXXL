"""从 OCR 文本里读出市集商品的语义（纯函数，无框架依赖）。

这一层只回答「这段文字是什么意思」，**不回答「它属于哪一格」**——归属由
`market.items` 用「逐格一个小 ROI」解决：每格的文字是在那一格自己的范围里读出来的，
所以根本不需要按坐标猜行列。

（历史：早期是「整屏一遍 OCR + 按坐标把文本配到格子」。那条路上出过的 bug 全是归属错配
——徽标跨行、徽标错开一列、价格落进下一行的限购窗口。逐格识别把这一整类问题从根上消掉了，
因此 `BADGE_BAND_*` / `COLUMN_TOLERANCE` / `LIMIT_ABOVE` 这些「靠相对位置猜归属」的常量
全部删除。）

识别到的文字有四类：

| 文本 | 含义 | 判据 |
| --- | --- | --- |
| `限购：N/M` | 还剩 N 次、上限 M | `parse_limit` |
| `已售完` | 这一格买不了了 | `is_sold_out`（**用户 2026-09-20 定稿的主判据**）|
| `0` | 免费 | `price.is_free_price` |
| 商品名 | 是哪个商品 | `resolve_name` |

徽标（`FREE!` / `N%` / `OFF`）虽然也是文字，但**在图片上**，所以由 `badge.py` 用**模板匹配**
读，这里的 `FREE_MARK` / `PERCENT_MARK` / `OFF_MARK` 只保留给日志核对与「已知会读错成什么」
的记录，不再作为分区的主判据。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from utils.game_text import localized, variants
from .price import is_free_price

# 限购文本的匹配规则，按证据强度从高到低。
LIMIT_PATTERNS = (
    re.compile(r"[:：]?\s*(\d{1,3})\s*/\s*(\d{1,3})"),
    re.compile(r"^(\d{1,3})$"),
)
LIMIT_KEYWORDS = variants()["text", "limit"]
LIMIT_RATIO = re.compile(r"\d\s*/\s*\d")

# 徽标文本（保留给日志核对；分区主判据是模板匹配，见模块注释）。
# FREE 只匹配一个字的容错：实测同一格读出过 `FREE!` 与 `EREE!`（F 被读成 E）。
FREE_MARK = re.compile(r"^[FEP]REE!?$", re.I)
PERCENT_MARK = re.compile(r"(\d{1,3})\s*%")
# `OFF` 容错一个字母：实测真机上第 5 列被读成 `OF`（尾字母丢了）。
OFF_MARK = re.compile(r"OF{1,2}", re.I)

# ---------------------------------------------------------------------------
# 已售完（用户 2026-09-20 定稿：**改用「已售完」的 OCR**，不再看限购 0/N）
# ---------------------------------------------------------------------------

# 「已售完」出现在**原价格条的位置**，一个商品一份，位于商品框内部。
#
# 容错按 OCR 在本项目上的实测形近字来写（同一批证据里已经见过
# `困难`→`因难`、`健身`→`建身`、`FREE`→`EREE`、`门`→`内`）：
#
# - 首字 `已`/`己`/`巳` 三者形近，OCR 只靠笔画开口方向区分，必须都收；
# - 中间 `售` 笔画最多、最不易错，**要求它命中**才认；
# - 尾字 `完`/`芜`/`元` 容错。
#
# **不写成三个字都容错**：那样「已 + 任意 + 任意」会命中价格行里的杂字，把可买的商品
# 误判成已售完——少买是静默失败，比多买一次贵得多。
SOLDOUT_MARK = re.compile("|".join(variants()["text", "sold_out"]), re.I)
SOLDOUT_KOREAN = rf"^\s*(?:{localized('text', 'sold_out', 'ko_KR')})\s*$"

# 价格文本：去掉千分位后只剩数字。
PRICE_DIGITS = re.compile(r"[0-9]+")
PRICE_COMMA = re.compile(r"[,\s]")

# 分区
ZONE_FREE = "free"
ZONE_DISCOUNT = "discount"
ZONE_COIN = "coin"
ZONE_WORK = "work"
ZONE_ESSENCE = "essence"
ZONE_FULL_PRICE = "full"

# OCR 常见的全角/易混字符归一化。
_NORMALIZE = str.maketrans({"：": ":", "（": "(", "）": ")", "！": "!", "／": "/"})


@dataclass(frozen=True)
class Token:
    """一条 OCR 结果。"""

    text: str
    box: tuple[int, int, int, int]

    @property
    def center(self) -> tuple[int, int]:
        x, y, w, h = self.box
        return x + w // 2, y + h // 2


def normalize(text: str) -> str:
    return text.translate(_NORMALIZE).strip()


def is_sold_out(text: str) -> bool:
    """这段文字是不是「已售完」。**这就是「这一格买不了」的主判据。**"""
    return bool(SOLDOUT_MARK.search(normalize(text or "")))


def parse_limit(text: str) -> tuple[int, int | None] | None:
    """从一段文字里读「剩余/上限」。读不到返回 None（不臆断）。"""
    normalized = normalize(text)
    for index, pattern in enumerate(LIMIT_PATTERNS):
        match = pattern.search(normalized)
        if match is None:
            continue
        if index == 0:
            return int(match.group(1)), int(match.group(2))
        return int(match.group(1)), None
    return None


def limit_rank(text: str) -> int:
    """这条文本有多像限购行：带「购」最强，其次「N/M」，纯数字最弱。读不到限购返回 -1。

    价格行也是纯数字。逐格读的时候两者已经在不同的 ROI 里，但限购 ROI 里偶尔会混进
    商品名的笔画，因此仍然按证据强度挑。
    """
    normalized = normalize(text)
    if parse_limit(text) is None:
        return -1
    if any(key.casefold() in normalized.casefold() for key in LIMIT_KEYWORDS):
        return 2
    if LIMIT_RATIO.search(normalized):
        return 1
    return 0


def merge_limit(
    current: tuple[int | None, int | None], incoming: tuple[int, int | None]
) -> tuple[int | None, int | None]:
    """合并两次读数的结果：只补空位，不覆盖已经读到的值。"""
    limit, total = current
    incoming_limit, incoming_total = incoming
    return (
        limit if limit is not None else incoming_limit,
        total if total is not None else incoming_total,
    )


def resolve_name(text: str, pool: list[str]) -> str | None:
    """把一条 OCR 文本解析成商品名（**只在池内认**）。

    OCR 是子串匹配且区分度低（`金酒铃` 会命中 `金酒铃小福袋`），所以：

    1. 取**最长匹配**：池里同时有更长的名字时，取更长的那个；
    2. 池里没有的名字一律不算目标——「金酒铃小福袋」这类池外商品会被这里挡掉；
    3. **同屏重复上架是正常的**（实测第一行与第三行都卖 `特卖型录`），不因此跳过。

    归属不再需要：名字是在**这一格自己的 ROI** 里读出来的，读到就是这一格的。
    """
    token = normalize(text)
    if not token:
        return None
    for name in sorted(set(pool), key=len, reverse=True):
        if name in token:
            return name
    return None


def resolve_names(tokens: list[Token], pool: list[str]) -> str | None:
    """一格的若干条 OCR 文本里，哪一条是商品名（取最长匹配）。

    一格里同时会有名字、限购、价格、`已售完`，逐条试 `resolve_name` 即可；
    价格与限购都不会命中池内的商品名。
    """
    for token in tokens:
        name = resolve_name(token.text, pool)
        if name is not None:
            return name
    return None


def price_value(text: str) -> int | None:
    """价格文本 → 整数。读不出数字返回 None。"""
    digits = "".join(PRICE_DIGITS.findall(PRICE_COMMA.sub("", text or "")))
    if not digits:
        return None
    try:
        return int(digits)
    except ValueError:  # pragma: no cover - 正则只放数字进来
        return None


def is_free(text: str) -> bool:
    """价格文本是否为单个 `0`（免费商品的文字判据）。"""
    return is_free_price(text)

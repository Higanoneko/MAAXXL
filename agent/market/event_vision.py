"""活动市集的五列货架、双代币与付款面板。量取见 tools/measure/event_market.py。"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

import cv2
import numpy as np

from . import wallet
from .infra.grid import CellRect, REFERENCE_CARD_PITCH
from utils.images import read_image
from utils.paths import IMAGE_DIR

# PI 分组顺序展开后与 offers.png 的行一一对应。勾选顺序不改变模板身份。
UNLIMITED = ("金币", "经验果冻", "回忆的古币")
PRODUCT_TIERS = (
    ("高价值商品", ("金酒铃", "银酒铃", "虹石", "能量大满罐", "符纹钥匙", "好宝宝贴纸", "心得兑换券")),
    ("中价值商品", ("速通票", "高级营养自选包", "入门营养自选包", "精华", "符纹墨水")),
    ("低价值商品", ("初级营养自选包", "中级营养自选包", "进阶营养自选包")),
    ("无限商品", UNLIMITED),
)
PRODUCTS = tuple(key for _, group in PRODUCT_TIERS for key in group)
SPECIAL = "活动限定品"
OTHER = "未收录商品"
FORWARD = "特殊币换资源币"
REVERSE = "资源币换特殊币"
COLUMNS = 5
# 首末屏同一段货架对齐后，顶部到 y=422 才恢复原亮度，底部 y=1071
# 之后会显著压暗价签。末屏最后一排实测 y=908，容纳 2 像素偏差。
FIRST_CARD_Y = 422
LAST_CARD_Y = 910
Icons = tuple[np.ndarray, np.ndarray]


@dataclass(frozen=True)
class Offer:
    key: str
    slot: int  # 首两格报价中的付款币种。花 1 枚的是 0，花多枚的是 1，售罄时无价签记为 -1。
    cost: int
    cell: CellRect
    art: np.ndarray = field(compare=False, repr=False)
    units: int = 1
    red: bool = False
    limited: bool = True

    @property
    def sold(self):
        return self.slot == -1


@dataclass(frozen=True)
class Page:
    offers: tuple[Offer, ...]
    balances: tuple[int | None, int | None]
    icons: Icons = field(compare=False, repr=False)

    @property
    def top(self):
        return {o.key for o in self.offers[:2]} == {FORWARD, REVERSE}

    @property
    def bottom(self):
        return tuple(o.key for o in self.offers[-3:]) == UNLIMITED


@dataclass(frozen=True)
class SeekTop:
    """从货架中途启动时没有币种模板。只比较首个完整行的内容和位置以防空滑。"""
    y: int
    row: tuple[np.ndarray, ...] = field(compare=False, repr=False)


@lru_cache(maxsize=2)
def _atlas(name: str):
    path = IMAGE_DIR / "market/event" / f"{name}.png"
    return read_image(path, cv2.IMREAD_UNCHANGED)


def correlation(tile, template):
    if min(tile.shape[0] - template.shape[0], tile.shape[1] - template.shape[1]) < 0:
        return 0.0
    return cv2.minMaxLoc(cv2.matchTemplate(tile, template, cv2.TM_CCOEFF_NORMED))[1]


def _parts(patch):
    mask = np.uint8(patch.min(axis=2) > 160) * 255
    boxes = sorted(cv2.connectedComponentsWithStats(mask)[2][1:].tolist())
    return [(x, mask[y:y+h, x:x+w]) for x, y, w, h, area in boxes if area > 2]


def number(patch, *, small=False):
    """货架价格、兑换所得和总价。整串读取，不丢弃未知数字或缺失的千分符。"""
    letters = ""
    parts = _parts(patch)
    for x, mask in parts:
        h, w = mask.shape
        if small and x == 0 and h < 8:  # 左侧商品画面与黑色数量角标的交点
            continue
        if 3 <= h <= 6 and w <= 4:
            letters += ","
            continue
        if not ((9 <= h <= 11 and 3 <= w <= 10) if small else (12 <= h <= 15 and 4 <= w <= 13)):
            return None
        (first, digit), (second, _), *_ = wallet.recognize_digit(mask)
        if first > 0.21 or second - first < 0.035:
            return None
        letters += digit
    digits = letters.replace(",", "")
    return int(digits) if digits and f"{int(digits):,}" == letters else None


def quantity_parts(image):
    # 只取行末连续的数字和斜杠，中文“购买数量”等标签与数字串之间有明显空白。
    result = []
    for x, mask in reversed(_parts(image[668:693, 235:515])):
        if result and result[-1][0] - x - mask.shape[1] > 9:
            break
        result.append((x, mask))
    return result[::-1]


def quantity(image):
    shapes = _atlas("quantity").reshape(-1, 16, 10, 12).astype(np.float32)
    letters = ""
    for _, mask in quantity_parts(image):
        h, w = mask.shape
        if 17 <= h <= 19 and 5 <= w <= 7:
            letters += "/"
            continue
        if not (13 <= h <= 15 and 6 <= w <= 11):
            return None
        error = np.abs(shapes - wallet.normalize(mask)[:, None, :]).mean(axis=(1, 3)).min(axis=0) / 255
        best, second = np.argsort(error)[:2]
        if error[best] > 0.16 or error[second] - error[best] < 0.04:
            return None
        letters += str(best)
    parts = letters.split("/")
    if len(parts) != 2 or any(not p or p.startswith("0") for p in parts):
        return None
    current, limit = map(int, parts)
    return (current, limit) if current <= limit else None


def _slot(tile, icons, size, minimum=0.82):
    scores = [correlation(tile, cv2.resize(icon, (size, size))) for icon in icons]
    if max(scores) < minimum or abs(scores[0] - scores[1]) < 0.14:
        return None
    return int(np.argmax(scores))


def balance_hint(image, icon):
    """只在顶栏成功匹配本轮价签图时附带读数。第三枚代币和未读到的余额不影响选购。"""
    bar = image[79:129, 200:710]
    _, score, _, (x, _) = cv2.minMaxLoc(cv2.matchTemplate(
        bar, cv2.resize(icon, (35, 35)), cv2.TM_CCOEFF_NORMED))
    return wallet.amount(image, 200 + x + 41) if score >= 0.88 else None


def red_digits(patch):
    # 同款价签实拍见 essence-market-5col-a.png。判色范围避开币图、边框和商品美术。
    b, g, r = cv2.split(patch)
    return (r > 160) & (g < 110) & (b < 90)


def price(tile):
    patch = tile[136:161, 36:116]
    red = red_digits(patch)
    if np.count_nonzero(red) >= 12:
        return number(cv2.cvtColor(np.uint8(red) * 255, cv2.COLOR_GRAY2BGR)), True
    return number(patch), False


def _card_rows(image):
    """按亮色或灰掉的三道长边框找整排。整排售罄时没有任何价格框。"""
    bands = []
    for col in range(COLUMNS):
        left = 13 + col * REFERENCE_CARD_PITCH
        sample = image[:, left+12:left+108]
        high, low = sample.max(axis=2), sample.min(axis=2)
        bands.append(((high > 72) & (high - low > 26)).sum(axis=1) > 92)
    # 先在第一列定位，随后每格必须能确认。顶部、价格分隔条和底部分别在 +0、+130、+164。
    first = bands[0]
    candidates = np.flatnonzero(first & ~np.roll(first, 1))
    rows = []
    for top in map(int, candidates):
        # 两端被渐变遮挡的行留到下一屏再读，避免半截价格造成误判或整屏失败。
        if not FIRST_CARD_Y <= top <= LAST_CARD_Y:
            continue
        if not (first[top:top+7].sum() >= 3 and first[top+125:top+137].sum() >= 3
                and first[top+159:top+170].sum() >= 3):
            continue
        if rows and not 183 <= top - rows[-1][0].y <= 188:
            return []
        row = []
        for col, border in enumerate(bands):
            if border[top-2:top+8].sum() < 3 or border[top+159:top+170].sum() < 3:
                break
            row.append(CellRect(13 + col * REFERENCE_CARD_PITCH, top, 122, 168, len(rows), col))
        if not row or (rows and len(rows[-1]) != COLUMNS):
            return []
        rows.append(row)
    return rows


def art_name(tile):
    atlas = _atlas("offers").reshape(len(PRODUCTS), 49, 62, 3)
    scores = sorted(((correlation(tile[28:86, 26:96], sample), name)
                     for name, sample in zip(PRODUCTS, atlas)), reverse=True)
    (best, key), (second, _) = scores[:2]
    return key if best >= 0.88 and best - second >= 0.045 else ""


def _tile(image, cell):
    return image[cell.y:cell.y+168, cell.x:cell.x+122]


def _art(tile):
    return tile[30:80, 30:92].copy()


def read_exchange(image, row):
    """直接截取首两格价签，交叉核对对方的大图和数量。每次任务独立采集。"""
    if len(row) < 2:
        return None
    tiles = [_tile(image, cell) for cell in row[:2]]
    prices = [price(tile) for tile in tiles]
    if sum(cost == 1 for cost, _ in prices) != 1 or not all(cost for cost, _ in prices):
        return None
    forward = next(i for i, (cost, _) in enumerate(prices) if cost == 1)
    icons = tuple(tiles[i][137:159, 7:29].copy() for i in (forward, 1 - forward))
    pair = []
    for i, (tile, (cost, red)) in enumerate(zip(tiles, prices)):
        slot = 0 if i == forward else 1
        units = number(tile[86:103, 68:116], small=True)
        if (not units or (units == 1) == (cost == 1)
                or _slot(tile[131:166, 1:38], icons, 22) != slot
                or _slot(tile[12:95, 7:114], icons, 64, 0.80) != 1 - slot):
            return None
        pair.append(Offer(FORWARD if slot == 0 else REVERSE, slot, cost, row[i],
                          _art(tile), units, red, limited=False))
    return pair, icons


def _read_offer(image, cell, icons):
    tile = _tile(image, cell)
    limit = tile[9:30, 11:118].min(axis=2)
    # 暗限购条 + 整格变暗 + 没有亮价签。红价不是已拥有或已售完。
    cost, red = price(tile)
    sold = (not red and np.count_nonzero(limit > 80) >= 700 and not np.any(limit > 160)
            and tile[:7].max() < 155 and not np.any(tile[136:160].min(axis=2) > 160))
    key = art_name(tile) or OTHER
    if sold:
        return Offer(key, -1, 0, cell, _art(tile))
    slot = _slot(tile[131:166, 1:38], icons, 22)
    if slot is None or (not cost and not red):
        return None
    # 未收录的中间商品保留其货位和图标。是否属于前排限定品由跨屏清单决定。
    return Offer(key, slot, cost or 0, cell, _art(tile), red=red,
                 limited=bool(np.count_nonzero(limit > 160) >= 700))


def read_page(image, icons: Icons | None = None) -> Page | SeekTop | None:
    """调用方同帧验证活动页签与未隐藏售罄。首两格未确认前只允许往回滚。"""
    if image.shape != (1280, 720, 3):
        return None
    rows = _card_rows(image)
    if not rows:
        return None
    pair = read_exchange(image, rows[0])
    offers = []
    if pair:
        offers, icons = pair
    elif icons is None:
        return SeekTop(rows[0][0].y, tuple(_art(_tile(image, c)) for c in rows[0]))
    for cell in [c for row in rows for c in row][len(offers):]:
        offer = _read_offer(image, cell, icons)
        if offer is None:
            return None
        offers.append(offer)
    page = Page(tuple(offers), tuple(balance_hint(image, icon) for icon in icons), icons)
    if not page.bottom and len(rows[-1]) < COLUMNS:
        return None
    return page


def panel_matches(image, page, offer, count):
    """同帧核对商品图、付款图标、非红色总价。顶栏读数不是购买条件。"""
    if (image.shape != (1280, 720, 3) or offer.sold or offer.red or offer.key == REVERSE
            or count <= 0 or offer.cost <= 0):
        return False
    if max(correlation(image[458:547, 121:237], cv2.resize(offer.art, None, fx=r, fy=r))
           for r in (1.08, 1.10, 1.12)) < 0.90:
        return False
    tile = image[749:784, 378:542]
    if _slot(tile, page.icons, 24, 0.88) != offer.slot:
        return False
    icon = cv2.resize(page.icons[offer.slot], (24, 24))
    _, _, _, (x, _) = cv2.minMaxLoc(cv2.matchTemplate(tile, icon, cv2.TM_CCOEFF_NORMED))
    total = tile[:, x+26:]
    return np.count_nonzero(red_digits(total)) < 12 and number(total) == count * offer.cost

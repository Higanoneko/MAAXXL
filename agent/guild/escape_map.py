"""进行中的密室地图。只读一帧，识别当前可点击的整格与地图外沿。"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
import re

import cv2
import numpy as np

from utils.images import read_image
from utils.paths import IMAGE_DIR

Point = tuple[int, int]
ENERGY = (605, 88, 82, 31)
OPEN_COST = (465, 666, 23, 28)
ROOM_COST = (461, 867, 32, 25)
TEAM_COST = (400, 1200, 28, 22)
# 贴边时露出的石壁和底部横条。量取见 tools/measure/escape.py。
EDGES = {"left": (0, 320), "right": (710, 320), "top": (42, 208), "bottom": (42, 1141)}


@dataclass(frozen=True)
class Board:
    energy: int
    edges: frozenset[str]
    rooms: tuple[Point, ...]
    minions: tuple[Point, ...]
    bags: tuple[Point, ...]
    forward: Point | None = None
    floor_cells: frozenset[int] = field(default_factory=frozenset, repr=False, compare=False)


def transition_signals(image) -> tuple[float, int]:
    """中央木门的暖色占比和楼层字样的银蓝像素数。"""
    # #7 的 64/008–032，木门由暗变亮，转圈时金锁角度持续变化。
    b, g, r = cv2.split(image[477:807, 12:708].astype(np.int16))
    door = np.count_nonzero((r > b + 2) & (r >= g) & (r >= 5)) / r.size
    # #7 的 67/019–031，固定高度的银蓝渐变字样。不能等到顶栏露出就操作。
    title = cv2.countNonZero(cv2.inRange(image[605:681, 54:666], (176, 153, 116), (255, 252, 246)))
    return door, title


def transition(image) -> bool:
    """入场和换层都可能先露出地图，再在中间覆盖金锁木门或滑动的楼层字样。"""
    door, title = transition_signals(image)
    return door > 0.55 or title > 8000


def floor_cells(image) -> frozenset[int]:
    """按已开地砖的底色标记地图区域，忽略顶栏、按钮高光和摆动的小旗。"""
    paint = cv2.inRange(image[270:1080], (39, 36, 15), (62, 65, 34))
    filled = paint.reshape(18, 45, 16, 45).mean(axis=(1, 3)) > 92
    return frozenset(map(int, np.flatnonzero(filled)))


def forward_button(image, read) -> Point | None:
    """同时核对金色按钮和前往下一层文案。黄色未能确认时暂停整屏选择。"""
    yellow = cv2.inRange(image[1187:1235, 90:630], (0, 178, 201), (140, 255, 255))
    if cv2.countNonZero(yellow) < 900:
        return None
    x, _, w, _ = cv2.boundingRect(yellow)
    cx = 90 + x + w // 2
    if (not 150 <= w <= 160 or cv2.countNonZero(yellow) < 5000
            or read((cx-59, 1195, 117, 33)).strip() not in ("前往下一层", "前往下一層")):
        raise ValueError("无法确认前往下一层按钮")
    return cx, 1211


def energy(read) -> int | None:
    match = re.fullmatch(r"(0|[1-9][0-9]{0,2})/150", read(ENERGY).strip())
    if match and (value := int(match[1])) <= 150:
        return value
    return None


@lru_cache(maxsize=None)
def _template(name: str):
    return read_image(IMAGE_DIR / "escape" / f"{name}.png", cv2.IMREAD_GRAYSCALE)


def _edge(gray, key):
    x, y = EDGES[key]
    ref = _template(key)
    h, w = ref.shape
    tile = gray[y:y+h, x:x+w]
    # 60/007 实拍中「回到上一层」的触摸光效会短暂盖住底边中部。只对照两端。
    parts = (slice(0, 208), slice(-200, None)) if key == "bottom" else (slice(None),)
    return all(cv2.matchTemplate(tile[:, s], ref[:, s], cv2.TM_SQDIFF_NORMED)[0, 0] < 0.015 for s in parts)


def _locations(gray, keys, threshold):
    # 顶栏和底部导航永不参与。按同格合并喽啰摇摆的几个姿态。
    matches = []
    for key in keys:
        ref = _template(key)
        h, w = ref.shape
        scores = cv2.matchTemplate(gray[206:1176], ref, cv2.TM_CCOEFF_NORMED)
        peaks = (scores >= threshold) & (scores == cv2.dilate(scores, np.ones((9, 9), np.uint8)))
        for y, x in zip(*np.nonzero(peaks)):
            matches.append((scores[y, x], int(x) + w // 2, int(y) + h // 2 + 206))
    found = []
    for _, x, y in sorted(matches, reverse=True):
        if not any(abs(x-a) < 48 and abs(y-b) < 48 for a, b in found):
            found.append((x, y))
    return found


def _unlocked(image, x, y):
    # 亮虚线也会出现在封锁旗周围。四边均需发光，中央只能是暗房的空底。
    tile = image[y-54:y+54, x-54:x+54]
    center = tile[18:90, 18:90]
    if cv2.countNonZero(cv2.inRange(center, (22, 19, 7), (35, 34, 20))) != center.shape[0] * center.shape[1]:
        return False
    glow = cv2.inRange(tile, (95, 120, 0), (230, 255, 65))
    return all(cv2.countNonZero(side) >= 32 for side in (glow[:10], glow[-10:], glow[:, :10], glow[:, -10:]))


def board(image, read) -> Board | None:
    if image.shape != (1280, 720, 3) or transition(image) or (value := energy(read)) is None:
        return None
    if value == 0:
        # 0/150 不再寻找楼层按钮、可开格或道具，后继只复核余额。
        return Board(0, frozenset(), (), (), ())
    forward = forward_button(image, read)
    if forward:
        return Board(value, frozenset(), (), (), (), forward, floor_cells(image))
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = frozenset(key for key in EDGES if _edge(gray, key))
    # 下邻格的胜利小旗可能盖住右下角，47 号原图此时只有 0.71。
    rooms = tuple(sorted((x, y) for x, y in _locations(gray, ("frontier",), 0.64) if _unlocked(image, x, y)))
    skulls = _locations(gray, ("skull", "skull_left", "skull_right"), 0.78)
    # 亮金扎口袋只能直接拾取。已开袋轮廓相似但无亮边，不拿金色泛指宝箱或祭坛。
    bags = tuple(sorted((x, y + 25) for x, y in _locations(gray, ("bag",), 0.89)
                        if y + 25 <= 1126 and _bright_bag(image, x, y)))
    # 图案约比格子中心高 25px。点击格子，不能点到上方格子伸出的旗。
    minions = tuple(sorted((x, y + 25) for x, y in skulls if y + 25 <= 1126))
    # #7 右上角的「战术」悬浮球可能盖住格子。拖到可见区域后再选。
    def visible(points):
        return tuple((x, y) for x, y in points if x < 620 or y > 300)

    return Board(value, edges, visible(rooms), visible(minions), visible(bags), floor_cells=floor_cells(image))


def _bright_bag(image, x, y):
    tile = image[y-56:y+56, x-54:x+54]
    return cv2.countNonZero(cv2.inRange(tile, (130, 210, 223), (255, 255, 255))) > 1100


def picked_up(image, position: Point) -> bool:
    x, y = position
    y -= 25
    # 已开袋与扎口袋的图案中心有少量偏差。只在原格周围 4px 内找，不跨格。
    tile = image[y-60:y+60, max(0, x-58):x+58]
    if tile.shape[0] < 112 or tile.shape[1] < 108 or _bright_bag(image, x, y):
        return False
    score = cv2.matchTemplate(cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY), _template("empty_bag"), cv2.TM_CCOEFF_NORMED)
    return cv2.minMaxLoc(score)[1] >= 0.90


def revealed(image, position: Point) -> bool:
    """原地变为已探索底色或伪装房间露出的石壁。未开格和封锁旗不算成功。"""
    x, y = position
    tile = image[y-53:y+53, x-53:x+53]
    if tile.shape != (106, 106, 3):
        return False
    # 伪装房间上方是连续青色横条，下面露出深色石纹，不能只看亮框消失。
    stripe = cv2.inRange(tile[:20], (140, 150, 0), (190, 220, 20))
    if np.count_nonzero(np.count_nonzero(stripe, axis=1) >= 100) >= 6:
        stone = tile[30:86, 5:101]
        return stone.mean() < 50 and stone.std() >= 3
    glow = cv2.inRange(tile, (95, 120, 0), (230, 255, 65))
    if sum(cv2.countNonZero(side) > 30 for side in (glow[:9], glow[-9:], glow[:, :9], glow[:, -9:])) >= 3:
        return False
    return cv2.countNonZero(cv2.inRange(tile, (39, 36, 15), (62, 65, 34))) > 1200


def cleared(image, position: Point) -> bool:
    x, y = position
    # 46 号骷髅已经变灰，旗帜还没落下，周围仍封锁。等 47 号的旗杆就位。
    pole = image[y-74:y-27, max(0, x-57):x-37]
    if cv2.countNonZero(cv2.inRange(pole, (175, 189, 209), (255, 255, 255))) < 80:
        return False
    tile = cv2.cvtColor(image[y-65:y+40, x-47:x+60], cv2.COLOR_BGR2GRAY)
    return cv2.minMaxLoc(cv2.matchTemplate(tile, _template("cleared"), cv2.TM_CCOEFF_NORMED))[1] >= 0.86


def enemy_row(image):
    """房间内的五个槽位分别缩放，准备页卡片间距与房间不同。"""
    return tuple(cv2.resize(image[588:659, x:x+70], (76, 77), interpolation=cv2.INTER_AREA)
                 for x in range(128, 521, 98))


def same_enemies(image, enemies) -> bool:
    if len(enemies) != 5:
        return False
    for i, ref in enumerate(enemies):
        x = 80 + i * 112
        area = image[491:604, x:x+113]
        if ref.std() < 15 or cv2.minMaxLoc(cv2.matchTemplate(area, ref, cv2.TM_CCOEFF_NORMED))[1] < 0.88:
            return False
    return True

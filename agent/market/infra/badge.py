"""商品格**类型识别**：免费 / 打折 / 金币 / 原价。

顺序与用户定稿一致：**先识别商品框与位置（`layout`），再做类型识别**。

## 为什么不用「每格切一个小窗口去匹配」

徽标挂在格的左上角、有一半探出格子，而相关匹配的分数**对窗口几何很敏感**：同一格同一
模板，窗口 60×60 给 0.999、100×100 给 0.999、79×63 只有 0.266。逐格开窗口等于把这个
不确定性乘以格数——实测逐格窗口下 15 格只认出 5 格。

## 改成：**整个商品区里全局搜索徽标，再归属到格子**

1. 在商品区（所有格子的并集，四周留边）里对三个徽标模板各做一次模板匹配；
2. 取所有 ≥ `BADGE_THRESHOLD` 的命中，按**命中点落在哪个格子**归属（徽标探出格子，
   所以归属用中心点、并给 8% 格宽/格高的容差）；
3. 每格至多取一个徽标（分数最高的）；
4. 没有徽标的格子看价格区域里**蓝像素**：钻石含蓝、金币不含蓝（用户给出，实测钻石 14~18、
   金币 0~3）⇒ 金币商品 或 原价商品。

全局搜索只有 3 次匹配、窗口足够大（不会卡在某个敏感尺寸上），实测 15 格全中。

## 价格区域不再按格高取比例

原来这里用「格顶 + 格高 × 0.76~0.95」裁价格条。实测检测出的行高并不稳定（198 / 180 / 192），
同一比例在不同行落到不同位置，裁剪复核的结果是第 1、2 行裁到了商品名。现在改为
**`price.price_region()` 按颜色分界定位**，并由 `GridLayout.price_tops` 给出每一行的
价格框上沿做锚点——两者都不含格高。
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from utils.game_text import variants
from utils.images import read_image
from .grid import CellRect, GridLayout, complete_frame_up
from .price import price_region

# 徽标命中阈值：实测真命中 0.95~1.00，取 0.90 留余量
BADGE_THRESHOLD = 0.90
# 商品区搜索范围在格子并集四周各留的边（720 基准像素，按缩放换算）
SEARCH_MARGIN = 40

# 徽标归属：**命中中心必须落在某一格的「完整商品框」里**（用户 2026-09-20 定稿的复合判据）。
#
# 完整商品框 = 检出的商品框向上延伸 `COMPLETE_FRAME_UP`（36px，720 基线），正好把探出
# 卡片上缘的徽标整个并进来（徽标纵向占格顶 −12..+32）。于是「这一格有没有徽标、是哪一档」
# 与「这一格叫什么名字、价格多少、是不是已售完」落在**同一个格子矩形**上，不必再把徽标与
# 商品名各自算一遍归属。
#
# 横向用**格子本身的左右边界**（相邻格紧密相接、不重叠，所以判定唯一），
# 纵向用完整商品框。**不再用「与格左上角的归一化距离取最近」**：那条路要额外引入
# `BADGE_ANCHOR` / `BADGE_MAX_DISTANCE` 两个纯经验常量，而它们只是「徽标贴在左上角」这个
# 事实的间接表达。

# 蓝：BGR 序 —— B 高、R 与 G 都低（用户给出的 rgb(0,29,159) 属这一族）
BLUE_MIN_B = 110
BLUE_MAX_RG = 90
BLUE_MIN_PIXELS = 5

ZONE_FREE = "free"
ZONE_DISCOUNT = "discount"

# 徽标：名称 → (文件名, 折扣百分比)
BADGE_FILES = tuple(
    (key if index == 0 else f"{key}@{index}", filename, percent)
    for key, percent in ((ZONE_FREE, None), (f"{ZONE_DISCOUNT}:50", 50), (f"{ZONE_DISCOUNT}:20", 20))
    for index, filename in enumerate(variants()["badge", key])
)


def _scaled_templates(
    templates: dict[str, tuple[np.ndarray, int | None]], ratio: float
) -> dict[str, tuple[np.ndarray, int | None]]:
    """把徽标母版按 `ratio` 缩放到当前画面的商品格尺寸。

    **母版是「绑在商品格上」的，不是「绑在屏幕短边上」的**：它们在受支持的
    16:9、5 列（列周期 143）基线上裁出。`ratio` 取自 `GridLayout.card_scale`，用于
    吸收同一基线内检测出的细小像素偏差。
    """
    if abs(ratio - 1.0) < 0.02:
        return templates
    scaled: dict[str, tuple[np.ndarray, int | None]] = {}
    for key, (template, percent) in templates.items():
        height = max(8, int(round(template.shape[0] * ratio)))
        width = max(8, int(round(template.shape[1] * ratio)))
        interpolation = cv2.INTER_AREA if ratio < 1.0 else cv2.INTER_LINEAR
        scaled[key] = (cv2.resize(template, (width, height), interpolation=interpolation), percent)
    return scaled


def load_badge_templates(image_dir) -> dict[str, tuple[np.ndarray, int | None]]:
    """读入三张徽标母版：`名称 → (BGR 图, 折扣百分比)`。

    RGBA 的透明像素按黑色处理——框架的模板匹配也不做 alpha 掩码。
    """
    result: dict[str, tuple[np.ndarray, int | None]] = {}
    for key, filename, percent in BADGE_FILES:
        path = Path(image_dir) / "daily" / filename
        try:
            image = read_image(path, cv2.IMREAD_UNCHANGED)
        except ValueError:
            continue
        if image.ndim == 3 and image.shape[2] == 4:
            alpha = image[:, :, 3:4].astype(np.float32) / 255.0
            image = (image[:, :, :3].astype(np.float32) * alpha).astype(np.uint8)
        result[key] = (image, percent)
    return result


def _grid_roi(layout: GridLayout, screen: np.ndarray, margin: int) -> tuple[int, int, int, int]:
    """所有格子的并集，四周留边（裁剪到画面内）。"""
    height, width = screen.shape[:2]
    x0 = max(0, min(cell.x for cell in layout.cells) - margin)
    y0 = max(0, min(cell.y for cell in layout.cells) - margin)
    x1 = min(width, max(cell.x + cell.w for cell in layout.cells) + margin)
    y1 = min(height, max(cell.y + cell.h for cell in layout.cells) + margin)
    return x0, y0, x1 - x0, y1 - y0


def _cell_at_anchor(layout: GridLayout, x: int, y: int) -> int | None:
    """徽标中心落在哪一格的**完整商品框**里。

    横向用格子本身的左右边界（相邻格紧密相接、不重叠，判定唯一），纵向用完整商品框
    （检出框向上延伸 `COMPLETE_FRAME_UP`）。完整框与上一行会重叠十几像素，但横向边界
    已经唯一确定格子，所以不会歧义。

    **纵向那一条目前由搜索带保证**（`find_badges` 的逐行带从「行顶 − `SEARCH_MARGIN`(40)」
    起，而 `COMPLETE_FRAME_UP` 是 36，所以能被搜到的框其中心必然落在完整框内）。
    这里仍然写出来，是因为它才是**判据本身**：搜索带是可以调的，判据不该跟着它漂。
    真正在把关的是横向那条——历史 bug（徽标整体错开一列）正是错在这一维。

    **不能用「格子矩形 + 容差、先匹配先赢」**：徽标挂在卡左上角、有一半探出格子，
    给容差就会让相邻两格的判定范围重叠，而先匹配先赢会把徽标判给**左边那一格**。
    实测（训练图，5 列）：第 2~5 格的徽标全部被判成第 1~4 格——整整错开一列，
    而端到端检查只看「打折 50% 有几个」，计数照样对得上，所以一直没暴露。
    """
    up = complete_frame_up(layout.card_scale)
    for index, cell in enumerate(layout.cells):
        if not (cell.x <= x < cell.x + cell.w):
            continue
        if cell.y - up <= y <= cell.y + cell.h:
            return index
    return None


def discount_digits(screen, templates, box):
    """比较 50 和 20 的首位数字，排除共用的 0% 和 OFF 对整图得分的干扰。

    34×34 的两种折扣徽标首位位于 (0, 4, 16, 18)，留两像素修正滑动后的亚像素偏差。
    复核见 tools.measure.market 的 pass 命令。
    """
    x, y, w, h = box
    scores = {}
    for key, (template, percent) in templates.items():
        if percent not in (20, 50) or template.shape[:2] != (h, w):
            continue
        top, bottom, right = round(h * 4 / 34), round(h * 22 / 34), round(w * 16 / 34)
        digit = template[top:bottom, :right]
        window = screen[max(0, y + top - 2):y + bottom + 2, max(0, x - 2):x + right + 2]
        if window.shape[0] >= digit.shape[0] and window.shape[1] >= digit.shape[1]:
            scores[key] = float(cv2.matchTemplate(window, digit, cv2.TM_CCOEFF_NORMED).max())
    return scores


def find_badges(
    screen: np.ndarray,
    layout: GridLayout,
    templates: dict[str, tuple[np.ndarray, int | None]],
    roi: tuple[int, int, int, int] | None = None,
) -> dict[int, tuple[str, float, tuple[int, int, int, int]]]:
    """全局搜索徽标并归属到格子。返回 `格子下标 → (类型键, 分数, 命中框)`。

    `roi` 是**搜索区域**（用户定稿的 `[0,410,720,716]`，也是 `attach.badge_roi`）：
    给了就只在这个范围内找。它是「商品区」而不是「徽标所在的那一小条」——
    模板匹配可以直接在大范围里滑，不必像 OCR 那样把 ROI 收窄到一条带子里。

    **只搜索不足以定类型**：实测同一处徽标会被不止一个模板匹配上（FREE 那格上
    50% 模板也能给 1.000），因此定位到徽标之后还要**在同一个窗口里比一遍三个模板**，
    取分数最高的那档才算类型——即「先定位、再判别」两步。

    **母版按 `layout.card_scale` 缩放后再匹配**：徽标是绑在商品格上的。
    """
    if not layout.cells:
        return {}
    ratio = layout.card_scale
    templates = _scaled_templates(templates, ratio)
    margin = round(SEARCH_MARGIN * ratio)
    gx, gy, gw, gh = _grid_roi(layout, screen, margin)
    if roi is not None and len(roi) == 4 and roi[2] > 0 and roi[3] > 0:
        # 与用户给的搜索区求交（模板匹配能在大范围里滑，所以这里给的是整个商品区）
        rx, ry, rw, rh = (int(v) for v in roi)
        x0, y0 = max(gx, rx), max(gy, ry)
        x1, y1 = min(gx + gw, rx + rw), min(gy + gh, ry + rh)
        gx, gy, gw, gh = x0, y0, max(0, x1 - x0), max(0, y1 - y0)
        if gw < 8 or gh < 8:
            return {}

    # 徽标只出现在**每一行的上缘附近**，因此把搜索区在纵向压成「行首带」：
    # 每行只保留从行顶向上 margin 到向下 40% 格高这一段，行与行之间的空隙不搜。
    # 实测把三次模板匹配的像素量降到约 1/3，命中集合不变——徽标不可能长在行的下半部分。
    strips: list[tuple[int, int]] = []
    for row in range(layout.rows):
        cells = layout.row_cells(row)
        if not cells:
            continue
        top = max(gy, cells[0].y - margin)
        bottom = min(gy + gh, cells[0].y + round(cells[0].h * 0.40))
        if bottom - top >= 8:
            strips.append((top, bottom))

    # 第一遍：任意模板命中即认为「这里有徽标」，记录其窗口
    boxes: list[tuple[int, int, int, int]] = []
    for _key, (template, _percent) in templates.items():
        hits: list[tuple[float, int, int]] = []
        for strip_top, strip_bottom in strips:
            strip = screen[strip_top:strip_bottom, gx : gx + gw]
            if strip.shape[0] < template.shape[0] or strip.shape[1] < template.shape[1]:
                continue
            result = cv2.matchTemplate(strip, template, cv2.TM_CCOEFF_NORMED)
            ys, xs = np.nonzero(result >= BADGE_THRESHOLD)
            hits.extend(
                (float(result[y, x]), gx + int(x), strip_top + int(y)) for y, x in zip(ys, xs)
            )
        hits.sort(reverse=True)
        kept: list[tuple[float, int, int]] = []
        for score, hx, hy in hits:
            if all(abs(hx - kx) > 20 or abs(hy - ky) > 20 for _s, kx, ky in kept):
                kept.append((score, hx, hy))
        for _score, hx, hy in kept:
            boxes.append((hx, hy, template.shape[1], template.shape[0]))

    # 第二遍：每个候选窗口里三个模板都比一遍，取最高分定类型
    found: dict[int, tuple[str, float, tuple[int, int, int, int]]] = {}
    for box in boxes:
        hx, hy, box_w, box_h = box
        # 判别窗口要比模板**宽裕得多**：实测窗口偏紧时判别力会掉
        # （FREE 徽标处：70×70 窗口给 free=0.999 / 50off=0.222；窗口只留 12px 边距时
        #  50% 模板也能凑到 1.000，于是把免费格误判成打折）
        pad = round(28 * ratio)
        cx0, cy0 = max(gx, hx - pad), max(gy, hy - pad)
        cx1 = min(gx + gw, hx + box_w + pad)
        cy1 = min(gy + gh, hy + box_h + pad)
        window = screen[cy0:cy1, cx0:cx1]

        best_key, best_score = None, -1.0
        for key, (template, _percent) in templates.items():
            if window.shape[0] < template.shape[0] or window.shape[1] < template.shape[1]:
                continue
            result = cv2.matchTemplate(window, template, cv2.TM_CCOEFF_NORMED)
            score = float(result.max())
            if score > best_score:
                best_key, best_score = key, score
        if best_key is None:
            continue
        if best_key.startswith(f"{ZONE_DISCOUNT}:"):
            scores = discount_digits(screen, templates, box)
            if scores and max(scores.values()) >= BADGE_THRESHOLD:
                best_key = max(scores, key=scores.get)
        index = _cell_at_anchor(layout, hx + box_w // 2, hy + box_h // 2)
        if index is None:
            continue
        if index not in found or best_score > found[index][1]:
            # 多语言素材参加同一轮竞争，返回与语言无关的分区名。
            found[index] = (best_key.partition("@")[0], best_score, box)
    return found


def blue_pixels(screen: np.ndarray, cell: CellRect, *, price_top: int | None = None) -> int:
    """价格区域内的蓝像素数。钻石图标含蓝、金币图标不含蓝。

    判据用 **BGR**（`icon[:, :, 0]` 是蓝），与 `cv2.imread` 一致——`screen` 必须是 BGR。

    `price_top` 是该行价格框的上沿（`GridLayout.price_tops`）——**建议总是传**：
    已售完的格子价格条换了底色，只有靠它才能退化出一条可用的 ROI。
    """
    height, width = screen.shape[:2]
    x, y, w, h = price_region(screen, cell, price_top=price_top)
    x0, x1 = max(0, x), min(width, x + w)
    y0, y1 = max(0, y), min(height, y + h)
    if x1 <= x0 or y1 <= y0:
        return 0
    icon = screen[y0:y1, x0:x1]
    return int(
        (
            (icon[:, :, 0] > BLUE_MIN_B)
            & (icon[:, :, 2] < BLUE_MAX_RG)
            & (icon[:, :, 1] < BLUE_MAX_RG)
        ).sum()
    )

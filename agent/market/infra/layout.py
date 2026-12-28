"""从截图里**检测**商品格与排列方式（纯函数，无框架依赖）。

## 为什么必须检测，不能写死行列

商品格数随设备与当日上架数变化（模拟器常见每行 5 格、手机常见 4 格），行数也会变。
把「第 N 行第 M 列」写进业务判据，换布局就错位。所以流程是：**先看图把格子找出来，
记住每格的矩形；之后所有定位（徽标、价格框、限购、点击）都相对这个矩形做**。
点击中心也由格子矩形推出，因此换布局不需要改任何业务判据。

## 两轴各自怎么定（**先列后行，互不依赖**）

**列**：列结构是**严格周期**的，但不适合用「找边框」定——实测竖边框是圆角的，颜色还随
稀有度变化（紫/蓝/绿/金），统计会漏格并把商品美术算进来。改用两步：

1. **周期用自相关测**：实测周期 143、自相关 0.77（两倍周期 286 只有 0.06），
   商品美术、徽标、售完蒙版都不改变周期；
2. **相位用亮度对比定**：格边界处是**亮边框**、紧跟着是格内暗底。枚举一个周期内的相位，
   取「边界亮度 − 两侧格内亮度」最大的那个。实测定到 x = 13/156/299/442/585。

列的取样区间取**整幅高度的固定比例段**（`COLUMN_SAMPLE_RANGE`），**与行几何无关**。
这一点不是洁癖：行顶一变，若列检测仍拿「行的纵向中段」取样，自相关就会挑到错误周期
（实测 143 → 180），列随之错位——两轴必须解耦。

**行**：**用价格框上沿锚定**，不用格高、也不用横线配对。

- 价格框（深色价格条，底色实测 `rgb(38,40,35)`）**包含在商品框内部**，两者颜色有明显
  分界：条的上沿紧接商品框里那条亮分隔条，条的左右被商品框竖描边夹住。因此判据就是
  这三个颜色事实，**不需要知道格高**；
- 实测三行的价格框上沿恒为 **572 / 757 / 943**（相邻差 185、186），是画面里最稳的横向结构；
- 由「价格框上沿 − **列周期 × `PRICE_TO_CELL_TOP_RATIO`（0.943）**」得到格顶
  **437 / 623 / 808**，与逐像素量到的商品框上沿完全一致；
  格高 = 列周期 × `CARD_HEIGHT_RATIO`（1.176）= **168**（行距 185.5）。
  **两个几何量都以列周期为基准，不以屏幕短边为基准**——每行几格决定格子多大，
  详见 `_row_bands_from_price_box`。

**为什么原来的横线配对不行**：它给出的格顶是 402 / 628 / 940，行 2、3 分别偏低 41 / 167；
根因是横线里混着顶部海报下沿（357..402，46px 厚的假线）与底部导航条，
「取中位差当行高、再往后走」会把假线当行顶。价格框上沿没有这个问题。

**判据里两条容易被忽略的坑**（都实测过）：

1. **页面背景与价格框底色几乎同色**（实测背景亮度 35.6、价格底色 37.7）。所以「一整行都是
   深色」不能当价格框——卡片之间的空隙、末行以下的空底都会命中（实测多出 y=606..621 与
   y=977..1123 两条假条）。区分它们只能靠**商品框竖描边是否夹着这一行**（见 `frames`）；
2. **已售完格的价格条换成了别的底色**，因此在那一格上「底色匹配」会落空。所以按**每格分别
   统计、取第二高**，只要一行里还有两格是正常价格框，这一行就成立（实测 5 格中 2 格已售完
   仍然检出）。

复算：`tools/measure/rows.py`（逐张证据图打印商品框上沿 / 分隔条 / 价格框上沿与偏移）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

# 边框像素判据：够亮 且 有颜色（近黑间隙与深灰底都不满足）
BORDER_LUM_MIN = 120
BORDER_SAT_MIN = 50

# 行峰判据：一行里至少这么大比例的像素是边框像素（只用于回落路径）
ROW_COUNT_RATIO = 0.50

# 同一段边框的相邻列/行允许合并的距离
MERGE_GAP = 6

# 以下尺寸都以 **720 短边为基准**，运行时按 short_side / 720 换算成实际像素。
# 必须这样做的原因：设备/分辨率不同，MaaFW 交上来的图尺寸也不同（实测把同一张画面缩到
# 短边 1080 后，写死像素的阈值会把噪声认成格子，行列数直接错成 4×10）。
REFERENCE_SHORT_SIDE = 720

# **标定基线的列周期**：5 列铺满 720 短边时实测 143。商品格是自相似的，所以
# 「一张图里的商品格比基线大多少」= 检测到的列周期 / 143，它同时含了
# 「分辨率缩放」与「每行几格」两个因素。凡是以商品格为基准的东西（徽标模板、
# 相对留边）都要按这个比值缩放，不能按 `scale`（那只含分辨率）。
REFERENCE_CARD_PITCH = 143

# 每日市集的商品**总量固定为 15 个**（用户给出的游戏设定，2026-09 确认）。
# 它有两个用途：
#   1. **滑动浏览的停止条件**——凑够 15 格就不必再滑，省掉无谓的滑动与重识别；
#   2. **识别结果的健全性检查**——检出的格子数超过 15 说明检测把噪声当成了格子。
# 该值有变动时改这一处即可。
DAILY_ITEM_TOTAL = 15

# 列检测的纵向取样区间（整幅高度的比例）。**必须与行几何无关**：行顶一变，若还拿
# 「行的纵向中段」取样，自相关会从 143 挑到 180，列跟着错。取值避开顶部横幅与底部导航。
COLUMN_SAMPLE_RANGE = (0.20, 0.85)

# **只支持 16:9，且每行恒为 5 列。** 这条先验只在检测本身不可靠时出手，绝不覆盖
# 一次成功的检测：
#
# 1. 列周期自相关失败时（面板遮挡、画面半成品），用「画面宽 ÷ 先验列数」当周期，
#    相位仍按亮度对比定 —— 总比整幅放弃好；
# 2. 16:9 上检出非 5 列时写进 `note`，让异常浮出来，而不是静默给出错位的格子。
ASPECT_PRIOR = ((16 / 9, 5),)
# 宽高比匹配的容差（相对值）：16:9 的 1.778 与 16:10 的 1.600 要能分开
ASPECT_TOLERANCE = 0.06

# 格子尺寸的合理范围（720 基准），同时用作周期搜索范围
MIN_CELL_W, MAX_CELL_W = 100, 240
MIN_CELL_H, MAX_CELL_H = 80, 320

# 相位打分时的取样窗口：边界处取 ±BORDER_HALF，格内取前后两段
BORDER_HALF = 3
INNER_AFTER = (5, 15)
INNER_BEFORE = (14, 4)

# ---------------------------------------------------------------------------
# 价格框（行锚定的唯一依据）
# ---------------------------------------------------------------------------

# 价格框底色（实测）与容差。
#
# **容差 20 而不是「刚好盖住标定值」的 14**：不同截图路径出来的价格条亮度会整体偏一点，
# 实测 `market-grid-live.png` / `market-grid-20260918.png` 的价格条是 `rgb(52,51,47)`，
# 距常量恰好 **14 —— 正好等于容差，余量为 0**，再加一点亮度就整张图检不出价格框了。
# 实测放宽到 16/18/20/24：7 张证据图 × 2 种降采样的行列数、逐格价格框位置**完全不变**
# （页面背景本来就落在容差内，区分它靠的是「竖描边条数」而不是容差）。
PRICE_BG_RGB = (38, 40, 35)
PRICE_BG_TOLERANCE = 20

# 价格框横向占「一个列周期」的哪一段。实测：列相位 x=13、周期 143，价格框 x 18..129
# （即相位 +5 .. +116）。取 (0.06, 0.80) 略往内收，好让相位有 ±4px 误差时仍落在框内。
PRICE_BOX_X_RANGE = (0.06, 0.80)

# 「这一行是价格框」的三条判据（都在 720 基准上标定）
#
# 1. 价格框横向区间里接近底色的像素占比。**按每格分别统计后取第二高**——一行 5 格里
#    有已售完的格子时整体占比会掉下来（实测 2 格已售完 → 全体 0.57），取第二高则不受影响。
PRICE_DARK_MIN = 0.50
# 2. 同一条 y 上商品框竖描边的**条数下限**。每张卡左右各一条，所以它证明的是
#    「这一行确实夹在商品框里」，而不是「一共有几张卡」。
#
#    实测算术：纯页面背景的行是 **0~2** 条（卡片之间的空隙、末行以下的空底），
#    而价格框所在的行至少 **4** 条。取 4 就能把两者分开。
#    早期写成「列数 + 1」= 5（假设每列都有卡），在**最后一行没排满**时会漏检：
#    实测真机第 4 行只有 3 张卡（第 4 格是空位），价格框上沿的条数正好是 4，被这条卡掉。
FRAME_MIN_RUNS = 4
# 3. 价格框被价格数字/币种图标打断时允许合并的最大空档。第 3 行的金币价格
#    （15,000 / 250,000 / 10,000）把 25px 的条打断 14px；保留 20px 余量覆盖抗锯齿。
#    **放宽是安全的**：合并不许跨越亮分隔条与卡底描边（见 `_runs_with_gap` 的 `blocked`），
#    商品美术的深色底也因此进不来。
PRICE_MERGE_GAP = 20
# 价格框的高度范围。下限排除「徽标下方那一小段背景」这类同色假条（实测高 9~11px），
# 上限排除「整块卡片底色」。
PRICE_MIN_HEIGHT, PRICE_MAX_HEIGHT = 20, 40
# 颜色分界线：价格框上沿往上这么多像素内必须有**亮分隔条**（它是商品框的一部分）。
#
# **这是「距离」而不是「尺寸」，所以不能跟着降采样一路缩小**：分隔条本身有 4~9px 厚，
# 加上抗锯齿的空隙，价格框上沿到分隔条外缘实测可差到 8px（720 基准）。
# 降采样 2× 后 `px(6)` 只剩 3 行，正好漏掉——**基线设备第 3 行就是这么丢的**
# （真值 943..967 明明检出了 run，却因为窗口只回看 3 行、分隔条在第 4 行而被丢弃）。
DIVIDER_LOOKBACK = 6
DIVIDER_LOOKBACK_MIN_ROWS = 4
DIVIDER_MIN_COVERAGE = 0.40

# 价格框上沿 → 商品框上沿的偏移。**以列周期为基准，不以屏幕短边为基准。**
#
# 实测两套真实布局（都是短边 720 的画面）：
#
# **商品格是自相似的，缩放因子是列周期而不是屏幕短边**。即使受支持设备都为
# 16:9，这也让同一基线下的检测误差不会扩散到价格框定位。
PRICE_TO_CELL_TOP_RATIO = 0.943

# 商品框高度同样以列周期为基准（基线：168/143 = 1.175）。
CARD_HEIGHT_RATIO = 1.176

# **完整商品框 = 检出的商品框向上延伸 36px**（用户 2026-09-20 给出，720×1280 基线上量取）。
#
# 检出的框是**卡片**（价格框上沿 − 列周期×0.943 起、高 列周期×1.176），而徽标有一半探出
# 卡片上缘：免费的 44×44 母版中心实测在格左上 +10px，即纵向占 −12..+32。向上延伸 36px
# 正好把三档徽标整个并进来，于是「这一格有没有徽标、是哪一档」可以在**同一格的范围里**
# 复合判断，不必再让徽标与商品名各自算一遍归属。
#
# 与格高的比例 36/168 = 0.214，与列周期的比例 36/143 = 0.252。**按列周期换算**
# （`card_scale`），理由同 `PRICE_TO_CELL_TOP_RATIO`：商品格自相似，缩放基准是列周期。
#
# 注意它**不能**当作逐格 OCR 的 ROI：向上 36px 会与上一行的卡片重叠约 18px
# （卡高 168、行距 185.5），把上一行的价格数字读进来。逐格 OCR 用的 ROI 见
# `market.items.cell_text_roi`，它是**向下收缩**的。
COMPLETE_FRAME_UP = 36

# 完整商品框的倍数形式（乘以列周期）。
COMPLETE_FRAME_UP_RATIO = COMPLETE_FRAME_UP / REFERENCE_CARD_PITCH


def complete_frame_up(card_scale: float) -> int:
    """完整商品框比检出的框高多少像素（按列周期缩放）。"""
    return max(1, int(round(COMPLETE_FRAME_UP * card_scale)))


def complete_frame(cell: "CellRect", card_scale: float) -> tuple[int, int, int, int]:
    """一格的**完整商品框**：检出框向上延伸 `COMPLETE_FRAME_UP`（含徽标）。"""
    up = complete_frame_up(card_scale)
    return cell.x, max(0, cell.y - up), cell.w, cell.h + up


@dataclass(frozen=True)
class _Bounds:
    """按短边换算后的阈值集合。**所有尺寸都从 720 基准乘 scale 得来。**"""

    scale: float

    def px(self, value: float) -> int:
        return max(1, int(round(value * self.scale)))


@dataclass(frozen=True)
class CellRect:
    """一格商品。坐标与传入图一致（绝对坐标）。"""

    x: int
    y: int
    w: int
    h: int
    row: int
    col: int

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2

    def rel(self, offset: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        """把「相对格子左上角的偏移」换算成绝对 ROI。

        分区判据（徽标条带、价格框、限购行）都用这个定位——换布局时偏移不变。
        """
        ox, oy, ow, oh = offset
        return self.x + ox, self.y + oy, ow, oh


@dataclass
class GridLayout:
    """一次检测的结果。"""

    cells: list[CellRect] = field(default_factory=list)
    hlines: list[int] = field(default_factory=list)
    col_pitch: int = 0
    scale: float = 1.0
    note: str = ""
    # 每一行的价格框上沿（与 rows 同序）。它是行的**锚点**，下游按颜色分界定位价格框时
    # 直接用它，不必再按格高取比例。
    price_tops: list[int] = field(default_factory=list)

    @property
    def rows(self) -> int:
        return max((cell.row for cell in self.cells), default=-1) + 1

    @property
    def cols(self) -> int:
        return max((cell.col for cell in self.cells), default=-1) + 1

    def row_cells(self, row: int) -> list[CellRect]:
        return sorted((cell for cell in self.cells if cell.row == row), key=lambda cell: cell.x)

    @property
    def is_complete(self) -> bool:
        """是否已收全当日商品（达到 `DAILY_ITEM_TOTAL`）。

        滑动浏览用它当停止条件：收全了就不必再滑。
        """
        return len(self.cells) >= DAILY_ITEM_TOTAL

    @property
    def card_scale(self) -> float:
        """商品格相对**标定基线**放大了多少倍（基线列周期 143）。

        与 `scale`（短边 / 720）不同：`scale` 只含分辨率缩放，而每行几格同样决定格子多大。
        以商品格为基准的一切（徽标模板、相对留边）都必须按这个比值缩放。

        受支持的 16:9 基线使用列周期约 143；检测值偏离时按该比值校正格内相对坐标。
        """
        if self.col_pitch:
            return self.col_pitch / REFERENCE_CARD_PITCH
        return self.scale

    @property
    def counts(self) -> list[int]:
        return [len(self.row_cells(row)) for row in range(self.rows)]

    def cell_width(self) -> int:
        return int(np.median([cell.w for cell in self.cells])) if self.cells else 0

    def cell_height(self) -> int:
        return int(np.median([cell.h for cell in self.cells])) if self.cells else 0

    def row_price_top(self, row: int) -> int | None:
        """某一行的价格框上沿（绝对 y）；该行不是靠价格框定出来的时为 None。"""
        if 0 <= row < len(self.price_tops):
            return self.price_tops[row]
        return None

    def summary(self) -> str:
        if not self.cells:
            return f"未检测到商品格（{self.note}）"
        return (
            f"检测到 {self.rows} 行 × {self.cols} 列、共 {len(self.cells)} 格；"
            f"格约 {self.cell_width()}×{self.cell_height()}，列周期 {self.col_pitch}，缩放 {self.scale:.2f}"
            + (f"；{self.note}" if self.note else "")
        )


def _border_mask(image: np.ndarray, bounds: _Bounds) -> np.ndarray:
    """边框像素：亮且有颜色。只用亮度与饱和度，因此不区分通道序（RGB/BGR 都行）。"""
    lum = image.mean(axis=2)
    sat = image.max(axis=2) - image.min(axis=2)
    return (lum > BORDER_LUM_MIN) & (sat > BORDER_SAT_MIN)


def _near_price_bg(pixels: np.ndarray, tolerance: int) -> np.ndarray:
    """接近价格框底色的像素。**对通道序不敏感。**

    为什么要把「两种通道序都试一遍」写进判据：`PRICE_BG_RGB` 是按 RGB 记的
    `rgb(38,40,35)`，而喂进来的图有些是 RGB（`detect_layout(screen[:, :, ::-1])`）、
    有些是 BGR（控制器的截图）。三个通道值虽然只差 ≤5，但**像素本身可能正好贴在容差边上**：
    实测 `market-grid-live.png` / `market-grid-20260918.png` 的价格条是 `rgb(52,51,47)`，
    按 RGB 序比对是「差 14 ≤ 14」命中，按 BGR 序比对却成了「差 17」失配——
    于是这两张图**一个价格框都检不出来**，静默退回横线配对（格顶 402/628/940），
    而所有文档都写着「不区分通道序」。

    取两种序的并集就真正与通道序无关了；对近灰的底色来说，这只是把容差对称地放宽一点点。
    """
    target = np.array(PRICE_BG_RGB, dtype=np.int16)
    swap = target[::-1].copy()
    return (np.abs(pixels - target).max(axis=2) <= tolerance) | (
        np.abs(pixels - swap).max(axis=2) <= tolerance
    )


def _price_bg_mask(image: np.ndarray) -> np.ndarray:
    """接近价格框底色的像素（整幅）。通道序无关，见 `_near_price_bg`。"""
    sample = image if image.ndim == 3 else image[:, :, None]
    return _near_price_bg(sample.astype(np.int16), PRICE_BG_TOLERANCE)


def _profile_runs(profile: np.ndarray, threshold: float, bounds: _Bounds) -> list[tuple[int, int]]:
    """连续超阈值的段（先合并近距离段）。"""
    runs: list[list[int]] = []
    start: int | None = None
    for index, value in enumerate(profile):
        if value >= threshold:
            if start is None:
                start = index
        elif start is not None:
            runs.append([start, index - 1])
            start = None
    if start is not None:
        runs.append([start, len(profile) - 1])

    merged: list[list[int]] = []
    for run in runs:
        if merged and run[0] - merged[-1][1] <= bounds.px(MERGE_GAP):
            merged[-1][1] = run[1]
        else:
            merged.append(run)
    return [(a, b) for a, b in merged]


def _runs_with_gap(
    flags: np.ndarray, max_gap: int, blocked: np.ndarray | None = None
) -> list[tuple[int, int]]:
    """连续 True 的段，中间空档 ≤ `max_gap` 行的算同一段。

    价格框的底色会被价格数字与币种图标切开（第 3 行的 15,000 / 250,000 实测切开 14px），
    因此必须允许合空档，否则一条完整的 25px 价格框会被拆成两段、双双过不了高度下限。

    `blocked` 是**不许跨越**的行（这里传「亮分隔条」）。它是必需的：已售完的格子里，
    卡片底色的深色区会从商品美术下方一直连到卡底（实测 y 724..782 的底色占比都是 1.0），
    若不把分隔条当硬边界，这一整段会与真正的价格框合起来变成 80px 的假条。
    """
    runs: list[tuple[int, int]] = []
    start: int | None = None
    last = -1
    for index, value in enumerate(flags):
        if not value:
            continue
        if start is None:
            start = index
        else:
            gap = index - last - 1
            crossed = blocked is not None and bool(blocked[last + 1 : index].any())
            if gap > max_gap or crossed:
                runs.append((start, last))
                start = index
        last = index
    if start is not None:
        runs.append((start, last))
    return runs


def _frame_run_count(border: np.ndarray, min_len: int) -> np.ndarray:
    """逐 y 数「亮描边 x 段」的条数。

    「价格框在商品框内部」的判据就落在它上面：在一个价格框所在的行上，画面里必然横排着
    每张商品框的左右两条竖描边（5 列 ⇒ 10 条）；而卡片之间的空隙、末行以下的空底虽然
    与价格框同色，却没有描边，条数掉到 0~4。**这是两者唯一的区别**（见模块注释）。
    """
    height, width = border.shape
    if width < min_len:
        return np.zeros(height, dtype=np.int64)
    eroded = border.copy()
    for shift in range(1, min_len):
        eroded[:, : width - shift] &= border[:, shift:]
        eroded[:, width - shift :] = False
    if not eroded.any():
        return np.zeros(height, dtype=np.int64)
    starts = eroded & ~np.concatenate(
        [np.zeros((height, 1), dtype=bool), eroded[:, :-1]], axis=1
    )
    return starts.sum(axis=1).astype(np.int64)


def _price_box_columns(spans: list[tuple[int, int]], width: int, bounds: _Bounds) -> np.ndarray:
    """所有格子**价格框**横向覆盖的列（价格框在商品框内部，因此只取列周期的一段）。

    `spans` 已经是传入图的像素坐标，所以这里按比例取整即可，**不能再乘一次 scale**。
    """
    columns = np.zeros(width, dtype=bool)
    for left, right in spans:
        pitch = max(1, right - left)
        start = left + int(round(pitch * PRICE_BOX_X_RANGE[0]))
        stop = left + int(round(pitch * PRICE_BOX_X_RANGE[1]))
        start, stop = max(0, start), min(width, max(start + 1, stop))
        if stop > start:
            columns[start:stop] = True
    return columns


def _price_row_bands(
    dark: np.ndarray,
    border: np.ndarray,
    bounds: _Bounds,
    spans: list[tuple[int, int]],
) -> list[tuple[int, int, int]]:
    """找出各条价格框，返回 `(上沿 y, 下沿 y, 价格框上沿)`。

    **三条判据全部来自颜色**，不含任何「格高」：

    1. 在该格价格框的横向区间里，接近价格框底色的像素占比够高（按格分别统计、取第二高，
       以便容忍已售完的格子换了底色）；
    2. 同一条 y 上，画面里商品框的竖描边条数够多 —— **价格框是包含在商品框内部的**，
       所以它所在的行必然被商品框的左右描边夹住；
    3. 价格框上沿往上几像素内必须有那条亮分隔条 —— 这就是「商品框与价格框之间的分界线」。

    `dark` / `border` 由调用方算好传进来（两者都是整幅逐像素的），避免重复计算——
    实测各占 9ms / 18ms（降采样 2× 时），算两遍就是白白多花 18ms。
    """
    if not spans:
        return []
    height, width = border.shape
    columns = _price_box_columns(spans, width, bounds)
    if not columns.any():
        return []

    frames = _frame_run_count(border, min_len=max(2, bounds.px(2)))
    min_runs = FRAME_MIN_RUNS

    # 每格分别统计底色占比，再取**第二高**：这样一行里有一两格已售完也不影响判定。
    per_cell: list[np.ndarray] = []
    for left, right in spans:
        band = dark[:, left:right][:, columns[left:right]]
        per_cell.append(band.mean(axis=1) if band.size else np.zeros(height))
    if not per_cell:
        return []
    stacked = np.sort(np.vstack(per_cell), axis=0)
    dark_ratio = stacked[-2] if stacked.shape[0] >= 2 else stacked[-1]

    covered = border[:, columns].mean(axis=1)
    inside = (dark_ratio >= PRICE_DARK_MIN) & (frames >= min_runs)

    min_h, max_h = bounds.px(PRICE_MIN_HEIGHT), bounds.px(PRICE_MAX_HEIGHT)
    # 回看窗口取「按 scale 换算」与「至少这么多行」的较大者，理由见 DIVIDER_LOOKBACK 的注释
    lookback = max(DIVIDER_LOOKBACK_MIN_ROWS, bounds.px(DIVIDER_LOOKBACK))
    # 亮分隔条既是「价格框上沿」的判据，也是**合空档时的硬边界**（见 _runs_with_gap）
    divider = covered >= DIVIDER_MIN_COVERAGE
    bands: list[tuple[int, int, int]] = []
    for top, bottom in _runs_with_gap(inside, bounds.px(PRICE_MERGE_GAP), divider):
        if not (min_h <= bottom - top + 1 <= max_h):
            continue
        window = covered[max(0, top - lookback) : top]
        if window.size == 0 or float(window.max()) < DIVIDER_MIN_COVERAGE:
            continue
        bands.append((top, bottom, top))
    return bands


def _row_bands_from_price_box(
    price_bands: list[tuple[int, int, int]], pitch: int, height: int
) -> list[tuple[int, int, int]]:
    """把价格框上沿换算成商品框（行）的上下沿，返回 `(上沿, 下沿, 价格框上沿)`。

    `格顶 = 价格框上沿 − 列周期 × PRICE_TO_CELL_TOP_RATIO`，
    高取 `列周期 × CARD_HEIGHT_RATIO`。

    **两个几何量都以列周期为基准**，不以屏幕短边为基准。16:9、720×1280 基线的
    列周期为 143、偏移为 135、卡高为 168；以比值表达可隔离检测时的小幅像素误差。

    **返回值必须带上被采纳的锚点**：候选里会有被下面的行距守卫丢掉的假条
    （实测 `zone-model-run1.png` 在 y=630 多出一条），若把全部候选当锚点，
    `price_tops` 就会与行错位一格，价格 OCR 会去错的行上裁图。
    """
    if not price_bands:
        return []
    offset = max(1, int(round(pitch * PRICE_TO_CELL_TOP_RATIO)))
    card_h = max(1, int(round(pitch * CARD_HEIGHT_RATIO)))

    bands: list[tuple[int, int, int]] = []
    for top, _bottom, _anchor in price_bands:
        cell_top = top - offset
        if cell_top < 0:
            continue
        # 同一个价格框理论上只会产出一条；万一有两条挨得太近（合空档的边界效应），
        # 只保留上面那条——两行不可能比一个商品框还近。
        if bands and cell_top - bands[-1][0] < card_h:
            continue
        bands.append((cell_top, min(height, cell_top + card_h), top))
    return bands


def _row_bands(runs: list[tuple[int, int]], width: int, bounds: _Bounds) -> list[tuple[int, int]]:
    """**回落路径**：把横线段配成行（仅在画面里找不到价格框时使用）。

    横线段比列复杂：每格上下各一条，格内还可能出现（徽标、价格框、文字都能凑出横线），
    所以不能简单「相邻两段配一对」。做法与列一致——**先定行高**：

    1. 取所有线段起点两两之差里落在合法行高范围内的**中位差**作为候选行高；
    2. 每行 = 上沿（第 k 条线段的下边）到「距它一个行高处最近的线段」的上边；
    3. 从第一条线段开始依次往后走，行高不变。

    **已知不准**：实测它给出的格顶是 402 / 628 / 940，行 2、3 偏低 41 / 167——顶部海报的
    下沿（46px 厚的假线）与底部导航条都会被当成横线。正路是 `_price_row_bands`。
    """
    if len(runs) < 2:
        return []
    starts = [a for a, _b in runs]

    candidates: list[int] = []
    for index in range(len(starts) - 1):
        for later in range(index + 1, len(starts)):
            delta = starts[later] - starts[index]
            if bounds.px(MIN_CELL_H) <= delta <= bounds.px(MAX_CELL_H):
                candidates.append(delta)
    if not candidates:
        return []
    pitch = int(np.median(candidates))

    bands: list[tuple[int, int]] = []
    cursor = 0
    while cursor < len(runs):
        top_run = runs[cursor]
        target = top_run[1] + pitch
        best = min(
            (index for index in range(cursor + 1, len(runs))),
            key=lambda index: abs(runs[index][0] - target),
            default=None,
        )
        if best is None:
            break
        height = runs[best][0] - top_run[1]
        if bounds.px(MIN_CELL_H) <= height <= bounds.px(MAX_CELL_H):
            bands.append((top_run[1], runs[best][0]))
            cursor = best + 1
        else:
            cursor += 1
    return bands


def _expected_columns(width: int, height: int) -> int | None:
    """按画面宽高比给出「每行几格」的先验；没有对应先验时返回 None。

    **16:9 恒为 5 列**（用户定稿）。其他比例不受支持，返回 None。
    """
    if width <= 0:
        return None
    ratio = height / width
    for target, columns in ASPECT_PRIOR:
        if abs(ratio - target) <= ASPECT_TOLERANCE * target:
            return columns
    return None


def _column_pitch(profile: np.ndarray, bounds: _Bounds) -> int:
    """用**自相关**测列周期（格宽 + 间隙）。测不出返回 0（调用方可退回宽高比先验）。"""
    centred = profile - profile.mean()
    ac = np.correlate(centred, centred, mode="full")[len(centred) - 1 :]
    if ac.size == 0 or ac[0] <= 0:
        return 0
    ac = ac / ac[0]
    upper = min(bounds.px(MAX_CELL_W), len(ac) - 1)
    if upper <= bounds.px(MIN_CELL_W):
        return 0
    return int(max(range(bounds.px(MIN_CELL_W), upper + 1), key=lambda lag: ac[lag]))


def _column_phase(profile: np.ndarray, pitch: int, bounds: _Bounds) -> int:
    """定相位：格边界处是亮边框，紧跟着是格内暗底。"""
    if pitch <= 0:
        return 0
    length = len(profile)
    best_phase, best_score = 0, -1e9
    for phase in range(pitch):
        total, count = 0.0, 0
        position = phase
        while position < length:
            half = bounds.px(BORDER_HALF)
            after_lo, after_hi = bounds.px(INNER_AFTER[0]), bounds.px(INNER_AFTER[1])
            before_lo, before_hi = bounds.px(INNER_BEFORE[0]), bounds.px(INNER_BEFORE[1])
            if position - half >= 0 and position + after_hi < length:
                border = float(profile[position - half : position + half].max())
                after = float(profile[position + after_lo : position + after_hi].mean())
                before_start = max(0, position - before_lo)
                before = float(
                    profile[before_start : max(before_start + 1, position - before_hi)].mean()
                )
                total += border - max(after, before)
                count += 1
            position += pitch
        if count:
            score = total / count
            if score > best_score:
                best_phase, best_score = phase, score
    return best_phase


def _column_spans(
    profile: np.ndarray, width: int, bounds: _Bounds, pitch_hint: int | None = None
) -> list[tuple[int, int]]:
    """切出每格的水平区间。**个数由图像决定，不写死。**

    `pitch_hint` 只在自相关测不出周期时生效（例如画面被面板挡住、或截到半成品帧）——
    调用方按宽高比先验给出「画面宽 ÷ 每行格数」，相位仍然照常按亮度对比定。
    """
    pitch = _column_pitch(profile, bounds) or (pitch_hint or 0)
    if pitch <= 0:
        return []
    phase = _column_phase(profile, pitch, bounds)
    position = phase
    while position - pitch >= 0:
        position -= pitch
    starts: list[int] = []
    # 走到 width + pitch：最后一格的右边界在画面外，要多铺一个起点才能把它切出来
    while position < width + pitch:
        starts.append(int(position))
        position += pitch
    if len(starts) < 2:
        return []
    spans = [(starts[i], min(width, starts[i + 1])) for i in range(len(starts) - 1)]
    return [(a, b) for a, b in spans if b - a >= bounds.px(MIN_CELL_W)]


def detect_layout(image: np.ndarray, *, downscale: int = 2) -> GridLayout:
    """检测受支持的 16:9 商品格（对外入口）。

    **性能**：本函数的两笔主要开销都是「按像素/按位置」的——
    边框掩码（整幅逐像素）与相位搜索（每个相位一次 numpy 调用）。两者都随图像尺寸下降，
    因此先**降采样**再检测、把结果坐标乘回去，是最直接的优化：

    | 项 | 720×1280 直接测 | 降采样 2× |
    | --- | --- | --- |
    | 布局检测 | 约 100 ms | 约 30 ms |

    行列周期是几十上百像素级的结构，降到一半完全够用；单测里的 720/900/1080 三档
    缩放不变性仍全绿，说明降采样不改变结论。
    """
    if image is None or image.ndim < 2:
        return GridLayout(note="没有可用的画面")
    height, width = image.shape[:2]
    if _expected_columns(width, height) is None:
        return GridLayout(note=f"不支持的画面比例 {width}x{height}：仅支持 16:9")
    factor = max(1, int(downscale))
    if factor == 1 or image is None or image.size == 0:
        return _detect_layout_once(image)

    small = image[::factor, ::factor]
    layout = _detect_layout_once(small)
    if layout.cells:
        layout.cells = [
            CellRect(
                x=cell.x * factor,
                y=cell.y * factor,
                w=cell.w * factor,
                h=cell.h * factor,
                row=cell.row,
                col=cell.col,
            )
            for cell in layout.cells
        ]
        layout.hlines = [line * factor for line in layout.hlines]
        layout.price_tops = [top * factor for top in layout.price_tops]
        layout.col_pitch *= factor
    layout.scale *= factor
    return layout


def _detect_layout_once(image: np.ndarray) -> GridLayout:
    """单尺度检测（内部实现，坐标与传入图一致）。

    `image` 是**短边 720 基准**的图（只用亮度、饱和度与价格底色，不区分 RGB/BGR）。流程：

    1. **先定列**：在整幅高度的固定比例段上取自相关周期 + 亮度相位 —— 与行几何无关；
    2. **再定行**：用价格框上沿（颜色分界）锚定 —— 不用格高、不用横线配对；
    3. 格子矩形 = 行区间 × 列区间。

    4/5/6 格每行、3/4 行都走同一套逻辑；滑动后重新检测，不依赖上一帧坐标。
    """
    if image is None or image.size == 0:
        return GridLayout(note="空图")

    # 所有绝对尺寸阈值按短边换算：跨设备/跨分辨率的核心一步
    scale = min(image.shape[0], image.shape[1]) / REFERENCE_SHORT_SIDE
    bounds = _Bounds(scale)
    height, width = image.shape[:2]
    grey = image.mean(axis=2)

    # 1. 列：取样区间**与行几何无关**
    top = min(height - 1, round(height * COLUMN_SAMPLE_RANGE[0]))
    bottom = max(top + 1, min(height, round(height * COLUMN_SAMPLE_RANGE[1])))
    profile = grey[top:bottom].mean(axis=0)
    expected = _expected_columns(width, height)
    # 自相关失败时用宽高比先验兜底（**只在失败时**，不覆盖成功的检测）
    hint = width // expected if expected else None
    spans = _column_spans(profile, width, bounds, pitch_hint=hint)
    if not spans:
        return GridLayout(note="整幅图没有检出列周期")

    notes: list[str] = []
    if expected and len(spans) != expected:
        notes.append(
            f"先验说 {height / width:.2f}:1 应是 {expected} 列，实际检出 {len(spans)} 列——可能被面板遮挡"
        )

    # 两张整幅逐像素的掩码只算一次：既供行锚定，也供回落路径与 `hlines` 诊断字段
    border = _border_mask(image, bounds)
    row_profile = border.sum(axis=1).astype(np.float64)
    runs = (
        _profile_runs(row_profile, row_profile.max() * ROW_COUNT_RATIO, bounds)
        if row_profile.max() > 0
        else []
    )

    # 2. 行：价格框上沿（颜色分界）
    price_bands = _price_row_bands(_price_bg_mask(image), border, bounds, spans)
    rows = _row_bands_from_price_box(price_bands, spans[0][1] - spans[0][0], height)
    if not rows:
        # 回落：画面里没有价格框（不在市集页 / 面板遮住商品区）时退回横线配对
        if row_profile.max() <= 0:
            return GridLayout(note="整幅图没有边框像素")
        fallback = _row_bands(runs, width, bounds)
        if not fallback:
            return GridLayout(
                hlines=[(a + b) // 2 for a, b in runs],
                note=f"价格框与横线都没配成行（横线 {len(runs)} 段）",
            )
        notes.append("未检出价格框，回落为横线配对（格顶可能偏低）")
        rows = [(y0, y1, 0) for y0, y1 in fallback]

    cells: list[CellRect] = []
    for row, (y0, y1, _anchor) in enumerate(rows):
        cells.extend(
            CellRect(x=left, y=y0, w=right - left, h=y1 - y0, row=row, col=col)
            for col, (left, right) in enumerate(spans)
        )

    # 检出格数少于当日总量 ⇒ 还没滑到底（不是错误，是很常见的中间态，写进 note 提示调用方）
    if 0 < len(cells) < DAILY_ITEM_TOTAL:
        notes.append(f"只检出 {len(cells)} 格，少于当日总量 {DAILY_ITEM_TOTAL}——画面可能还没滑到底")
    row_counts = [sum(1 for cell in cells if cell.row == row) for row in range(len(rows))]
    if len(set(row_counts)) > 1:
        # **只有最后一行偏短是正常的**（当日上架不足满排）；其余行偏短才说明被遮挡。
        short = [index for index, count in enumerate(row_counts) if count < max(row_counts)]
        if short != [len(row_counts) - 1]:
            notes.append(f"各行格数不一致（{row_counts}），可能有格子被遮挡")

    layout = GridLayout(
        cells=cells,
        hlines=[(a + b) // 2 for a, b in runs],
        col_pitch=spans[0][1] - spans[0][0],
        scale=scale,
        note="；".join(notes),
        # **必须取被采纳的那些锚点**（见 `_row_bands_from_price_box`）：
        # 用全部候选会让 price_tops 与行错位，价格 OCR 会去错的行上裁图。
        price_tops=[anchor for _y0, _y1, anchor in rows if anchor],
    )
    return layout

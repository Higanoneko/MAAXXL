"""模拟每日市集的框架回调、画面和购买数量变化。

实拍使用 daily-market/market-grid-live.png，OCR 结果在 tests/fixtures/market-grid-ocr.json。
按 ROI 裁剪后再按 expected 过滤文本，避免相邻货位串格。选品、价格与购买动作走实际实现。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from types import SimpleNamespace

import numpy as np
from PIL import Image

from custom.reco.daily_market import DailyMarketPick
from market.actions import DailyMarketMaxVerify
from market.infra.layout import detect_layout
from market.infra.text import Token
from market.items import cell_text_roi
from tests import ROOT
from tools.pipeline_nodes import load_pipeline


FIXTURES = ROOT / "tests" / "fixtures"
EVIDENCE = ROOT / "DevDocs" / "evidence" / "daily-market"
MARKET_PIPELINE = ROOT / "assets/resource/base/pipeline/market"

PICK_NODE = "DailyMarketPick"
PANEL_NODE = "MarketPanelReady"
MAX_NODE = "MarketMaxClick"
CONFIG_NODE = "DailyMarketConfig"

# 商品池：`DailyMarketConfig.attach.pool` 的副本，`test_fixture_attach_matches_the_pipeline_config`
# 会核对两者不漂移。顺序即购买优先级。
POOL = [
    "特卖型录",
    "能量大满罐",
    "速通票",
    "培欲房卡",
    "银酒铃",
    "金酒铃",
    "困难模式入场券",
    "观光工坊入场券",
    "健身中心入场券",
    "能量饮料",
    "征才广告",
    "碎片重洗牌",
    "入门营养惊喜包",
    "初级营养惊喜包",
    "空白碎片惊喜包",
    "心得兑换券",
]

# 免费那一格（r0c0「能量饮料」）的商品名框。它的逐格文本带是 x 18..160 / y 522..601，
# 所以拿这个真实坐标造 token，替身会把它裁进**它自己那一格**里——与实机路径一致。
FREE_CELL_NAME_BOX = (41, 540, 65, 22)


class FakeResult:
    """一条 OCR 结果（被测代码只用到框架结果对象的这三个字段）。"""

    def __init__(self, text: str, box: tuple[int, int, int, int], count: int | None = None) -> None:
        self.text = text
        self.box = box
        self.count = count


def inside(box: tuple[int, int, int, int], roi: tuple) -> bool:
    """文本框是否与 ROI 相交——真实的 OCR 只返回落在 ROI 里的结果。"""
    x, y, w, h = box
    rx, ry, rw, rh = (int(v) for v in roi)
    return x + w > rx and x < rx + rw and y + h > ry and y < ry + rh


class FakeDetail:
    def __init__(self, results: list[FakeResult]) -> None:
        self.filtered_results = results
        self.hit = bool(results)
        self.best_result = results[0] if results else None


class FakeController:
    def __init__(self) -> None:
        self.clicks: list[tuple[int, int]] = []
        self.swipes: list[tuple[int, int, int, int]] = []
        # 门禁和数量确认主动截图。选品、内容指纹都直接使用框架传入的当前帧。
        self.cached_image = np.zeros((1280, 720, 3), dtype=np.uint8)

    def post_click(self, x: int, y: int):
        self.clicks.append((x, y))
        return SimpleNamespace(wait=lambda: SimpleNamespace(succeeded=True))

    def post_swipe(self, x1: int, y1: int, x2: int, y2: int, duration: int = 200):
        self.swipes.append((x1, y1, x2, y2))
        return SimpleNamespace(wait=lambda: SimpleNamespace(succeeded=True))

    def post_screencap(self):
        """门禁与数量确认都要**当前**画面（`cached_image` 是点击之前那一帧）。"""
        status = SimpleNamespace(done=True, succeeded=True, cancelled=False)
        return SimpleNamespace(status=status, get=lambda: self.cached_image)


class FakeContext:
    """只实现被测代码真正用到的那部分 Context 接口。

    OCR 替身按 `expected` 做**子串过滤**（与框架 `OCR` 的语义一致），因此「分几遍读、每遍
    读什么」是被真实复现出来的。页面身份的双图标组合用 page_hits 模拟，另用证据图检验。
    """

    def __init__(
        self,
        nodes: dict,
        *,
        screen: list[FakeResult] | None = None,
    ) -> None:
        self.nodes = nodes
        self.screen = screen if screen is not None else default_screen()
        self.overrides: list[dict] = []
        self.page_hits = True
        self.ocr_calls: list[tuple[str, tuple, tuple]] = []
        self.pick_frame = None
        self.tasker = SimpleNamespace(controller=FakeController(), stopping=False)

    def get_node_data(self, name: str):
        return self.nodes.get(name)

    def override_pipeline(self, override: dict) -> bool:
        self.overrides.append(override)
        for node, fields in override.items():
            self.nodes.setdefault(node, {})
            for key, value in fields.items():
                if key == "attach":
                    self.nodes[node].setdefault("attach", {}).update(value)
                else:
                    self.nodes[node][key] = value
        return True

    def override_next(self, name: str, next_list: list[str]) -> bool:
        self.overrides.append({name: {"next": list(next_list)}})
        if name not in self.nodes:
            return False
        self.nodes[name]["next"] = list(next_list)
        return True

    def run_recognition(self, name, image):
        if name == "DailyMarketBuyButton":
            return SimpleNamespace(hit=any(r.box == (380, 780, 165, 60) for r in self.screen))
        assert name in ("DailyMarketPageReady", "MarketPurchaseDialog")
        return SimpleNamespace(hit=self.page_hits)

    def run_recognition_direct(self, reco_type: str, param, image):
        expected = tuple(getattr(param, "expected", ()) or ())
        roi = tuple(getattr(param, "roi", ()) or ())
        # 模拟框架在裁出的局部图上返回相对坐标。记录的仍是原图范围，便于逐格核对。
        x = y = 0
        for source in (self.pick_frame, self.tasker.controller.cached_image):
            if source is None or not np.shares_memory(image, source) or image is source:
                continue
            y, offset = divmod(image.ctypes.data - source.ctypes.data, source.strides[0])
            x = offset // source.strides[1]
            height, width = image.shape[:2]
            assert roi == (0, 0, width, height)
            roi = (x, y, width, height)
            break
        self.ocr_calls.append((reco_type, expected, roi))

        # **先按 ROI 裁**：真实的 OCR 只返回落在 ROI 里的文本，替身也必须这样，
        # 否则「逐格一个小 ROI」这条路径在测试里就退化成整屏读，归属错配测不出来。
        results = self.screen
        if len(roi) == 4 and roi[2] > 0 and roi[3] > 0:
            results = [result for result in results if inside(result.box, roi)]

        results = [FakeResult(r.text, (r.box[0] - x, r.box[1] - y, *r.box[2:])) for r in results]
        # 与框架一致：`expected` 是**子串**匹配，一遍只回来说明文里含该子串的那些结果。
        pattern = expected[0] if expected else ""
        if pattern == ".+":
            return FakeDetail(list(results))
        return FakeDetail([result for result in results if pattern in result.text])


class StepperController(FakeController):
    """数量步进用例专用：点「+」真的会让面板上的数量往前走一格。"""

    def __init__(self, owner: "StepperContext") -> None:
        super().__init__()
        self._owner = owner

    def post_click(self, x: int, y: int):
        owner = self._owner
        if owner.value is not None and (x, y) == DailyMarketMaxVerify.PLUS_POINT:
            owner.value = min(owner.value + owner.step, owner.cap)
        return super().post_click(x, y)


class StepperContext(FakeContext):
    """购买面板还开着的样子：数量是 `value/cap`。

    `value=None` 表示面板上**读不到**数量（与「数量为 0」不同）；`step=0` 表示点「+」不生效
    （实测过的真实故障：数量停在 1/5 不动）。
    """

    def __init__(
        self, nodes: dict, *, cap: int = 5, value: int | None = 1, step: int = 1
    ) -> None:
        super().__init__(nodes)
        self.cap = cap
        self.value = value
        self.step = step
        self.tasker = SimpleNamespace(controller=StepperController(self), stopping=False)

    def run_recognition_direct(self, reco_type: str, param, image):
        screen = [PAGE_ANCHOR_TOKEN, FakeResult("购买", (380, 780, 165, 60))]
        if self.value is not None:
            # 面板上「购买数量 N/M」的实测位置，落在 DailyMarketMaxVerify.QUANTITY_ROI 里
            screen.insert(1, FakeResult(f"购买数量 {self.value}/{self.cap}", (293, 666, 131, 28)))
        self.screen = screen
        return super().run_recognition_direct(reco_type, param, image)


# ---------------------------------------------------------------------------
# 固件、配置与证据图
# ---------------------------------------------------------------------------


@dataclass
class FakeTaskDetail:
    task_id: int


def load_fixture() -> dict:
    return json.loads((FIXTURES / "market-grid-ocr.json").read_text(encoding="utf-8"))


def fixture_tokens() -> list[FakeResult]:
    return [FakeResult(text, tuple(box)) for text, box in load_fixture()["tokens"]]


# 商品区之外的标题干扰项。页面身份只看图标，标题存在也不能放行错误页签。
PAGE_ANCHOR_TOKEN = FakeResult("每日市集", (78, 85, 79, 24))


def default_screen() -> list[FakeResult]:
    """一屏真实 OCR 结果：商品区固件 + 页面锚点。"""
    return fixture_tokens() + [PAGE_ANCHOR_TOKEN]


def grid_image() -> np.ndarray:
    """证据截图，**通道转成 BGR**。

    框架交给 Custom 的图像是 BGR（见 `DevDocs/spec/pipeline-conventions.md`），而 PNG 是 RGB；
    不转通道的话，币种判据（只看蓝通道）会比错通道，点击中心精修也会退化到偏移估算，
    测试就测不到真实路径。
    """
    rgb = np.array(Image.open(EVIDENCE / "market-grid-live.png").convert("RGB"))
    return rgb[..., ::-1].copy()


def free_cell_text_band(image=None) -> tuple[int, int, int, int]:
    """免费那一格（r0c0）的逐格文本带 ROI，**按生产路径算出来**，不写死坐标。"""
    screen = grid_image() if image is None else image
    layout = detect_layout(screen)
    return cell_text_roi(screen, layout, layout.cells[0])


def screen_with_free_sold_out(text: str = "已售完", *, image=None) -> list[FakeResult]:
    """一屏「免费那件已经卖完」的 OCR 结果：其余 14 格保持固件原样。

    实机上免费商品卖完时，那一格的商品名与价格换成 `已售完`，别的格子不动；逐格 ROI 会把
    每条 token 裁进它自己那一格，所以这里与实机的那一屏等价。

    需要它是因为证据图上唯一免费的商品（r0c0「能量饮料」）总能被买走，会盖住后面所有
    「挑别的商品」的用例。
    """
    band = free_cell_text_band(image)
    kept = [token for token in fixture_tokens() if not inside(token.box, band)]
    return [*kept, FakeResult(text, (48, 575, 70, 22)), PAGE_ANCHOR_TOKEN]


def config_attach(**overrides) -> dict:
    """`DailyMarketConfig.attach` 的副本（漂移由 `test_fixture_attach_matches_the_pipeline_config` 拦）。

    `discount_pick` / `coin_pick` 是**默认勾选名单**：生产路径不读它们（运行时读的是 PI
    逐项写下的 `pick_discount_<商品名>` 扁平键），它们是 `tools/check_interface.py` 用来核对
    PI 默认项的权威值。这里照抄一份，好让漂移检查能整份比对。
    """
    attach = {
        "page_node": "DailyMarketPageReady",
        "grid_roi": [0, 415, 720, 655],
        # 徽标搜索区（用户定稿）：整个商品区。模板匹配在它里面滑，归属交给商品框定出的格子。
        "badge_roi": [0, 410, 720, 716],
        "ocr_threshold": 0.7,
        "allow_scroll": True,
        "buy_discount": True,
        "buy_coin": True,
        "pool": POOL,
        "discount_pick": ["金酒铃"],
        "coin_pick": ["金酒铃", "银酒铃", "培欲房卡", "观光工坊入场券", "特卖型录", "征才广告"],
    }
    attach.update(overrides)
    return attach


def build_context(**overrides) -> FakeContext:
    return FakeContext({CONFIG_NODE: {"attach": config_attach(**overrides)}})


def evidence_ocr(
    roi: tuple[int, int, int, int], expected: list[str], threshold: float
) -> list[Token]:
    """固件版的 `market.items.Ocr`：按 ROI 裁剪 + 按 `expected` 子串过滤。"""
    pattern = expected[0] if expected else ""
    kept = [
        Token(text=text, box=tuple(box))
        for text, box in load_fixture()["tokens"]
        if inside(tuple(box), roi)
    ]
    return kept if pattern == ".+" else [token for token in kept if pattern in token.text]


def per_cell_rois(context: FakeContext) -> list[tuple]:
    """逐格 OCR 用过的 ROI，按调用顺序。"""
    return [roi for _type, expected, roi in context.ocr_calls if expected == (".+",)]


def run_pick(
    context: FakeContext,
    *,
    image=None,
    task_id: int = 1,
    node_name: str = PICK_NODE,
    custom_recognition_param: str = "null",
):
    """按框架交上来的形态跑一次选品识别（经 `custom.reco.daily_market` 这层薄壳）。"""
    argv = SimpleNamespace(
        node_name=node_name,
        image=image if image is not None else grid_image(),
        custom_recognition_param=custom_recognition_param,
        task_detail=FakeTaskDetail(task_id),
    )
    context.pick_frame = argv.image
    return DailyMarketPick().analyze(context, argv)


def analyze(
    context: FakeContext,
    *,
    discount=(),
    coin=(),
    image=None,
    task_id: int = 1,
):
    """先写 PI 的勾选键，再跑一次选品识别。

    名单按 PI 的**真实落盘形态**写：每个勾选项一个扁平键（`pick_discount_<商品名>`）。
    不是名字数组——`attach` 是浅合并一层，数组会在合并时被整份替换，勾选互相覆盖。
    """
    attach = context.nodes.setdefault(CONFIG_NODE, {}).setdefault("attach", {})
    for name in discount:
        attach[f"pick_discount_{name}"] = True
    for name in coin:
        attach[f"pick_coin_{name}"] = True
    context.nodes[PICK_NODE] = {"attach": {"carrier": CONFIG_NODE}}
    return run_pick(context, image=image, task_id=task_id)


def pipeline() -> dict:
    return load_pipeline(MARKET_PIPELINE)

"""每日市集**选品流程与 Custom 动作**的单元测试。

测试替身只提供框架接口（`get_node_data` / `run_recognition_direct` / `override_next` /
`post_click` / `post_screencap` …），业务判据全部跑真实实现：`market.daily` 的选品循环、
`market.items` 的逐格识别、`market.actions` 的六个动作。

三份输入都是实测产物，不是手写的理想数据：

| 输入 | 是什么 |
| --- | --- |
| `DevDocs/evidence/daily-market/market-grid-live.png` | 基础设备（720×1280、16:9、5 列）的一屏，15 件商品 |
| `tests/fixtures/market-grid-ocr.json` | 对上面那张图跑一次真实 OCR 的原始输出（77 条） |
| `pipeline/market/daily.json` 的 `DailyMarketConfig.attach` | 权威参数（ROI、商品池、两个总开关） |

**OCR 替身按 ROI 裁剪、按 `expected` 做子串过滤**（与框架 `OCR` 的语义一致）。这一条是
必须的，不是仿真度上的讲究：生产路径是**逐格一个小 ROI**（`market.items.cell_text_roi`），
文字是在那一格自己的范围里读出来的；替身若不裁 ROI，「换一格再读一遍」在测试里就等于
没换，归属错配会被掩盖。

## 分模块的判据放在各自的文件里

重构把市集拆成了几层，纯函数层的判据跟着搬到了对应的文件，本文件只留**流程与动作**：

| 判据 | 在哪 |
| --- | --- |
| 布局检测、列周期、价格框锚定 | `tests/test_market_layout.py`、`tests/test_market_price.py` |
| 逐格识别、分区真值、币种蓝像素 | `tests/test_market_items.py` |
| 点击点（图标质心 / 偏移回退） | `tests/test_market_click.py` |
| 购买规则（总开关 × 名单 × 优先级 × 不买原因） | `tests/test_market_rules.py` |
| 清单缓存（编号、去重、新鲜度） | `tests/test_market_catalog.py` |

## 随重构删掉的用例

- `test_pick_falls_back_to_ocr_when_the_badge_templates_do_not_match`：徽标改成**只**用模板
  匹配（用户 2026-09-20 定稿的三张母版 + `badge_roi`），生产路径里已经没有 OCR 兜底可测；
  对应的新判据是「母版拿掉之后打折整类消失」，见 `test_discount_zones_come_only_from_the_badge_templates`。
- `test_currency_is_marked_so_coin_items_can_be_bought`：同一判据（3 格金币 + 钻石格必须数得到
  蓝像素）已由 `tests/test_market_items.py::test_coin_items_have_no_blue_in_the_price_box` 覆盖；
  本文件只留它的端到端形态 `test_a_coin_item_on_the_list_is_actually_bought`。
- `test_pick_reports_done_with_a_reason_that_distinguishes_the_cases`：「原因要分得开」现在是
  `rules.reason` 的性质（整场收工只有一条原因），由 `tests/test_market_rules.py` 的
  `test_reason_explains_every_refusal` 等覆盖；本文件只断言收工一定带原因。
- `test_build_targets_action_*`（4 条）：`MarketBuildTargets` 这个 Custom 动作已删除（它的名字
  从未出现在任何 Pipeline 节点里），同一份逻辑搬到了 `market.rules.rules_from_attach`，
  由 `tests/test_market_rules.py` 覆盖；「载体节点缺失」的语义留在
  `test_pick_survives_a_missing_carrier_node`。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import cv2
import pytest
from PIL import Image

from custom.reco.daily_market import DailyMarketPick
from market import actions as market_actions
from market import daily as market_daily
from market.actions import (
    DailyMarketHideSoldFixMark,
    DailyMarketMarkFailed,
    DailyMarketMaxVerify,
    DailyMarketPanelGuard,
    DailyMarketPickAction,
    DailyMarketRewardClose,
    pick_detail,
)
from market.infra.badge import BLUE_MIN_PIXELS
from market.infra.click import cell_center_from_name
from market.infra.layout import CellRect, GridLayout, detect_layout
from market.infra.text import (
    ZONE_COIN,
    ZONE_DISCOUNT,
    ZONE_FREE,
    ZONE_FULL_PRICE,
    Token,
)
from market.items import cell_regions, cell_text_roi, read_items
from utils.session import session_of

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
EVIDENCE = ROOT / "DevDocs" / "evidence" / "daily-market"
PIPELINE_PATH = ROOT / "assets" / "resource" / "base" / "pipeline" / "market" / "daily.json"

PICK_NODE = "DailyMarketPick"
PANEL_NODE = "DailyMarketPanelReady"
MAX_NODE = "DailyMarketMaxClick"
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


@pytest.fixture(autouse=True)
def _clean_sessions():
    """运行态按 task_id 存在模块级字典里，用例之间必须互不影响。"""
    from utils import session as session_module

    session_module._SESSIONS.clear()
    yield
    session_module._SESSIONS.clear()


@pytest.fixture(autouse=True)
def _no_waits(monkeypatch):
    """去掉两处「等画面」的固定等待。

    它们在生产里是必要的（面板渲染、面板数字刷新），但测试里没有真实画面要等，
    留着只会让每次运行白等几秒：`PANEL_OPEN_WAIT` 0.5s × 每个选品动作用例、
    `STEP_WAIT` 0.35s × 每次点「+」。
    """
    monkeypatch.setattr(market_actions, "PANEL_OPEN_WAIT", 0)
    monkeypatch.setattr(DailyMarketMaxVerify, "STEP_WAIT", 0)


# ---------------------------------------------------------------------------
# 框架替身
# ---------------------------------------------------------------------------


class FakeResult:
    """一条 OCR 结果（被测代码只用到框架结果对象的这三个字段）。"""

    def __init__(self, text: str, box: tuple[int, int, int, int], count: int | None = None) -> None:
        self.text = text
        self.box = box
        self.count = count


def _inside(box: tuple[int, int, int, int], roi: tuple) -> bool:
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
        return SimpleNamespace(wait=lambda: SimpleNamespace(get=lambda: self.cached_image))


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
        self.tasker = SimpleNamespace(controller=FakeController())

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
        self.ocr_calls.append((reco_type, expected, roi))

        # **先按 ROI 裁**：真实的 OCR 只返回落在 ROI 里的文本，替身也必须这样，
        # 否则「逐格一个小 ROI」这条路径在测试里就退化成整屏读，归属错配测不出来。
        results = self.screen
        if len(roi) == 4 and roi[2] > 0 and roi[3] > 0:
            results = [result for result in results if _inside(result.box, roi)]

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
        self.tasker = SimpleNamespace(controller=StepperController(self))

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
    kept = [token for token in fixture_tokens() if not _inside(token.box, band)]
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
        if _inside(tuple(box), roi)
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
    return json.loads(PIPELINE_PATH.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 漂移闸门：测试里的副本必须跟得上 Pipeline、固件与注册表
# ---------------------------------------------------------------------------


def test_fixture_attach_matches_the_pipeline_config():
    """**回归**：这里的 `attach` 是 Pipeline 载体节点 `DailyMarketConfig.attach` 的副本。

    「副本」必须真的跟得上。上一次漂移就是这么发生的：徽标搜索区从 `[0,420,720,60]` 改成
    用户给的 `[0,410,720,716]` 时，只有 `daily.json` 与 `daily_market.DEFAULT_BADGE_ROI` 改了，
    本文件还留着旧值，于是测试跑的是一套参数、实机跑的是另一套。所以这里**整份比对**：
    多一个键、少一个键、改一个值都算漂移。
    """
    assert config_attach() == pipeline()["DailyMarketConfig"]["attach"]


def test_default_rois_match_the_pipeline_config():
    """代码里的兜底默认值也要和 `daily.json` 一致——`attach` 缺键时生效的就是它们。"""
    live = pipeline()["DailyMarketConfig"]["attach"]
    assert live["page_node"] in pipeline()
    assert list(market_daily.DEFAULT_GRID_ROI) == live["grid_roi"]
    assert list(market_daily.DEFAULT_BADGE_ROI) == live["badge_roi"]


def test_the_ocr_fixture_matches_the_recorded_screenshot():
    """固件要声明它对应哪张证据图、在哪块区域采集；图必须还在，区域必须与 `attach` 一致。"""
    data = load_fixture()
    assert (EVIDENCE / data["image"]).is_file(), data["image"]
    assert data["roi"] == config_attach()["grid_roi"]
    assert len(data["tokens"]) >= 60


def test_every_custom_name_used_by_the_pipeline_is_registered():
    """Pipeline 里写的每个 Custom 名字都必须真的注册过，且注册名与实现一致。

    `action: Custom` 写错名字不会在资源加载时报错，只会在跑到那一步时静默不执行——
    收工还原、门禁、数量确认这三个「不做就买错」的节点全在这张表里。
    """
    from custom import registered_names
    from custom.action import ACTIONS
    from custom.reco import RECOGNITIONS

    used_actions: set[str] = set()
    used_recos: set[str] = set()
    for node in pipeline().values():
        if not isinstance(node, dict):
            continue
        action = node.get("action")
        if isinstance(action, dict) and action.get("type") == "Custom":
            used_actions.add(str(action.get("param", {}).get("custom_action")))
        recognition = node.get("recognition")
        if isinstance(recognition, dict) and recognition.get("type") == "Custom":
            used_recos.add(str(recognition.get("param", {}).get("custom_recognition")))

    assert used_actions, "Pipeline 里应当有 Custom 动作"
    assert used_actions <= set(ACTIONS), used_actions - set(ACTIONS)
    assert used_recos <= set(RECOGNITIONS), used_recos - set(RECOGNITIONS)

    table = {**ACTIONS, **RECOGNITIONS}
    assert all(name == impl.name for name, impl in table.items())
    # 这张表就是 `agent/main.py` 交给 AgentServer 的那份名单
    assert set(registered_names()) == set(table)


# ---------------------------------------------------------------------------
# 选品：一屏怎么读、读几次
# ---------------------------------------------------------------------------


def test_the_screen_is_read_cell_by_cell_before_choosing():
    """**先读全清单，再挑一件**（用户 2026-09-20 定稿的顺序）。

    一屏 15 格就应当有 15 次逐格 OCR，每格一个**不同**的 ROI；读完的结果进清单缓存
    （`session.catalog`）——「编号列表」就是它。
    """
    context = build_context()

    result = analyze(context)

    rois = per_cell_rois(context)
    assert len(rois) == 15, "一屏 15 格就要逐格读 15 次"
    assert len(set(rois)) == 15, "每格的 ROI 必须各不相同，否则等于没换格子"

    catalog = session_of(1).catalog
    assert catalog is not None and len(catalog.screens) == 1
    assert catalog.covered() == 15
    assert result.detail["screen"] == 1


def test_daily_pick_uses_templates_without_ocr_names():
    """名称来自证据图，所有商品 OCR 调用只扫价格框。"""
    image = grid_image()
    context = FakeContext({CONFIG_NODE: {"attach": config_attach()}})

    analyze(context, image=image)

    first = session_of(1).catalog.current().items[0]
    assert first.name == "能量饮料"
    assert first.name_source == "template"
    layout = detect_layout(image)
    text_roi, price_roi = cell_regions(image, layout, layout.cells[0])
    seen = [roi for _type, expected, roi in context.ocr_calls if expected == (".+",)]
    assert price_roi in seen
    assert text_roi not in seen


def test_the_next_round_reuses_the_catalog_and_only_rechecks_the_target_cell():
    """买完一件再回到选品节点，**不重读整屏**；有下一件时只复核那一格。

    复核是刻意的开销（一次 OCR）：清单是上一轮读的，中间可能弹过窗、被别的进程改过画面，
    点错商品的代价比一次 OCR 大得多。没有下一件可买时连复核都不做，直接收工。
    """
    context = build_context(pick_discount_培欲房卡=True, allow_scroll=False)

    first = analyze(context)
    read_round_one = per_cell_rois(context)
    assert first.detail["item"] == "能量饮料"

    second = analyze(context)
    extra = per_cell_rois(context)[len(read_round_one) :]
    assert second.detail["item"] == "培欲房卡"
    assert second.detail["zone"] == ZONE_DISCOUNT
    assert len(extra) == 1, f"缓存命中时应当只复核目标格，实际读了 {len(extra)} 格"
    assert extra[0] in read_round_one, "复核用的 ROI 就是那一格逐格读时的 ROI"

    third = analyze(context)
    assert per_cell_rois(context)[len(read_round_one) + 1 :] == [], "没目标可挑时不该再读"
    assert third.detail["done"] is True


def test_discount_zones_come_only_from_the_badge_templates():
    """徽标是**图**，只认模板匹配：母版没了，打折一整类就消失。

    刻意不再有 OCR 兜底——价格行读到的 `20` / `OFF` 这类文字**不算**打折证据（早期那条路
    要在归属上写一堆容错，正是「把收费商品当免费的买」的来源）。免费是唯一的例外：它还有
    「价格是单个 0」这条文字判据互相印证，而且只提升、不降级。
    """
    screen = grid_image()
    items = read_items(
        screen,
        detect_layout(screen),
        ocr=evidence_ocr,
        pool=POOL,
        templates=None,  # 母版缺失 / 一个都没命中
        badge_roi=tuple(config_attach()["badge_roi"]),
    )

    assert not [item for item in items if item.zone == ZONE_DISCOUNT], "徽标拿不到时不该有打折"
    assert [item.index for item in items if item.zone == ZONE_FREE] == [1], "免费仍有价格 0 兜底"
    assert {item.zone for item in items} == {ZONE_FREE, ZONE_FULL_PRICE, ZONE_COIN}


def test_currency_does_not_overwrite_free_or_discount():
    """免费与打折由**徽标**决定，优先级高于币种——币种只填「还停在原价」的格子。

    证据图上这条判据是硬的：带徽标的 6 格价格区里同样一个蓝像素都没有（实测 0），
    只按币种判会把它们全标成金币，免费与打折一整类丢失。
    """
    screen = grid_image()
    items = read_items(
        screen,
        detect_layout(screen),
        ocr=evidence_ocr,
        pool=POOL,
        templates=market_daily.badge_templates(),
        badge_roi=tuple(config_attach()["badge_roi"]),
    )
    badged = [item for item in items if item.badge_score > 0]

    assert len(badged) == 6, [item.index for item in badged]
    assert {item.zone for item in badged} == {ZONE_FREE, ZONE_DISCOUNT}
    assert all(item.blue_pixels < BLUE_MIN_PIXELS for item in badged)


# ---------------------------------------------------------------------------
# 选品：挑哪一件
# ---------------------------------------------------------------------------


def test_pick_buys_the_free_item_even_with_both_lists_empty():
    """免费商品必买，且不受两份名单限制。

    证据图上唯一免费的是 r0c0「能量饮料」：`FREE!` 徽标（模板分 0.993）+ 价格 `0`，
    两条判据都落在同一格上。第 2 行第 1 格的「困难模式入场券」是 `20% OFF`、价格 8，
    **不是**免费——早期徽标归属跨了行，把它误判成免费，于是一件收费商品会被当成免费的买。
    """
    result = analyze(build_context(), discount=[], coin=[])

    assert result is not None
    assert result.detail["done"] is False
    assert result.detail["item"] == "能量饮料"
    assert result.detail["zone"] == ZONE_FREE
    assert result.detail["price"] == 0


def test_pick_prefers_the_free_item_over_the_discounted_one():
    """免费 > 打折：屏上有免费商品时先买它。"""
    result = analyze(build_context(), discount=["培欲房卡"], coin=[])

    assert result is not None
    assert result.detail["item"] == "能量饮料"
    assert result.detail["zone"] == ZONE_FREE


def test_pick_takes_the_discounted_item_when_there_is_no_free_one():
    """屏上没有可买的免费商品时，名单里的打折商品会被买。"""
    context = build_context()
    context.screen = screen_with_free_sold_out()

    result = analyze(context, discount=["培欲房卡"], coin=[])

    assert result is not None
    assert result.detail["item"] == "培欲房卡"
    assert result.detail["zone"] == ZONE_DISCOUNT
    assert result.detail["price"] == 10


def test_pick_never_buys_a_full_price_item():
    """原价商品不买——即使它在两份名单里。

    证据图上原价的 6 格都带钻石价格图标；把其中两件的名字同时写进两份名单，规则里也只该
    按「原价」处理（`BuyRules.reason` 给出 `原价商品不买`，见 `tests/test_market_rules.py`）。
    """
    context = build_context(
        pick_discount_金酒铃=True,
        pick_coin_金酒铃=True,
        pick_discount_观光工坊入场券=True,
        pick_coin_观光工坊入场券=True,
        allow_scroll=False,
    )
    context.screen = screen_with_free_sold_out()

    result = analyze(context)

    assert result is not None
    assert result.detail["done"] is True
    assert context.tasker.controller.clicks == []


@pytest.mark.parametrize("sold_out_text", ["已售完", "限购：0/1"])
def test_pick_skips_sold_out_items(sold_out_text):
    """买不到的那一格不会被选中。

    主判据是「已售完」的文字（用户 2026-09-20 定稿）；`限购：0/N` 是冗余保险——两者实测
    总是伴随出现，而少买是静默失败、比多买一次便宜，所以两条都留。
    """
    context = build_context(allow_scroll=False)
    context.screen = screen_with_free_sold_out(sold_out_text)

    result = analyze(context)

    assert result is not None
    assert result.detail["done"] is True
    assert result.detail["reason"], "收工时必须给出原因"
    assert context.tasker.controller.clicks == []


def test_a_coin_item_on_the_list_is_actually_bought():
    """**回归**：金币名单不是摆设——勾了就要能买到（整条路径：分区 → 规则 → 点击点）。

    免费那一件在这一屏上已售完，所以选中金币商品这件事本身证明了币种分区真的被赋上了。
    """
    context = build_context(allow_scroll=False)
    context.screen = screen_with_free_sold_out()

    result = analyze(context, discount=[], coin=["银酒铃"])

    assert result is not None
    assert result.detail["item"] == "银酒铃"
    assert result.detail["zone"] == ZONE_COIN
    assert result.detail["price"] == 250000


def test_pick_requires_the_page_anchor():
    """上一代在错误市集按商品名命中过同名商品，因此页面身份是硬前置。

    判据在**逐格读之前**：不在目标页时一次 `.+"` 的 OCR 都不该发生（省掉整屏的识别开销，
    也避免拿别的市集的商品名去命中）。
    """
    context = build_context()
    context.page_hits = False

    result = analyze(context, discount=["培欲房卡"])

    assert result is not None
    assert result.detail["failed"] is True
    assert not result.detail["done"]
    assert "未确认每日市集页签" in result.detail["reason"]
    assert per_cell_rois(context) == []


def test_pick_returns_the_icon_center_not_the_text_box():
    """识别返回给动作的框就是**点击点本身的 4×4**，不是商品名框。

    能量饮料 r0c0 的透明模板命中美术区域，中心为 (71,498)。识别返回中心附近的 4×4 框；
    它独立于旧名称 OCR 框，不使用按文字偏移推算的位置。
    """
    result = analyze(build_context())

    assert result.detail["click"] == [71, 498]
    assert result.box == (69, 496, 4, 4)
    x, y, w, h = result.box
    assert (x + w // 2, y + h // 2) == (71, 498)
    assert cell_center_from_name(FREE_CELL_NAME_BOX) == (77, 600)  # 退化时才会用到


def test_an_ocr_name_cannot_turn_a_blank_image_into_a_known_item():
    layout = GridLayout(cells=[CellRect(18, 438, 142, 166, 0, 0)], col_pitch=142, price_tops=[572])
    items = read_items(
        np.zeros((1280, 720, 3), dtype=np.uint8), layout,
        ocr=lambda roi, expected, threshold: [Token("能量饮料", FREE_CELL_NAME_BOX)],
        pool=POOL,
    )
    assert items == []


def test_pick_survives_a_broken_ocr_result_without_raising():
    """识别里的异常必须在回调边界内被吃掉并记日志：框架只会把它当成未命中。"""
    context = build_context()
    context.screen = [FakeResult("能量饮料", (41, 540))]  # 少了宽高

    result = analyze(context)

    assert result.detail["failed"] is True


def test_pick_survives_a_missing_carrier_node():
    """载体节点缺失会丢掉页面身份参数，此时不能放行任何购买。"""
    context = FakeContext({PICK_NODE: {"attach": {"carrier": "不存在的节点"}}})

    result = run_pick(context, task_id=9)

    assert result is not None
    assert result.detail["failed"] is True
    assert result.detail["click"] is None


# ---------------------------------------------------------------------------
# 选品：没有可买目标时怎么收工
# ---------------------------------------------------------------------------


def screen_without_the_last_row() -> list[FakeResult]:
    """一屏只读到前两行——第三行还没滑出来。

    用它测「继续滑动」那条路：清单**没收全**（`catalog.complete` 为假）才会往下滑。
    一屏读到 15 件时不该再滑——那时候滑动只是白花时间。
    """
    layout = detect_layout(grid_image())
    tail = [cell for cell in layout.cells if cell.row == layout.rows - 1]
    return [
        token
        for token in screen_with_free_sold_out()
        if not any(_inside(token.box, (cell.x, cell.y, cell.w, cell.h)) for cell in tail)
    ]


def test_pick_scrolls_when_nothing_is_buyable_on_screen():
    """当前屏没有可买目标、且清单还没收全时，纵向滑动商品区再读。

    「已到底」由**内容**确认：滑不动之后再滑一次，两次仍一致才算到底（单次「这屏和上屏
    一样」在惯性或回弹没结束时是假阳性，实测过），所以这里正好 2 次滑动。
    """
    image = grid_image()
    image[808:980] = (35, 35, 35)  # 第三行美术也未加载，不能仅删除 OCR 文字。
    context = build_context(allow_scroll=True)
    context.screen = screen_without_the_last_row()
    first = analyze(context, image=image)
    # 改变动画区域，商品清单保持相同。手势由 Pipeline 执行，识别函数只处理当前帧。
    image[1020:1030, 0:100] = (255, 0, 255)
    second = analyze(context, image=image)
    result = analyze(context, image=image)

    assert first.detail["scroll"] and second.detail["scroll"]
    assert session_of(1).catalog.swipes == 2
    assert not context.tasker.controller.swipes
    assert result.detail["done"] is True
    assert "已到底" in result.detail["reason"]


def test_pick_does_not_scroll_once_the_catalog_is_complete():
    """一屏就把当日 15 件读全、且一件都不该买时**不必再滑**。

    「收全当日总量」是滑动浏览的停止条件（`DAILY_ITEM_TOTAL = 15`，用户给出的游戏设定）：
    清单已经收全，再滑也只会读到同一批商品。
    """
    image = grid_image()
    context = build_context(allow_scroll=True)
    context.screen = screen_with_free_sold_out()

    result = analyze(context, image=image)

    assert result.detail["done"] is True
    assert context.tasker.controller.swipes == []
    assert "已收全" in result.detail["reason"]


def test_pick_reports_missing_grid_as_a_failure():
    context = build_context()
    result = analyze(context, image=np.zeros_like(grid_image()))
    assert result.detail["failed"] and not result.detail["done"]
    assert "没有检出商品格" in result.detail["reason"]
    assert not context.tasker.controller.clicks


def test_swipe_limit_is_not_evidence_of_the_end():
    image = grid_image()
    image[808:980] = (35, 35, 35)
    context = build_context(allow_scroll=True)
    context.screen = screen_without_the_last_row()
    market_daily.catalog_of(session_of(1)).swipes = market_daily.MAX_SWIPES
    result = analyze(context, image=image)
    assert result.detail["failed"] and not result.detail["done"]
    assert "达到滑动上限" in result.detail["reason"]
    assert not result.detail["scroll"]


def test_pick_does_not_scroll_when_disabled():
    """`allow_scroll` 关掉时一次都不滑，直接收工。"""
    context = build_context(allow_scroll=False)
    context.screen = screen_with_free_sold_out()

    result = analyze(context)

    assert result is not None
    assert result.detail["done"] is True
    assert context.tasker.controller.swipes == []


def test_a_done_outcome_always_carries_a_reason():
    """收工必须给出原因，不能静默结束（日志里要能看出「为什么没买」）。

    逐格的「不买原因」（原价 / 已售完 / 不在名单里）由 `rules.reason` 给出、各自不同，
    见 `tests/test_market_rules.py`；整场收工时返回给框架的只有这一条。
    """
    context = build_context(allow_scroll=False)
    context.screen = screen_with_free_sold_out()

    result = analyze(context)

    assert result.detail["done"] is True
    assert result.detail["reason"] == "已收全当日 15 件商品，没有可买的目标了"
    assert result.detail["item"] == ""
    assert result.detail["click"] is None


# ---------------------------------------------------------------------------
# 动作：点击、收工、还原勾选、门禁、数量、奖励弹窗、标记失败
# ---------------------------------------------------------------------------


def pick_action_argv(
    *,
    task_id: int = 1,
    detail: dict | None = None,
    box: tuple[int, int, int, int] = (0, 0, 40, 40),
    restore_node: str | None = "DailyMarketHideSoldRestore",
    finish_next: list[str] | None = None,
):
    """`CustomAction.RunArg` 的替身。

    `box` 与 `reco_detail` 是**并列的两个字段**（前者是「前序识别位置」，后者是识别详情），
    所以两处都要给——动作在识别没给点击点时读的是 `argv.box`。
    """
    if restore_node is None:
        param = "null"
    else:
        payload: dict = {"restore_node": restore_node}
        if finish_next is not None:
            payload["finish_next"] = finish_next
        param = json.dumps(payload)
    return SimpleNamespace(
        node_name=PICK_NODE,
        task_detail=FakeTaskDetail(task_id),
        custom_action_name="DailyMarket.PickAction",
        custom_action_param=param,
        reco_detail=SimpleNamespace(
            best_result=SimpleNamespace(detail=detail) if detail is not None else None,
            raw_detail={"all": [{"detail": detail}]} if detail is not None else None,
            box=box,
        ),
        box=box,
    )


def test_pick_action_clicks_the_returned_center():
    """点哪里由识别算出来，动作只按它点；刚点开的商品写进运行态（门禁要用）。"""
    context = build_context()
    context.nodes[PICK_NODE] = {"next": [PANEL_NODE]}
    argv = pick_action_argv(
        detail={"done": False, "item": "能量饮料", "click": [48, 606], "screen": 2},
        box=(46, 604, 4, 4),
    )

    assert DailyMarketPickAction().run(context, argv) is True

    assert context.tasker.controller.clicks == [(48, 606)]
    assert session_of(1).pending_item == "能量饮料"
    assert session_of(1).pending_slot == (2, 0)


def test_pick_action_falls_back_to_the_recognition_box_when_no_point_is_given():
    """识别没给点击点时退回识别框中心——总得点一个地方，不能什么都不做。"""
    context = build_context()
    context.nodes[PICK_NODE] = {"next": [PANEL_NODE]}
    argv = pick_action_argv(detail={"done": False, "item": "能量饮料"}, box=(46, 604, 4, 4))

    assert DailyMarketPickAction().run(context, argv) is True

    assert context.tasker.controller.clicks == [(48, 606)]


def test_pick_action_ends_the_task_by_clearing_its_own_next():
    """收工 = 清空自己的 next（空 next 是框架的终止条件），不需要额外的出口节点。"""
    context = build_context()
    context.nodes[PICK_NODE] = {"next": [PANEL_NODE]}
    argv = pick_action_argv(detail={"done": True, "reason": "目标商品均已售完"})

    assert DailyMarketPickAction().run(context, argv) is True

    assert context.nodes[PICK_NODE]["next"] == []
    assert context.tasker.controller.clicks == []


def test_pick_action_restores_the_hidden_sold_checkbox_when_this_task_cleared_it():
    """**收工前必须把「隐藏已售完商品」点回勾选态**——那是用户自己的设置。

    时序：本任务为了拿到固定网格取消了它（`DailyMarketHideSoldFixMark` 记了一笔），
    所以收工不能直接清空 `next`，要转去还原节点。
    """
    context = build_context()
    context.nodes[PICK_NODE] = {"next": [PANEL_NODE]}
    session_of(3).hide_sold_toggled = True
    argv = pick_action_argv(task_id=3, detail={"done": True, "reason": "商品区已到底"})

    assert DailyMarketPickAction().run(context, argv) is True

    assert context.nodes[PICK_NODE]["next"] == ["DailyMarketHideSoldRestore"]


def test_pick_action_leaves_the_users_checkbox_alone_when_it_was_already_clear():
    """**画面上两种「未勾选」长得一模一样**，所以只有本任务真的点掉过才还原。

    用户本来就没勾时去点一下，等于把用户的设置改掉——判据只能来自运行态那一笔标记。
    """
    context = build_context()
    context.nodes[PICK_NODE] = {"next": [PANEL_NODE]}
    argv = pick_action_argv(task_id=4, detail={"done": True, "reason": "商品区已到底"})

    assert DailyMarketPickAction().run(context, argv) is True

    assert session_of(4).hide_sold_toggled is False
    assert context.nodes[PICK_NODE]["next"] == []


def test_pick_action_cannot_restore_without_a_node_name():
    """没有还原节点时不能谎报成功。"""
    context = build_context()
    context.nodes[PICK_NODE] = {"next": [PANEL_NODE]}
    session_of(5).hide_sold_toggled = True
    argv = pick_action_argv(
        task_id=5, detail={"done": True, "reason": "商品区已到底"}, restore_node=None
    )

    assert DailyMarketPickAction().run(context, argv) is False
    assert not context.tasker.controller.clicks


def test_hide_sold_fix_mark_records_that_this_task_cleared_the_checkbox():
    """标记动作只说明「本任务取消过它」，而且是**按任务**记的。"""
    context = build_context()
    argv = SimpleNamespace(node_name="DailyMarketHideSoldFixMark", task_detail=FakeTaskDetail(6))

    assert DailyMarketHideSoldFixMark().run(context, argv) is True

    assert session_of(6).hide_sold_toggled is True


def test_finish_next_lets_the_pipeline_append_its_own_tail():
    """收工的去向由 Pipeline 给：`finish_next` 是「买完回主页面」那类节点的接入点。

    用户 2026-09-20 定稿的分工是「进入市集 / 点击购买 / 买完回主页面」这三段由他手写，
    所以收工之后要能接上他自己的节点链，而不是把节点名写死在 Python 里。
    """
    context = build_context()
    context.nodes[PICK_NODE] = {"next": [PANEL_NODE]}
    argv = pick_action_argv(
        task_id=7,
        detail={"done": True, "reason": "商品区已到底"},
        restore_node="DailyMarketHideSoldRestore",
        finish_next=["DailyMarketReturnHome"],
    )

    assert DailyMarketPickAction().run(context, argv) is True

    # 没点掉过勾选 ⇒ 不还原，但仍要走 Pipeline 给的尾巴
    assert context.nodes[PICK_NODE]["next"] == ["DailyMarketReturnHome"]


def test_finish_next_runs_after_the_restore():
    """还原在前、`finish_next` 在后：那是本次任务的收尾，必须在用户设置复原之后才跑。"""
    context = FakeContext(pipeline())
    session_of(8).hide_sold_toggled = True
    argv = pick_action_argv(task_id=8, detail={"done": True, "reason": "商品区已到底"})
    params = context.nodes[PICK_NODE]["action"]["param"]["custom_action_param"]
    argv.custom_action_param = json.dumps(params)

    assert DailyMarketPickAction().run(context, argv) is True
    assert context.nodes[PICK_NODE]["next"] == ["DailyMarketHideSoldRestore"]
    assert context.nodes["DailyMarketHideSoldRestore"]["next"] == ["DailyMarketRestoreConfirmed"]
    assert context.nodes["DailyMarketRestoreConfirmed"]["next"] == ["CheckHomepage_Template"]


def test_finish_next_defaults_to_an_empty_tail():
    """没给 `finish_next` 时行为与从前一致：清空 next 结束任务。"""
    context = build_context()
    context.nodes[PICK_NODE] = {"next": [PANEL_NODE]}
    argv = pick_action_argv(task_id=9, detail={"done": True, "reason": "商品区已到底"})

    assert DailyMarketPickAction().run(context, argv) is True

    assert context.nodes[PICK_NODE]["next"] == []
    assert session_of(7).hide_sold_toggled is False


def test_pick_detail_reads_all_three_shapes():
    """实测 `recognition: Custom` 的 detail 落在 raw_detail.all[0]，要三条路径都试。"""
    from_best = SimpleNamespace(best_result=SimpleNamespace(detail={"done": False}))
    from_raw_best = SimpleNamespace(
        best_result=None, raw_detail={"best": {"detail": {"done": True}}}
    )
    from_raw_all = SimpleNamespace(
        best_result=None, raw_detail={"all": [{"detail": {"done": True}}]}
    )

    assert pick_detail(from_best) == {"done": False}
    assert pick_detail(from_raw_best) == {"done": True}
    assert pick_detail(from_raw_all) == {"done": True}
    assert pick_detail(None) == {}


def test_panel_guard_rejects_a_title_that_is_not_the_picked_item():
    """面板标题不是刚选中的那件就关掉：上一代因此买错过东西。"""
    context = build_context()
    session_of(2).pending_item = "入门营养惊喜包"
    context.screen = [
        FakeResult("观光工坊入场券", (297, 376, 122, 37)),
        FakeResult("购买", (380, 780, 165, 60)),
    ]
    argv = SimpleNamespace(node_name=PANEL_NODE, task_detail=FakeTaskDetail(2))

    assert DailyMarketPanelGuard().run(context, argv) is False


def test_full_title_lookup_uses_the_artwork_table_in_all_five_locales():
    import csv
    from market.art import NAME_TABLE, TITLE_COLUMNS

    with NAME_TABLE.open(encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source))
    for row in rows:
        for language in TITLE_COLUMNS:
            text = row[language]
            assert text and DailyMarketPanelGuard._matches(text, row["name_cn"])
            assert not DailyMarketPanelGuard._matches(text + " 2", row["name_cn"])
    assert not DailyMarketPanelGuard._matches("Nutrition Pack E", "初级营养惊喜包")
    assert not DailyMarketPanelGuard._matches("Mega Energy Drink", "能量饮料")
    assert not DailyMarketPanelGuard._matches("Golden Bell Gift", "金酒铃")
    assert not DailyMarketPanelGuard._matches("Gold", "金酒铃")


def test_panel_guard_tolerates_one_misread_character_in_the_title():
    """OCR 实测把「门」读成「内」，标题比对必须容忍一个字的偏差。"""
    context = build_context()
    session_of(3).pending_item = "入门营养惊喜包"
    context.screen = [
        FakeResult("入内营养惊喜包", (297, 376, 122, 37)),
        FakeResult("购买", (380, 780, 165, 60)),
    ]
    argv = SimpleNamespace(node_name=PANEL_NODE, task_detail=FakeTaskDetail(3))

    assert DailyMarketPanelGuard().run(context, argv) is True


def test_panel_guard_rejects_when_the_buy_button_is_missing():
    """标题对得上、但面板里没有「购买」按钮（余额不足时按钮会变样）也要关掉。"""
    context = build_context()
    session_of(8).pending_item = "入门营养惊喜包"
    context.screen = [FakeResult("入门营养惊喜包", (297, 376, 122, 37))]
    argv = SimpleNamespace(node_name=PANEL_NODE, task_detail=FakeTaskDetail(8))

    assert DailyMarketPanelGuard().run(context, argv) is False


def test_panel_guard_rejects_when_the_picked_item_is_unknown():
    """运行态里没有刚选中的商品名（点开动作没跑成）时判异常并关面板，绝不盲买。"""
    context = build_context()
    context.screen = [
        FakeResult("入门营养惊喜包", (297, 376, 122, 37)),
        FakeResult("购买", (380, 780, 165, 60)),
    ]
    argv = SimpleNamespace(node_name=PANEL_NODE, task_detail=FakeTaskDetail(9))

    assert DailyMarketPanelGuard().run(context, argv) is False


def test_quantity_stepper_confirms_the_number_after_each_tap():
    """数量靠逐次点「+」加上去，每步都要重新读「购买数量 N/M」。

    4 次点击（1/5 → 5/5）之后才允许去点「购买」——本动作只返回成功，下单由 Pipeline 的
    `DailyMarketBuyClick` 负责，所以这里不该出现对购买按钮的点击。
    """
    context = StepperContext({CONFIG_NODE: {"attach": config_attach()}}, cap=5, value=1)
    session_of(10).pending_item = "入门营养惊喜包"
    argv = SimpleNamespace(node_name=MAX_NODE, task_detail=FakeTaskDetail(10))

    assert DailyMarketMaxVerify().run(context, argv) is True

    assert context.tasker.controller.clicks == [DailyMarketMaxVerify.PLUS_POINT] * 4


def test_quantity_stepper_refuses_to_buy_below_the_cap(monkeypatch):
    """加不到上限就不买：返回 False 让 Pipeline 走 `on_error`（关面板并跳过该商品）。

    实测「一键最大」有时不生效（数量停在 1/5 不动），所以这里逐次点「+」、每步复核；
    加满 `MAX_STEPS` 次仍不到上限就放弃。上限在用例里压到 2，免得白点 12 次。
    """
    monkeypatch.setattr(DailyMarketMaxVerify, "MAX_STEPS", 2)
    context = StepperContext({CONFIG_NODE: {"attach": config_attach()}}, cap=5, value=1, step=0)
    session_of(11).pending_item = "入门营养惊喜包"
    argv = SimpleNamespace(node_name=MAX_NODE, task_detail=FakeTaskDetail(11))

    assert DailyMarketMaxVerify().run(context, argv) is False

    assert len(context.tasker.controller.clicks) == 2, "应当点了两次「+」才放弃"


def test_max_verify_refuses_when_the_quantity_cannot_be_read():
    """读不到数量时一个键都不点——绝不按没确认过的数量下单。"""
    context = StepperContext({CONFIG_NODE: {"attach": config_attach()}}, value=None)
    session_of(12).pending_item = "入门营养惊喜包"
    argv = SimpleNamespace(node_name=MAX_NODE, task_detail=FakeTaskDetail(12))

    assert DailyMarketMaxVerify().run(context, argv) is False

    assert context.tasker.controller.clicks == []


def test_reward_close_action_marks_the_run_as_purchased():
    context = build_context()
    argv = SimpleNamespace(
        node_name="DailyMarketRewardClose",
        task_detail=FakeTaskDetail(13),
        custom_action_param=json.dumps({"close": [360, 1216]}),
        reco_detail=None,
    )

    assert DailyMarketRewardClose().run(context, argv) is True

    assert session_of(13).bought is True
    assert context.tasker.controller.clicks == [(360, 1216)]


def test_reward_close_falls_back_to_the_default_point():
    """`custom_action_param` 没写关闭点时用默认坐标（屏幕底部中央）。"""
    context = build_context()
    argv = SimpleNamespace(
        node_name="DailyMarketRewardClose",
        task_detail=FakeTaskDetail(14),
        custom_action_param="null",
        reco_detail=None,
    )

    assert DailyMarketRewardClose().run(context, argv) is True

    assert context.tasker.controller.clicks == [DailyMarketRewardClose.DEFAULT_CLOSE]


def test_mark_failed_remembers_the_item_so_it_is_not_picked_again():
    context = build_context()
    session_of(15).pending_item = "金酒铃"
    argv = SimpleNamespace(node_name="DailyMarketMarkFailed", task_detail=FakeTaskDetail(15))

    assert DailyMarketMarkFailed().run(context, argv) is True

    assert session_of(15).is_failed("金酒铃") is True


def test_mark_failed_without_a_pending_item_still_succeeds():
    """取不到商品名时也要正常返回：买不成是业务结果，不该让任务在这里断掉。"""
    context = build_context()
    argv = SimpleNamespace(node_name="DailyMarketMarkFailed", task_detail=FakeTaskDetail(16))

    assert DailyMarketMarkFailed().run(context, argv) is True

    assert session_of(16).failed == set()


def test_preview_reads_the_list_without_opening_or_consuming_a_target():
    context = build_context(preview_only=True, pick_discount_培欲房卡=True)
    result = analyze(context)
    assert result.detail["done"] and result.detail["click"] is None
    assert "培欲房卡" in result.detail["reason"]
    assert session_of(1).catalog.covered() == 15
    assert not session_of(1).catalog.done
    assert not context.tasker.controller.clicks and not context.tasker.controller.swipes


def test_market_entry_does_not_bypass_daily_tab_or_checkbox_verification():
    graph = pipeline()
    assert "DailyMarketAborted" not in graph["DailyMarket"]["next"]
    assert graph["DailyMarketOpenMarket"]["next"] == ["DailyMarketPageReady"]
    assert graph["DailyMarketPageReady"]["next"] == ["DailyMarketHideSoldFix", "DailyMarketUnchecked"]
    assert graph["DailyMarketHideSoldFix"]["next"] == ["DailyMarketHideSoldFixMark"]
    # And 默认点击第一个匹配框（市集购物袋）。目标必须落在实测的勾选框中心。
    for node in ("DailyMarketHideSoldFix", "DailyMarketHideSoldRestore"):
        assert graph[node]["action"]["param"]["target"] == [56, 323]
    for name in ("DailyMarketHideSoldFixMark", "DailyMarketHideSoldRestore", "DailyMarketSwipe"):
        assert graph[name]["recognition"]["param"]["all_of"] == [
            "DailyMarketPageReady", "DailyMarketUncheckedBox",
        ]
    assert graph["DailyMarketRestoreConfirmed"]["recognition"]["param"]["all_of"] == [
        "DailyMarketPageReady", "DailyMarketCheckedBox",
    ]


def invoke_pick_action(context, detail):
    argv = pick_action_argv(detail=detail)
    argv.custom_action_param = json.dumps(context.nodes[PICK_NODE]["action"]["param"]["custom_action_param"])
    return DailyMarketPickAction().run(context, argv)


def test_swipe_action_does_not_replace_next_purchase_or_authorize_paid_confirmation():
    context = FakeContext(pipeline())
    context.nodes[CONFIG_NODE]["attach"]["pick_discount_能量饮料"] = True
    assert invoke_pick_action(context, {"scroll": True})
    assert context.nodes[PICK_NODE]["next"] == ["DailyMarketSwipe"]
    assert not context.tasker.controller.clicks
    for zone, price, buy_node in (
        (ZONE_DISCOUNT, 8, "DailyMarketBuyClick"),
        (ZONE_FREE, 0, "DailyMarketBuyFreeClick"),
    ):
        assert invoke_pick_action(context, {"click": [71, 498], "item": "能量饮料", "zone": zone,
                                            "price": price, "currency": "diamond"})
        assert context.nodes[PICK_NODE]["next"] == [PANEL_NODE]
        assert context.nodes[MAX_NODE]["next"] == [buy_node]
    free = context.nodes["DailyMarketBuyFreeClick"]
    assert free["recognition"]["param"]["all_of"] == [
        "DailyMarketBuyButton", "DailyMarketFreePrice", "DailyMarketZeroText",
    ]
    assert context.nodes[MAX_NODE]["on_error"] == ["DailyMarketPanelCancel", "DailyMarketFailureCleanup"]
    assert free["on_error"] == ["DailyMarketCancelUnconfirmed", "DailyMarketFailureCleanup"]


def test_unconfirmed_payment_cannot_reenter_selection_or_payment():
    graph = pipeline()
    for node in ("DailyMarketBuyClick", "DailyMarketBuyFreeClick"):
        assert graph[node]["next"] == ["DailyMarketRewardClose"]
        assert graph[node]["on_error"] == ["DailyMarketCancelUnconfirmed", "DailyMarketFailureCleanup"]
    assert graph["DailyMarketRewardClose"]["recognition"]["param"]["all_of"] == [
        "RewardPopupVisible_Template"
    ]
    assert graph["DailyMarketRewardClose"]["on_error"] == ["DailyMarketFailureCleanup"]
    assert graph["DailyMarketCancelUnconfirmed"]["next"] == ["DailyMarketFailureCleanup"]
    for node in ("DailyMarketPanelCancel", "DailyMarketCancelUnconfirmed"):
        assert graph[node]["recognition"]["param"]["all_of"] == ["MarketPurchaseDialog"]
        assert graph[node]["action"]["param"]["target"] == [259, 811]
    assert graph["DailyMarketPanelCancel"]["next"] == ["DailyMarketMarkFailed"]
    assert graph["DailyMarketFailureCleanup"]["next"] == ["DailyMarketAborted"]


@pytest.mark.parametrize("toggled", [False, True])
def test_failure_cleanup_only_restores_the_setting_changed_by_this_task(toggled):
    context = FakeContext(pipeline())
    key = "DailyMarketFailureCleanup"
    session_of(1).hide_sold_toggled = toggled
    # 即便传入上一次选品的有效点击点也不能重新购买。
    argv = pick_action_argv(detail={"click": [71, 498], "item": "能量饮料", "zone": ZONE_FREE, "price": 0})
    argv.node_name = key
    argv.custom_action_param = json.dumps(context.nodes[key]["action"]["param"]["custom_action_param"])
    assert DailyMarketPickAction().run(context, argv) is toggled
    assert not context.tasker.controller.clicks
    if toggled:
        assert context.nodes[key]["next"] == ["DailyMarketHideSoldRestore"]
        assert context.nodes["DailyMarketRestoreConfirmed"]["next"] == ["DailyMarketAborted"]
    else:
        assert not context.overrides


def test_abnormal_completion_restores_settings_but_does_not_claim_success():
    context = FakeContext(pipeline())
    result = {"failed": True, "reason": "没有检出商品格"}
    assert not invoke_pick_action(context, result)
    session_of(1).hide_sold_toggled = True
    assert invoke_pick_action(context, result)
    assert context.nodes[PICK_NODE]["next"] == ["DailyMarketHideSoldRestore"]
    assert context.nodes["DailyMarketRestoreConfirmed"]["next"] == ["DailyMarketAborted"]
    args = context.nodes["DailyMarketAborted"]["action"]["param"]
    argv = SimpleNamespace(node_name="DailyMarketAborted", task_detail=FakeTaskDetail(1),
                           custom_action_param=json.dumps(args["custom_action_param"]))
    assert DailyMarketMarkFailed().run(context, argv) is False


@pytest.mark.parametrize("title,item", [
    ("金酒铃小福袋", "金酒铃"), ("金", "金酒铃"),
    ("初级营养惊喜包", "入门营养惊喜包"), ("！", "能量饮料"),
])
def test_panel_guard_does_not_authorize_substrings_or_similar_products(title, item):
    assert not DailyMarketPanelGuard._matches(title, item)
    assert DailyMarketPanelGuard._matches("心得兑换卷", "心得兑换券")


@pytest.mark.parametrize("value,cap", [(0, 1), (2, 1), (0, 0)])
def test_invalid_quantity_is_never_confirmed(value, cap):
    context = StepperContext({}, value=value, cap=cap)
    assert not DailyMarketMaxVerify().run(context, SimpleNamespace(node_name=MAX_NODE))
    assert not context.tasker.controller.clicks


@pytest.mark.parametrize("image,entry,daily,free", [
    ("navigation-20261226/01-start.png", True, False, False),
    ("navigation-20261226/02-market.png", False, True, False),
    ("navigation-20261226/03-free-panel.png", False, False, True),
    ("daily-market/panel-quantity-5of5.png", False, False, False),
    ("daily-market/checkbox-checked.png", False, True, False),
    ("essence-market-5col-a.png", False, False, False),
])
def test_saved_market_icons_distinguish_tabs_and_reject_paid_panel(image, entry, daily, free):
    graph = pipeline()
    frame = cv2.imread(str(EVIDENCE.parent / image))
    def matches(node):
        param = graph[node]["recognition"]["param"]
        assert param["method"] == 10001
        template = cv2.imread(str(ROOT / "assets/resource/base/image" / param["template"][0]))
        x, y, w, h = param["roi"]
        score = 1 - cv2.matchTemplate(frame[y:y+h, x:x+w], template, cv2.TM_SQDIFF_NORMED).min()
        return bool(score >= param["threshold"])

    assert matches("DailyMarketEntryIcon") is entry
    assert all(matches(key) for key in graph["DailyMarketPageReady"]["recognition"]["param"]["all_of"]) is daily
    assert matches("DailyMarketFreePrice") is free

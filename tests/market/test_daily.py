"""每日市集的配置、整屏识别、选品顺序和列表终止条件。"""

from __future__ import annotations

import numpy as np
import pytest

from market import daily as market_daily
from market.infra.badge import BLUE_MIN_PIXELS
from market.infra.click import cell_center_from_name
from market.infra.grid import CellRect, GridLayout
from market.infra.layout import detect_layout
from market.infra.text import ZONE_COIN, ZONE_DISCOUNT, ZONE_FREE, ZONE_FULL_PRICE, Token
from market.items import cell_regions, read_items
from utils.session import session_of

from .daily_fakes import (
    CONFIG_NODE, EVIDENCE, FREE_CELL_NAME_BOX, PICK_NODE, POOL,
    FakeContext, FakeResult, analyze, build_context, config_attach, evidence_ocr, grid_image,
    inside, load_fixture, per_cell_rois, pipeline, run_pick, screen_with_free_sold_out,
)

pytestmark = pytest.mark.usefixtures("daily_market_session")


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


@pytest.mark.evidence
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


@pytest.mark.evidence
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


@pytest.mark.evidence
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


@pytest.mark.evidence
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


@pytest.mark.evidence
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


@pytest.mark.evidence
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


@pytest.mark.evidence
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


@pytest.mark.evidence
def test_pick_prefers_the_free_item_over_the_discounted_one():
    """免费 > 打折：屏上有免费商品时先买它。"""
    result = analyze(build_context(), discount=["培欲房卡"], coin=[])

    assert result is not None
    assert result.detail["item"] == "能量饮料"
    assert result.detail["zone"] == ZONE_FREE


@pytest.mark.evidence
def test_pick_takes_the_discounted_item_when_there_is_no_free_one():
    """屏上没有可买的免费商品时，名单里的打折商品会被买。"""
    context = build_context()
    context.screen = screen_with_free_sold_out()

    result = analyze(context, discount=["培欲房卡"], coin=[])

    assert result is not None
    assert result.detail["item"] == "培欲房卡"
    assert result.detail["zone"] == ZONE_DISCOUNT
    assert result.detail["price"] == 10


@pytest.mark.evidence
def test_pick_never_buys_a_full_price_item():
    """原价商品不买——即使它在两份名单里。

    证据图上原价的 6 格都带钻石价格图标；把其中两件的名字同时写进两份名单，规则里也只该
    按「原价」处理（`BuyRules.reason` 给出 `原价商品不买`，见 `tests/market/test_rules.py`）。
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


@pytest.mark.evidence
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


@pytest.mark.evidence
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


@pytest.mark.evidence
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


@pytest.mark.evidence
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


@pytest.mark.evidence
def test_pick_survives_a_broken_ocr_result_without_raising():
    """识别里的异常必须在回调边界内被吃掉并记日志：框架只会把它当成未命中。"""
    context = build_context()
    context.screen = [FakeResult("能量饮料", (41, 540))]  # 少了宽高

    result = analyze(context)

    assert result.detail["failed"] is True


@pytest.mark.evidence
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
        if not any(inside(token.box, (cell.x, cell.y, cell.w, cell.h)) for cell in tail)
    ]


@pytest.mark.evidence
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


@pytest.mark.evidence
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


@pytest.mark.evidence
def test_pick_reports_missing_grid_as_a_failure():
    context = build_context()
    result = analyze(context, image=np.zeros_like(grid_image()))
    assert result.detail["failed"] and not result.detail["done"]
    assert "没有检出商品格" in result.detail["reason"]
    assert not context.tasker.controller.clicks


@pytest.mark.evidence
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


@pytest.mark.evidence
def test_pick_does_not_scroll_when_disabled():
    """`allow_scroll` 关掉时一次都不滑，直接收工。"""
    context = build_context(allow_scroll=False)
    context.screen = screen_with_free_sold_out()

    result = analyze(context)

    assert result is not None
    assert result.detail["done"] is True
    assert context.tasker.controller.swipes == []


@pytest.mark.evidence
def test_a_done_outcome_always_carries_a_reason():
    """收工必须给出原因，不能静默结束（日志里要能看出「为什么没买」）。

    逐格的「不买原因」（原价 / 已售完 / 不在名单里）由 `rules.reason` 给出、各自不同，
    见 `tests/market/test_rules.py`；整场收工时返回给框架的只有这一条。
    """
    context = build_context(allow_scroll=False)
    context.screen = screen_with_free_sold_out()

    result = analyze(context)

    assert result.detail["done"] is True
    assert result.detail["reason"] == "已收全当日 15 件商品，没有可买的目标了"
    assert result.detail["item"] == ""
    assert result.detail["click"] is None

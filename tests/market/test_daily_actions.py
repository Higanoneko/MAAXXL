"""每日市集的点击、数量复核、付款、回执与收尾路径。"""

from __future__ import annotations

import json
from types import SimpleNamespace

import cv2
import pytest

from market.actions import (
    DailyMarketHideSoldFixMark,
    DailyMarketMarkFailed,
    DailyMarketMaxVerify,
    DailyMarketPanelGuard,
    DailyMarketPickAction,
    DailyMarketRewardClose,
)
from market.infra.text import ZONE_DISCOUNT, ZONE_FREE
from market.panel import matches as matches_title
from tests import ROOT
from utils.recognition import custom_detail
from utils.session import session_of

from .daily_fakes import (
    CONFIG_NODE, EVIDENCE, MAX_NODE, PANEL_NODE, PICK_NODE,
    FakeContext, FakeResult, FakeTaskDetail, StepperContext, analyze, build_context, config_attach, pipeline,
)

pytestmark = pytest.mark.usefixtures("daily_market_session")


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
    context = FakeContext(pipeline())
    argv = pick_action_argv(
        detail={"done": False, "zone": ZONE_FREE, "price": 0, "item": "能量饮料", "click": [48, 606], "screen": 2},
        box=(46, 604, 4, 4),
    )

    argv.custom_action_param = json.dumps(context.nodes[PICK_NODE]["action"]["param"]["custom_action_param"])
    assert DailyMarketPickAction().run(context, argv) is True

    assert context.tasker.controller.clicks == [(48, 606)]
    assert session_of(1).pending_item == "能量饮料"
    assert session_of(1).pending_slot == (2, 0)


def test_pick_action_falls_back_to_the_recognition_box_when_no_point_is_given():
    """识别没给点击点时退回识别框中心——总得点一个地方，不能什么都不做。"""
    context = FakeContext(pipeline())
    argv = pick_action_argv(detail={"done": False, "zone": ZONE_FREE, "price": 0, "item": "能量饮料"}, box=(46, 604, 4, 4))

    argv.custom_action_param = json.dumps(context.nodes[PICK_NODE]["action"]["param"]["custom_action_param"])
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
    assert context.nodes["DailyMarketRestoreConfirmed"]["next"] == ["QueuePageEnd", "CheckHomepage_Template"]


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

    assert custom_detail(from_best) == {"done": False}
    assert custom_detail(from_raw_best) == {"done": True}
    assert custom_detail(from_raw_all) == {"done": True}
    assert custom_detail(None) == {}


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
            assert text and matches_title(text, row["name_cn"])
            assert not matches_title(text + " 2", row["name_cn"])
    assert not matches_title("Nutrition Pack E", "初级营养惊喜包")
    assert not matches_title("Mega Energy Drink", "能量饮料")
    assert not matches_title("Golden Bell Gift", "金酒铃")
    assert not matches_title("Gold", "金酒铃")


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


def test_panel_guard_recaptures_failed_job_and_blank_title_without_using_old_cache(monkeypatch):
    context = build_context()
    session_of(8).pending_item = "入门营养惊喜包"
    controller = context.tasker.controller
    captures = []

    def capture():
        captures.append(len(captures))
        status = SimpleNamespace(done=True, succeeded=len(captures) > 1, cancelled=False)

        def read():
            assert status.succeeded
            context.screen = [] if len(captures) == 2 else [
                FakeResult("入门营养惊喜包", (297, 376, 122, 37)),
                FakeResult("购买", (380, 780, 165, 60)),
            ]
            return controller.cached_image

        return SimpleNamespace(status=status, get=read)

    monkeypatch.setattr(controller, "post_screencap", capture)
    argv = SimpleNamespace(node_name=PANEL_NODE, task_detail=FakeTaskDetail(8))
    assert DailyMarketPanelGuard().run(context, argv)
    assert len(captures) == 3 and not controller.clicks


@pytest.mark.parametrize("stopping, expected", [(True, 0), (False, 1)])
def test_stalled_capture_has_one_outstanding_job_and_never_clicks(monkeypatch, stopping, expected):
    context = build_context()
    session_of(8).pending_item = "入门营养惊喜包"
    controller = context.tasker.controller
    context.tasker.stopping = stopping
    captures = []

    def capture():
        captures.append(True)
        return SimpleNamespace(status=SimpleNamespace(done=False))

    monkeypatch.setattr(controller, "post_screencap", capture)
    monkeypatch.setattr("utils.capture.monotonic", iter([0, 0, 1, 11]).__next__)
    argv = SimpleNamespace(node_name=PANEL_NODE, task_detail=FakeTaskDetail(8))
    assert not DailyMarketPanelGuard().run(context, argv)
    assert len(captures) == expected and not controller.clicks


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


def test_quantity_stepper_does_not_repeat_unconfirmed_increment():
    """一笔加量没有回执，只重读，不能继续点加号。"""
    context = StepperContext({CONFIG_NODE: {"attach": config_attach()}}, cap=5, value=1, step=0)
    session_of(11).pending_item = "入门营养惊喜包"
    argv = SimpleNamespace(node_name=MAX_NODE, task_detail=FakeTaskDetail(11))

    assert DailyMarketMaxVerify().run(context, argv) is False

    assert context.tasker.controller.clicks == [DailyMarketMaxVerify.PLUS_POINT]


def test_missing_quantity_during_increment_is_reread_without_repeating_click(monkeypatch):
    context = StepperContext({CONFIG_NODE: {"attach": config_attach()}}, cap=2, value=1)
    session_of(10).pending_item = "入门营养惊喜包"
    samples = iter([(1, 2), (None, None), (2, 2), (2, 2)])
    monkeypatch.setattr("market.actions.read_quantity", lambda *_: next(samples))
    argv = SimpleNamespace(node_name=MAX_NODE, task_detail=FakeTaskDetail(10))
    assert DailyMarketMaxVerify().run(context, argv)
    assert context.tasker.controller.clicks == [DailyMarketMaxVerify.PLUS_POINT]


@pytest.mark.parametrize("samples,expected", [
    ([(1, 5), (1, 5), (2, 5), (2, 5)], True),
    ([(2, 5), (1, 5)], False),
    ([(3, 5)], False),
    ([(2, 4)], False),
    ([(2, 5), (None, None)], False),
    ([(1, 5)] * 5 + [(2, 5)], False),
])
def test_quantity_waits_for_two_consecutive_matching_frames(monkeypatch, samples, expected):
    verifier = DailyMarketMaxVerify()
    sequence = iter(samples)
    monkeypatch.setattr(verifier, "_read", lambda *_: next(sequence))
    assert verifier._advanced(None, None, 1, 5) is expected


def test_quantity_step_limit_remains_bounded(monkeypatch):
    monkeypatch.setattr(DailyMarketMaxVerify, "MAX_STEPS", 2)
    context = StepperContext({CONFIG_NODE: {"attach": config_attach()}}, cap=5, value=1)
    session_of(11).pending_item = "入门营养惊喜包"
    assert not DailyMarketMaxVerify().run(context, SimpleNamespace(node_name=MAX_NODE, task_detail=FakeTaskDetail(11)))
    assert context.tasker.controller.clicks == [DailyMarketMaxVerify.PLUS_POINT] * 2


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
        node_name="MarketRewardClose",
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
        node_name="MarketRewardClose",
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


@pytest.mark.evidence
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
        assert graph[name]["recognition"]["param"]["all_of"] == ["DailyMarketUnchecked"]
    assert graph["DailyMarketUnchecked"]["recognition"]["param"]["all_of"] == [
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
    assert context.nodes[MAX_NODE]["on_error"] == ["MarketPanelCancel", "[Anchor]MarketFailure"]
    assert free["on_error"] == ["MarketCancelUnconfirmed", "DailyMarketFailureCleanup"]


def test_unconfirmed_payment_cannot_reenter_selection_or_payment():
    graph = pipeline()
    for node in ("DailyMarketBuyClick", "DailyMarketBuyFreeClick"):
        assert graph[node]["next"] == ["MarketRewardClose"]
        assert graph[node]["on_error"] == ["MarketCancelUnconfirmed", "DailyMarketFailureCleanup"]
    assert graph["MarketRewardClose"]["recognition"]["param"]["all_of"] == [
        "RewardPopupVisible_Template"
    ]
    assert graph["MarketRewardClose"]["on_error"] == ["[Anchor]MarketFailure"]
    assert graph["MarketCancelUnconfirmed"]["next"] == ["[Anchor]MarketFailure"]
    assert graph[PICK_NODE]["anchor"]["MarketFailure"] == "DailyMarketFailureCleanup"
    for node in ("MarketPanelCancel", "MarketCancelUnconfirmed"):
        assert graph[node]["recognition"]["param"]["all_of"] == ["MarketPurchaseDialog"]
        assert graph[node]["action"]["param"]["target"] == [259, 811]
    assert graph["MarketPanelCancel"]["next"] == ["[Anchor]MarketAfterCancel"]
    assert graph[PICK_NODE]["anchor"]["MarketAfterCancel"] == "DailyMarketMarkFailed"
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
    assert not matches_title(title, item)
    assert matches_title("心得兑换卷", "心得兑换券")


@pytest.mark.parametrize("value,cap", [(0, 1), (2, 1), (0, 0)])
def test_invalid_quantity_is_never_confirmed(value, cap):
    context = StepperContext({}, value=value, cap=cap)
    assert not DailyMarketMaxVerify().run(context, SimpleNamespace(node_name=MAX_NODE))
    assert not context.tasker.controller.clicks


@pytest.mark.evidence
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

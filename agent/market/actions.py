"""市集相关 Custom 动作的实现。

框架的 `action: Custom` 只能拿到**自己这个节点**的识别详情，所以「点哪里」「点开的是哪一件」
这类跨节点的值只能经运行态（`utils.session`）传递。

| 动作 | 干什么 | 为什么只能写在 Python 里 |
| --- | --- | --- |
| `DailyMarket.PickAction` | 点开选中的商品格；或结束购买循环 | 点击位置由识别算出来（图标中心），框架的 `Click` 只能点识别框或固定坐标 |
| `DailyMarket.HideSoldFixMark` | 记一笔「本任务取消过『隐藏已售完商品』」 | 画面上「我们取消的」与「本来就没勾」完全一样，只能靠运行态区分；点击本身仍在 Pipeline |
| `DailyMarket.PanelGuard` | 购买面板门禁（标题是不是刚选中的那件、有没有「购买」按钮） | 挂在识别上的参数无法引用上一节点识别出的商品名 |
| `DailyMarket.MaxVerify` | 逐次点「+」把数量加到上限，每步复核「购买数量 N/M」 | 同上：要读多帧、按结果决定下一步 |
| `DailyMarket.RewardClose` | 关「获得奖励」弹窗，并把本任务标成「已经买成过」 | 记录运行态 |
| `DailyMarket.MarkFailed` | 把当前商品判为「本轮买不成」 | 记录运行态 |

**名单合并（原 `Market.BuildTargets`）已删。** 它没有出现在任何 Pipeline 节点里，而同一份
逻辑现在是 `market/rules.py` 的 `rules_from_attach`——由选品识别按轮调用，规则本身还有了
「免费必买 / 打折总开关 / 金币总开关 / 逐件勾选」四层结构（用户 2026-09-20 定稿）。
"""

from __future__ import annotations

import json
from dataclasses import replace
import time
from typing import Any

from maa.context import Context
from maa.custom_action import CustomAction
from maa.pipeline import JOCR

from utils.game_text import KOREAN_MODEL
from utils.params import as_bool, load_params
from utils.session import session_of
from utils.status import Status
from .art import title_key, titles_by_locale
from .infra.text import ZONE_FREE
from .daily import catalog_of, read_attach
from .payment import Order, PAID_CURRENCIES, price_matches, read_quantity
from .rules import rules_from_attach

# 点击商品格之后等面板出现的时间。面板不是立刻出现的，门禁紧接着要截图，
# 等这一小会儿比让门禁去猜稳定得多。
PANEL_OPEN_WAIT = 0.5


def pick_detail(reco_detail: Any) -> dict:
    """取上游 Custom 识别返回的 detail。

    实测 `recognition: Custom` 的识别结果里 `best` 为 null、`detail` 落在 `all[0]`
    （框架按算法类型解析结果，Custom 没有对应的 `best_result`），因此三条路径都要试：
    `best_result.detail` → `raw_detail.best.detail` → `raw_detail.all[0].detail`。
    """
    best = getattr(reco_detail, "best_result", None)
    parsed = _as_dict(getattr(best, "detail", None))
    if parsed:
        return parsed

    raw = getattr(reco_detail, "raw_detail", None) or {}
    if not isinstance(raw, dict):
        return {}
    best_node = raw.get("best")
    if isinstance(best_node, dict):
        parsed = _as_dict(best_node.get("detail"))
        if parsed:
            return parsed
    for node in raw.get("all") or []:
        if isinstance(node, dict):
            parsed = _as_dict(node.get("detail"))
            if parsed:
                return parsed
    return {}


def _as_dict(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value:
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


class DailyMarketPickAction(CustomAction):
    name = "DailyMarket.PickAction"

    """选品节点的动作：点开选中的商品格，或结束购买循环。

    **必须与识别挂在同一个节点上。** 实测 `action: Custom` 拿到的 `reco_detail` 是
    **自己这个节点**的识别结果，不是前一个节点的——所以「识别一个节点、动作放另一个节点」
    这条路走不通，识别返回的点击中心只有在同一节点上才拿得到。

    框架的 `Click` 只能点识别框或固定坐标：识别框是商品格中心的 4×4（识别返回的就是点击点），
    固定坐标又把「第几格」写死，所以点击位置由识别算出来，动作只负责按它点。
    """

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        status = Status(context, argv.node_name)
        params = load_params(argv.custom_action_param)
        if params.get("abort_reason"):
            # 异常收尾只复用设置还原逻辑。不得读取前一次选品结果或重新打开商品。
            return self._finish(context, argv, {"failed": True, "reason": params["abort_reason"]}, status)

        detail = pick_detail(argv.reco_detail)
        if detail.get("done") or detail.get("failed"):
            return self._finish(context, argv, detail, status)

        if detail.get("scroll"):
            node = params.get("scroll_node")
            return bool(node and context.override_next(argv.node_name, [node]))
        if detail.get("unhide"):
            node = params.get("unhide_node")
            return bool(node and context.override_next(argv.node_name, [node]))
        if not detail.get("item"):
            status.warn("缺少选品结果，拒绝点击")
            return False
        session = session_of(_task_id(argv))
        catalog = catalog_of(session)
        catalog.order = None
        if params.get("quantity_node"):
            zone = detail.get("zone")
            if zone == ZONE_FREE:
                if not params.get("free_node") or detail.get("price") not in (None, 0):
                    status.warn("免费标记与价格冲突，拒绝点击")
                    return False
                buy_node = params["free_node"]
            elif zone in PAID_CURRENCIES:
                unit_price = detail.get("price")
                currency = PAID_CURRENCIES[zone]
                if type(unit_price) is not int or unit_price <= 0 or currency != detail.get("currency"):
                    status.warn("没有匹配的币种和有效单价，拒绝打开付费商品")
                    return False
                node = context.get_node_data(argv.node_name) or {}
                attach = read_attach(context, node, session)
                rules = rules_from_attach(attach, as_bool=as_bool)
                name = str(detail["item"])
                if as_bool(attach.get("preview_only")) or not rules.permits_paid(zone, name):
                    status.warn("未获该市集和商品的付费授权，拒绝打开面板")
                    return False
                buy_node = params["paid_node"]
                catalog.order = Order(name, currency, unit_price, buy_node)
            else:
                return False
            # 前一次可能改道去滑动。每次购买都恢复面板入口，并只开放本类的确认动作。
            if not context.override_next(argv.node_name, [params["panel_node"]]):
                return False
            if not context.override_next(params["quantity_node"], [buy_node]):
                return False

        point = detail.get("click")
        if not (isinstance(point, (list, tuple)) and len(point) == 2):
            x, y, w, h = argv.box
            point = (x + w // 2, y + h // 2)
        session.pending_item = str(detail.get("item") or "")
        session.pending_slot = (int(detail.get("screen") or 0), int(detail.get("index") or 0))
        status.note(
            f"点开商品格「{detail.get('item', '?')}」@ ({int(point[0])}, {int(point[1])})"
        )
        ok = bool(context.tasker.controller.post_click(int(point[0]), int(point[1])).wait().succeeded)
        # 面板不是立刻出现的：留一点时间给它在门禁截图之前渲染出来。
        time.sleep(PANEL_OPEN_WAIT)
        return ok

    @staticmethod
    def _finish(context: Context, argv: CustomAction.RunArg, detail: dict, status: Status) -> bool:
        """结束购买循环；**本任务取消过「隐藏已售完商品」时先去还原它**。

        还原是用户 2026-09-20 定稿的要求：那个勾选是用户的设置，本任务为了拿到固定网格
        把它取消了，收工前必须点回勾选态。

        **「本来就没勾」不还原。** 画面上两种情况的勾选框长得一模一样（都是未勾选），
        所以判据只能来自运行态：`DailyMarketHideSoldFixMark` 节点在我们真的点掉它时记的那一笔。

        收工的**去向**完全由 Pipeline 给：
        `custom_action_param.restore_node`（可选）是「还原『隐藏已售完商品』」那一步，
        `custom_action_param.finish_next`（可选，字符串数组）是收工之后要走的节点链——
        例如把「买完回主页面」的那个节点填在这里。Python 里不写死任何节点名，
        Pipeline 仍然是流程的唯一描述。

        next 是候选列表。还原与回主页必须由确认节点串联，不能并列。
        """
        status.note(f"购买循环结束：{detail.get('reason', '没有可买的目标')}")
        session = session_of(_task_id(argv))
        if session.catalog:
            session.catalog.order = None
        params = load_params(argv.custom_action_param)
        restore = str(params.get("restore_node") or "")
        finish = params.get("finish_next")
        finish_next = [str(name) for name in finish] if isinstance(finish, list) else []

        if detail.get("failed"):
            status.warn(str(detail.get("reason") or "选品异常"))
            if not session.hide_sold_toggled:
                return False
            finish_next = [params["abort_node"]]
        if session.hide_sold_toggled:
            if not restore:
                status.warn("缺少设置还原节点")
                return False
            status.note("本任务取消过「隐藏已售完商品」，收尾先把它勾回去还原用户设置")
            confirmed = params.get("restore_confirmed_node")
            if confirmed and not context.override_next(confirmed, finish_next):
                return False
            return bool(context.override_next(argv.node_name, [restore]))
        return bool(context.override_next(argv.node_name, finish_next))


class DailyMarketHideSoldFixMark(CustomAction):
    name = "DailyMarket.HideSoldFixMark"

    """记一笔「本任务真的点掉了『隐藏已售完商品』」。

    它紧跟在那次点击之后（Pipeline 里是 `DailyMarketHideSoldFix` 的后继），所以走到这里
    就说明取消勾选已经发生过。点击本身留在 Pipeline 的 `Click` 里——那是框架字段能表达的，
    不需要 Python。

    收工时的还原只在这个标记为真时才做（见 `DailyMarketPickAction._finish`）。
    """

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        session = session_of(_task_id(argv))
        session.hide_sold_toggled = True
        Status(context, argv.node_name).note(
            "已取消「隐藏已售完商品」（本次任务收工前会点回勾选态还原）"
        )
        return True


class DailyMarketPanelGuard(CustomAction):
    name = "DailyMarket.PanelGuard"

    """购买面板门禁：面板真的打开，且标题就是刚选中的那件商品。

    **为什么在动作侧**：挂在下一节点识别上的 `custom_recognition_param` 无法引用上一
    节点识别出的商品名——`override_pipeline` 在动作执行期间对当前帧是滞后的。而运行态里
    存着选品动作写下的商品名。

    标题只接受完整名称和已实测的异体。OCR 实测会把「门」读成「内」
    （「入门营养惊喜包」→「入内营养惊喜包」）。标题 ROI 里同时有商场上方的「剩余 N 小时」，
    所以要把 ROI 内的所有文本都取出来逐一比对，不能只看第一个结果。

    **数量条不在这里验**：数量条变绿是点了「+」之后的事，由 DailyMarketMaxVerify 负责。
    """

    TITLE_ROI = (130, 355, 460, 75)
    TITLE_ALIASES = {"入内营养惊喜包": "入门营养惊喜包", "心得兑换卷": "心得兑换券"}

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        item = session_of(_task_id(argv)).pending_item
        status = Status(context, argv.node_name)
        if not item:
            status.warn("门禁拿不到商品名，判定为异常并关掉面板")
            return False

        # 必须用**当前**画面：`cached_image` 可能是点击那一帧之前的截图，
        # 用它判断面板是否打开会永远看不到面板。
        image = context.tasker.controller.post_screencap().wait().get()
        titles = self.read_titles(context, image)
        matched = self.match_unique(titles, item)
        if not matched:
            status.warn(f"面板标题里没有刚选中的「{item}」，识别到的是：{'、'.join(titles) or '空'}")
            return False

        buy = context.run_recognition("DailyMarketBuyButton", image)
        if not buy or not buy.hit:
            status.warn("未确认购买面板的右侧按钮")
            return False

        status.note(f"面板确认：「{matched}」")
        return True

    @classmethod
    def _canonical(cls, title: str) -> str | None:
        title = title_key(title)
        return titles_by_locale().get(cls.TITLE_ALIASES.get(title, title))

    @classmethod
    def _matches(cls, title: str, item: str) -> bool:
        """避免「金酒铃」命中「金酒铃小福袋」或不同等级的营养包。"""
        return bool(item and cls._canonical(title) == item)

    @classmethod
    def match_unique(cls, titles: list[str], item: str) -> str:
        """同屏出现两种有效商品名、词表重名或内容截断时不放行。"""
        matches = {name for text in titles if (name := cls._canonical(text)) is not None}
        if not item or matches != {item}:
            return ""
        return next(text for text in titles if cls._matches(text, item))

    @classmethod
    def read_titles(cls, context: Context, image) -> list[str]:
        """先读默认模型。已识别为其他商品时不再尝试用另一模型改写结果。"""
        def read(model: str) -> list[str]:
            params = JOCR(expected=[".+"], roi=cls.TITLE_ROI, threshold=0.90, model=model)
            detail = context.run_recognition_direct("OCR", params, image)
            return [str(r.text) for r in detail.filtered_results] if detail and detail.hit else []

        titles = read("")
        if any(cls._canonical(t) is not None for t in titles):
            return titles
        # 仅接受含谚文的补读。韩语模型也能输出英文，不能借此放宽其他语言的阈值。
        return titles + [t for t in read(KOREAN_MODEL) if any("가" <= c <= "힣" for c in t)]


class DailyMarketMaxVerify(CustomAction):
    name = "DailyMarket.MaxVerify"

    """把购买数量拉到上限，并确认它真的到了上限。

    面板上写着「购买数量 N/M」。这里点「+」逐步加，每加一次重新读一遍，直到 N == M；
    读不到数量、或加到 `MAX_STEPS` 次仍不到上限，就走 `on_error` 关掉面板并跳过该商品——
    绝不按没确认过的数量下单。

    **不点「一键最大」**：实测那一下有时不生效（数量停在 1/5 不动），而「+」是逐次点击、
    每步都有新截图可验，失败也能定位到具体是哪一次没加上。
    """

    PLUS_POINT = (533, 713)
    MAX_STEPS = 12
    STEP_WAIT = 0.35

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        status = Status(context, argv.node_name)
        session = session_of(_task_id(argv))
        if not session.pending_item:
            status.warn("缺少当前选品结果，拒绝操作数量")
            return False
        catalog = catalog_of(session)
        current, cap = self._read(context, catalog.order)
        if current is None or cap is None:
            status.warn("未确认购买面板、数量或币种及合计，不买")
            return False
        if not 1 <= current <= cap:
            status.warn(f"购买数量 {current}/{cap} 不可信，不买")
            return False

        for _ in range(self.MAX_STEPS):
            if current == cap:
                break
            if not context.tasker.controller.post_click(*self.PLUS_POINT).wait().succeeded:
                return False
            time.sleep(self.STEP_WAIT)
            current, new_cap = self._read(context, catalog.order)
            if current is None or new_cap != cap or not 1 <= current <= cap:
                status.warn("加数量后数量无效或上限改变，不买")
                return False

        if current == cap:
            if catalog.order:
                catalog.order = replace(catalog.order, quantity=current)
            status.note(f"数量已到上限（{current}/{cap}）")
            return True
        status.warn(f"加了 {self.MAX_STEPS} 次仍只到 {current}/{cap}，不买")
        return False

    def _read(self, context: Context, order: Order | None) -> tuple[int | None, int | None]:
        """每次步进后重新验证面板、数量和当前合计。"""
        image = context.tasker.controller.post_screencap().wait().get()
        dialog = context.run_recognition("MarketPurchaseDialog", image)
        if not dialog or not dialog.hit:
            return None, None
        current, cap = read_quantity(context, image)
        if order and (current is None or not price_matches(context, image, order, current)):
            return None, None
        return current, cap


def confirmed_payment(context: Context, argv):
    """只返回本次订单对应的购买按钮。所有判据来自将要提交的同一帧。"""
    session = session_of(_task_id(argv))
    order = catalog_of(session).order
    if not order or order.node != argv.node_name or order.name != session.pending_item or not order.quantity:
        return None
    image = argv.image
    dialog = context.run_recognition("MarketPurchaseDialog", image)
    if not dialog or not dialog.hit:
        return None
    titles = DailyMarketPanelGuard.read_titles(context, image)
    if not DailyMarketPanelGuard.match_unique(titles, order.name):
        return None
    if read_quantity(context, image) != (order.quantity, order.quantity):
        return None
    if not price_matches(context, image, order, order.quantity):
        return None
    button = context.run_recognition("DailyMarketBuyButton", image)
    if not button or not button.hit or not button.box:
        return None
    return tuple(button.box), order


class DailyMarketRewardClose(CustomAction):
    name = "DailyMarket.RewardClose"

    """关闭「获得奖励」弹窗。

    购买面板在下单后会换成这个弹窗，关掉它才能继续买下一件。点击位置由
    `custom_action_param.close` 给出（默认屏幕底部中央）；关闭后的 `next` 由 Pipeline 决定
    ——弹窗关闭后回哪一页是调用方的事。

    **不用 `pre_wait_freezes` 在这里等**：等画面稳定是 Pipeline 节点的字段职责，
    这个动作只管点一下（见 `daily.json` 该节点的 `post_wait_freezes`）。
    """

    DEFAULT_CLOSE = (360, 1216)

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        params = load_params(argv.custom_action_param)
        point = params.get("close") or self.DEFAULT_CLOSE
        status = Status(context, argv.node_name)
        session = session_of(_task_id(argv))
        session.bought = True
        if session.catalog:
            session.catalog.order = None
        status.note("购买成功，关闭获得奖励弹窗")
        return bool(context.tasker.controller.post_click(int(point[0]), int(point[1])).wait().succeeded)


class DailyMarketMarkFailed(CustomAction):
    name = "DailyMarket.MarkFailed"

    """把当前商品标记为本轮买不成，避免下一轮又选中同一格。

    **跳过其实在选品时就生效了**：清单缓存（`market.catalog`）在挑中那一格的时候就把它标成
    「已处理」，所以下一轮不会再选它。这里再记一笔商品名，是为了让日志与运行态里能看出
    「这一件是怎么没买成的」。
    """

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        # 商品名来自选品动作写的运行态：框架的动作只拿得到自己节点的识别详情，
        # 门禁与本动作都读不到上一个节点的详情。
        session = session_of(_task_id(argv))
        if session.catalog:
            session.catalog.order = None
        item = session.pending_item
        status = Status(context, argv.node_name)
        if load_params(getattr(argv, "custom_action_param", None)).get("fatal"):
            status.warn("市集流程中断，未确认正常完成")
            return False
        if not item:
            status.warn("买不成，但取不到商品名，无法标记跳过")
            return True
        session.mark_failed(item)
        status.warn(f"「{item}」未确认成交，已跳过该格")
        return True


def _task_id(argv: CustomAction.RunArg) -> int:
    detail = getattr(argv, "task_detail", None)
    return int(getattr(detail, "task_id", 0) or 0)

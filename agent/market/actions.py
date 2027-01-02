"""市集相关 Custom 动作的实现。

框架的 `action: Custom` 只能拿到**自己这个节点**的识别详情，所以「点哪里」「点开的是哪一件」
这类跨节点的值只能经运行态（`utils.session`）传递。

| 动作 | 干什么 | 为什么只能写在 Python 里 |
| --- | --- | --- |
| `DailyMarket.PickAction` | 点开选中的商品格；或结束购买循环 | 点击位置由识别算出来（图标中心），框架的 `Click` 只能点识别框或固定坐标 |
| `DailyMarket.HideSoldFixMark` | 记一笔「本任务取消过『隐藏已售完商品』」 | 画面上「我们取消的」与「本来就没勾」完全一样，只能靠运行态区分；点击本身仍在 Pipeline |
| `DailyMarket.PanelGuard` | 购买面板门禁（标题是不是刚选中的那件、有没有「购买」按钮） | 挂在识别上的参数无法引用上一节点识别出的商品名 |
| `DailyMarket.MaxVerify` | 打工市集点最大，其他市集按订单逐次加量 | 按同一订单复核数量、币种和合计 |
| `DailyMarket.RewardClose` | 关「获得奖励」弹窗，并把本任务标成「已经买成过」 | 记录运行态 |
| `DailyMarket.MarkFailed` | 把当前商品判为「本轮买不成」 | 记录运行态 |

**名单合并（原 `Market.BuildTargets`）已删。** 它没有出现在任何 Pipeline 节点里，而同一份
逻辑现在是 `market/rules.py` 的 `rules_from_attach`——由选品识别按轮调用，规则本身还有了
「免费必买 / 打折总开关 / 金币总开关 / 逐件勾选」四层结构（用户 2026-09-20 定稿）。
"""

from __future__ import annotations

from dataclasses import replace
import time

from maa.context import Context
from maa.custom_action import CustomAction

from utils.capture import fresh_frames
from utils.params import load_params
from utils.recognition import custom_detail, matcher
from utils.session import session_of
from utils.status import Status
from .checkout import authorize_purchase
from .currency import ESSENCE, WORK
from .cycle import Phase
from .daily import catalog_of, read_attach
from .panel import confirmed_item, read_titles
from .payment import Order, price_matches, read_quantity
from .wallet import balance
from .work import offers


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

        detail = custom_detail(argv.reco_detail)
        if detail.get("check_tickets"):
            session = session_of(_task_id(argv))
            cycle = session.market_cycle
            if not cycle or cycle.phase not in (Phase.PROBE, Phase.RECEIPT, Phase.RENEW):
                return False
            node = cycle.limits.market + "RefreshOpen"
            if cycle.phase is Phase.RENEW and session.catalog and session.catalog.swipes:
                node = cycle.limits.market + "RefreshTop"
            return bool(context.override_next(argv.node_name, [node]))
        if detail.get("done") or detail.get("failed"):
            return self._finish(context, argv, detail, status)

        for route in ("scroll", "unhide"):
            if detail.get(route):
                node = params.get(route + "_node")
                return bool(node and context.override_next(argv.node_name, [node]))
        session = session_of(_task_id(argv))
        catalog = catalog_of(session)
        catalog.order = None
        node = context.get_node_data(argv.node_name) or {}
        try:
            buy_node, order = authorize_purchase(
                argv.node_name, detail, params, read_attach(context, node, session), session.market_cycle,
            )
        except ValueError as exc:
            status.warn(f"{exc}，拒绝打开面板")
            return False

        # 上一次选品可能改道滑动。恢复共用入口，且只开放本单唯一的提交动作。
        panel, quantity = params.get("panel_node"), params.get("quantity_node")
        if not panel or not quantity or not context.override_next(argv.node_name, [panel]):
            return False
        if not context.override_next(quantity, [buy_node]):
            return False
        catalog.order = order

        point = detail.get("click")
        if not (isinstance(point, (list, tuple)) and len(point) == 2):
            x, y, w, h = argv.box
            point = (x + w // 2, y + h // 2)
        session.pending_item = str(detail.get("item") or "")
        session.pending_slot = (int(detail.get("screen") or 0), int(detail.get("index") or 0))
        status.note(
            f"点开商品格「{detail.get('item', '?')}」@ ({int(point[0])}, {int(point[1])})"
        )
        # 后继 PanelReady 等待真实面板，PanelVerify 在新帧核对标题和按钮。
        return bool(context.tasker.controller.post_click(int(point[0]), int(point[1])).wait().succeeded)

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
        if not detail.get("failed"):
            status.result(f"市集选购结束，{detail.get('reason') or '没有可买的目标'}")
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

    数量及对应合计由 DailyMarketMaxVerify 复核。
    """

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        session = session_of(_task_id(argv))
        item = session.pending_item
        status = Status(context, argv.node_name)
        if not item:
            status.warn("门禁拿不到商品名，判定为异常并关掉面板")
            return False

        # 必须用**当前**画面：`cached_image` 可能是点击那一帧之前的截图，
        # 用它判断面板是否打开会永远看不到面板。
        for image in fresh_frames(context):
            titles = read_titles(context, image)
            matched = confirmed_item(image, titles, item, catalog_of(session).order)
            if not matched:
                if not titles:
                    continue
                status.warn(f"面板标题里没有刚选中的「{item}」，识别到的是：{'、'.join(titles)}")
                return False
            buy = context.run_recognition("DailyMarketBuyButton", image)
            if buy and buy.hit:
                status.note(f"面板确认：「{matched}」")
                return True
        status.warn("未在同一帧确认商品和购买按钮")
        return False

class DailyMarketMaxVerify(CustomAction):
    """打工市集用游戏最大键。每日和精华市集按订单允许的数量逐次加量。"""

    name = "DailyMarket.MaxVerify"

    PLUS_POINT = (533, 713)
    MAX_STEPS = 12
    STEP_WAIT = 0.12
    STEP_READS = 6

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        status = Status(context, argv.node_name)
        session = session_of(_task_id(argv))
        if not session.pending_item:
            status.warn("缺少当前选品结果，拒绝操作数量")
            return False
        catalog = catalog_of(session)
        order = catalog.order
        if order and (order.currency == WORK or order.node == "WorkMarketBuyClick"):
            if (order.currency != WORK or order.node != "WorkMarketBuyClick" or order.name != session.pending_item
                    or (order.name, order.unit_price) not in offers()):
                status.warn("打工订单与选品不一致，拒绝操作数量")
                return False
            count = self._work_max(context, order)
            if count is None:
                status.warn("未确认打工商品最大数量、贴纸币种或合计，取消本格")
                return False
            catalog.order = replace(order, quantity=count, panel_limit=count)
            status.note(f"已确认打工商品最大数量 {count} 份，合计 {count * order.unit_price:,} 贴纸")
            return True

        current, cap = self._read(context, order)
        if current is None or cap is None:
            status.warn("未确认购买面板、数量或币种及合计，不买")
            return False
        if not 1 <= current <= cap:
            status.warn(f"购买数量 {current}/{cap} 不可信，不买")
            return False

        goal = order.allowed_count(cap) if order else cap
        if current > goal:
            status.warn("面板购买数量已超出可用余额")
            return False
        for _ in range(self.MAX_STEPS):
            if current == goal:
                break
            if not context.tasker.controller.post_click(*self.PLUS_POINT).wait().succeeded:
                return False
            if not self._advanced(context, catalog.order, current, cap):
                status.warn("未确认数量恰好增加一件或上限已改变，停止加量和购买")
                return False
            current += 1

        if current == goal:
            if catalog.order:
                catalog.order = replace(catalog.order, quantity=current, panel_limit=cap)
            status.note(f"已确认购买数量（{current}/{cap}）")
            return True
        status.warn(f"加了 {self.MAX_STEPS} 次仍只到 {current}/{cap}，不买")
        return False

    def _work_max(self, context: Context, order: Order) -> int | None:
        """点一次最右侧的最大键。数量以该格面板为准，旧画面只等不补点。"""
        controller = context.tasker.controller
        image = next(fresh_frames(context), None)
        if image is None:
            return None
        current, cap = self._read(context, order, image)
        if current is None or cap is None:
            return None
        if current == cap:
            disabled = context.run_recognition("NavQuantity", image)
            return cap if disabled and disabled.hit else None
        active = context.run_recognition("MarketQuantityActive", image)
        if not active or not active.hit or not active.box:
            return None
        # 模板框包含「+」和「最大」，右侧正方形按钮的中心随识别框定位。
        x, y, w, h = active.box
        if not controller.post_click(x + w - h // 2, y + h // 2).wait().succeeded:
            return None
        for _ in range(self.STEP_READS):
            time.sleep(self.STEP_WAIT)
            image = next(fresh_frames(context), None)
            if image is None:
                return None
            disabled = context.run_recognition("NavQuantity", image)
            if disabled and disabled.hit and self._read(context, order, image) == (cap, cap):
                return cap
        return None

    def _advanced(self, context: Context, order: Order | None, before: int, cap: int) -> bool:
        """一次加号只对应一次增量。旧值可以短暂残留，回退、跳数或换价立即停止。"""
        changed = False
        for _ in range(self.STEP_READS):
            time.sleep(self.STEP_WAIT)
            value, limit = self._read(context, order)
            if limit != cap or value not in (before, before + 1):
                return False
            if changed:
                return value == before + 1
            changed = value == before + 1
        return False

    def _read(self, context: Context, order: Order | None, image=None) -> tuple[int | None, int | None]:
        """每次步进后重新验证面板、数量和当前合计。"""
        frames = fresh_frames(context) if image is None else (image,)
        for frame in frames:
            dialog = context.run_recognition("MarketPurchaseDialog", frame)
            if not dialog or not dialog.hit:
                return None, None
            current, cap = read_quantity(context, frame)
            if current is None or cap is None:
                continue
            if order and not price_matches(context, frame, order, current):
                return None, None
            return current, cap
        return None, None


def confirmed_payment(context: Context, argv):
    """只返回本次订单对应的购买按钮。所有判据来自将要提交的同一帧。"""
    session = session_of(_task_id(argv))
    order = catalog_of(session).order
    if not order or order.node != argv.node_name or order.name != session.pending_item or not order.quantity:
        return None
    image = argv.image
    hit = matcher(context, image)
    if not hit("MarketPurchaseDialog"):
        return None
    titles = read_titles(context, image)
    if not confirmed_item(image, titles, order.name, order):
        return None
    cap = order.panel_limit or order.quantity
    if read_quantity(context, image) != (order.quantity, cap) or order.allowed_count(cap) != order.quantity:
        return None
    if order.currency == ESSENCE and order.balance is None:
        return None
    if order.balance is not None and balance(image, order.currency) != order.balance:
        return None
    cycle = session.market_cycle
    if cycle and (cycle.phase is not Phase.SHOP or (
            order.currency == cycle.limits.currency and
            (order.balance != cycle.money or order.reserve != cycle.limits.money))):
        return None
    if not price_matches(context, image, order, order.quantity):
        return None
    button = hit("DailyMarketBuyButton")
    if not button or not button.box:
        return None
    return tuple(button.box), order


class DailyMarketRewardClose(CustomAction):
    name = "DailyMarket.RewardClose"

    """关闭「获得奖励」弹窗。

    购买面板在下单后会换成这个弹窗，关掉它才能继续买下一件。点击位置由
    `custom_action_param.close` 给出（默认屏幕底部中央）；关闭后的 `next` 由 Pipeline 决定
    ——弹窗关闭后回哪一页是调用方的事。

    **不用 `pre_wait_freezes` 在这里等**：等画面稳定是 Pipeline 节点的字段职责，
    这个动作只管点一下（见 `common.json` 该节点的 `post_wait_freezes`）。
    """

    DEFAULT_CLOSE = (360, 1216)

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        params = load_params(argv.custom_action_param)
        point = params.get("close") or self.DEFAULT_CLOSE
        status = Status(context, argv.node_name)
        session = session_of(_task_id(argv))
        session.bought = True
        if session.catalog:
            if session.market_cycle and session.catalog.order:
                session.market_cycle.charged(session.catalog.order)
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

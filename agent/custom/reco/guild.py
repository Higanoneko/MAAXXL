"""公会的同帧数字判断。点击、返回和领奖均由 Pipeline 控制。"""

from maa.custom_recognition import CustomRecognition

from guild.vision import PLUS, consistent, enabled, inventory, personal, start
from guild.wishes import ZERO, Wishes, list_end_visible, members, stock_counts
from utils.recognition import matcher, text_reader
from utils.session import session_of
from utils.status import Status


class GuildView(CustomRecognition):
    name = "Guild.View"

    def analyze(self, context, argv):
        session = session_of(argv.task_detail.task_id)
        try:
            read = text_reader(context, argv.image, 0.9)
            if argv.node_name.startswith("GuildGift"):
                if session.wishes is None:
                    session.wishes = Wishes()
                box = self.gift(session.wishes, argv, read, matcher(context, argv.image), Status(context, argv.node_name))
            else:
                box = self.check(session, argv.node_name, argv.image, read)
            if box:
                return self.AnalyzeResult(box=list(box), detail={"step": argv.node_name})
        except Exception as exc:
            Status(context, argv.node_name).warn(f"无法核对公会面板 {exc}")
        return None

    @staticmethod
    def gift(state, argv, read, hit, status):
        step = argv.node_name.removeprefix("GuildGift")
        if step in ("Pick", "Scroll", "Done"):
            found = hit("GuildGiftStars")
            cards = members(argv.image, (r.box for r in found.filtered_results)) if found else ()
            end = step == "Done" and list_end_visible(
                argv.image, cards, own=not cards and hit("GuildOwnCard") is not None)
            stock = stock_counts(argv.image, read)
            result = state.list_step(step, stock, cards, end)
            if result and step == "Done":
                status.note("许愿星已用完" if stock == ZERO else "已核对会员名单，没有可继续赠送的对象")
            return result
        if step in ("Received", "Skipped"):
            stock = stock_counts(argv.image, read)
            plan = state.expected
            result = state.returned(stock, step == "Received")
            if result:
                if step == "Received":
                    status.note(f"已核对蓝、粉、金许愿星扣减 {plan.pending}，剩余 {stock}")
                else:
                    status.note("该会员没有可补的星色或额度，已取消并继续查找")
            return result
        return state.panel_step(step, argv.image, read)

    @staticmethod
    def check(session, name, image, read):
        # 非点击判据只返回命中，实际点击框由 And 引用同一帧的按钮。
        hit = (0, 0, 1, 1)
        if name in ("GuildWishComplete", "GuildWishBlank"):
            expected = "ready" if name == "GuildWishComplete" else "new"
            return hit if personal(read) == expected else None

        source = "Pool" if name.startswith("GuildPool") else "Escape"
        step = name.removeprefix("Guild" + source)
        plan = session.donation
        if not plan or plan.source != source:
            if step != "Pick":
                return None
            plan = start(source, image, read)
            if not plan:
                return None
            session.donation = plan
        elif step == "Received":
            # 许愿池可读回余额。密室回到准备页后只显示全公会的总数，不能作为个人回执。
            if source != "Pool" or not plan.ready:
                return None
            expected = tuple(n - used for n, used in zip(plan.stock, plan.quantities, strict=True))
            return hit if inventory(read) == expected else None
        elif step == "Depleted":
            return hit if not plan.order else None
        elif step == "Ready":
            return hit if plan.ready and consistent(plan, image, read) else None
        elif step != "Pick" or plan.ready or not consistent(plan, image, read):
            return None

        index = plan.next_color
        if index is None or not enabled(image, PLUS[index]):
            return None
        # 未观察到个人计数 +1 和对应颜色的滑条变化时，下一次识别不会再次点加号。
        session.donation = plan.advance()
        return PLUS[index]

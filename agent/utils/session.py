"""一次任务内的运行态。

只存「跨几次识别才会用到、又没有必要时时刻刻写回节点配置」的东西：哪些商品这一轮买不成、
当前的目标名单、刚选中/点开的是哪一件。任务结束即失效——语义上等价于「本次运行」的局部
变量，因此不放进 `attach`，也不落盘。

同一 `task_id` 内有效：框架的动作/识别只能看到**自己节点**的识别详情，跨节点传值只能
走这里。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

# 类型仅供静态检查。运行时由各业务自己创建状态，避免 utils 反向加载业务模块和框架。
if TYPE_CHECKING:
    from numpy import ndarray

    from battle.expedition import Expedition
    from battle.prompt import PromptHistory
    from battle.story import Label, Search
    from battle.sweep import Selection
    from finish.emulator import Target
    from guild.donation import Donation
    from guild.escape import Explore
    from guild.wishes import Wishes
    from market.catalog import Catalog
    from market.cycle import Cycle
    from market.event import Shopping
    from rooms.plan import Plan
    from rooms.screen import RoomView
    from work.dispatch import Dispatch


@dataclass
class Session:
    """一次任务（一次 task_id）内的选择状态。"""

    # 当前候选列表从取图到识别结束的平均耗时。只用于安排等待，不缓存识别结果。
    poll_start: tuple[int, float] | None = None
    poll_ms: int = 0
    # 只保留此次主页稳定等待的节点号。交接只带上个任务和节点号，不传画面或业务决定。
    stable_home: int | None = None
    previous_home: tuple[int, int, float] | None = None
    queue_entry: str = ""
    page_successor: tuple[int, str, str] | None = None
    previous_page: tuple[str, float] | None = None
    # 面板打开但没买成的商品：同一任务内不再选它，避免「选了买不成，再选同一件」的死循环。
    failed: set[str] = field(default_factory=set)
    # 是否已经买成过至少一件（日志与出口提示用）。
    bought: bool = False
    # 是否已经查过「有没有残留的购买面板」。面板要么在任务开始时就在，要么是本任务自己开的
    # （正常流程，会自己关），因此整个任务只查一次。
    panel_checked: bool = False
    # 本次任务当前的可买名单（打折商品 + 金币商品），日志用。
    targets: list[str] = field(default_factory=list)
    # 本次任务使用的数据载体节点名（`attach` 里填了 `carrier` 时记下来，供后续读取用）。
    carrier: str = ""
    # 刚点开的商品名。购买面板门禁要拿它比对面板标题，而框架的动作只能看到自己节点的
    # 识别详情，因此由选品动作写进来、门禁动作读出去。
    pending_item: str = ""
    # 刚点开的商品在清单里的编号（「第 N 屏 #M」），日志与跳过标记用。
    pending_slot: tuple[int, int] = (0, 0)
    catalog: Catalog | None = None
    # 仅由连续刷市集入口创建。一次性购物和其它队列不得继承上一轮的刷新许可。
    market_cycle: Cycle | None = None
    # 仅活动市集使用。两币种、跨屏货架和待核对的订单不跨任务共享。
    event_market: Shopping | None = None
    # 「隐藏已售完商品」这个勾选**是不是本任务取消的**。收尾要把它还原，而画面上
    # 「我们取消的」和「用户本来就没勾」长得一模一样，只能靠这里记一笔。
    hide_sold_toggled: bool = False
    # 仅在单次打工任务内保存翻页、编队与待确认的提交状态。
    dispatch: Dispatch | None = None
    # 只在当前公会捐赠面板保存分配计划和待确认的数量。
    donation: Donation | None = None
    # 会员赠送独立于顶部公会卡。只在同一次任务中保留翻页和待核对的扣减。
    wishes: Wishes | None = None
    # 密室预算、选格和待确认回执不与日常公会任务共享。
    explore: Explore | None = None
    bell_banners: list[ndarray] = field(default_factory=list)
    # 月卡页连续两帧一致才确认商务护照。仅本次任务使用。
    work_business: bool | None = None
    work_probe: bool | None = None
    # 指定主线的翻页足迹和当前帧数字只在这一次选关中有效。
    story_search: Search | None = None
    # 推图只比较已验证的剧情概要。换任务后不得沿用旧的重复次数。
    story_prompt: PromptHistory | None = None
    story_ink: ndarray | None = None
    story_labels: tuple[Label, ...] = ()
    story_probe: tuple[Label, ...] = ()
    expedition: Expedition | None = None
    # 培欲室配置、已实查的加速舱和当前帧的识别结果，不跨任务保存。
    rooms: Plan | None = None
    room_view: RoomView | None = None
    # 只在素材任务第一次出击或打开速通前记录，跨场必须逐次减少。
    material_tickets: int | None = None
    # 只保留当次速通面板的计划。确认前复读同一窗口，跨批按实际提交的场数计算。
    sweep: Selection | None = None
    sweep_extra: int = 0
    sweep_unread: bool = False
    sweep_retries: int = 0
    # 队尾两次核对使用同一个连接和 PID，任务结束即丢弃。
    emulator: Target | None = None

    def mark_failed(self, item: str) -> None:
        self.failed.add(item)

    def is_failed(self, item: str) -> bool:
        return item in self.failed


_SESSIONS: dict[int, Session] = {}


def session_of(task_id: int) -> Session:
    key = int(task_id)
    if key not in _SESSIONS:
        _SESSIONS[key] = Session()
    return _SESSIONS[key]


def finish_session(task_id: int) -> Session | None:
    """完成、失败或取消后释放当轮的帧、表格和业务标记，不碰其他任务。"""
    return _SESSIONS.pop(int(task_id), None)

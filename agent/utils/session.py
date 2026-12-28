"""一次任务内的运行态。

只存「跨几次识别才会用到、又没有必要时时刻刻写回节点配置」的东西：哪些商品这一轮买不成、
当前的目标名单、刚选中/点开的是哪一件。任务结束即失效——语义上等价于「本次运行」的局部
变量，因此不放进 `attach`，也不落盘。

同一 `task_id` 内有效：框架的动作/识别只能看到**自己节点**的识别详情，跨节点传值只能
走这里。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Session:
    """一次任务（一次 task_id）内的选择状态。"""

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
    # 市集任务的商品清单缓存（`market.catalog.Catalog`）。类型写成 `Any` 是刻意的：
    # 运行态容器只负责「按 task_id 存一个对象」，不该认识市集模块的类型——否则
    # `utils` 会反过来依赖 `market`，把基础设施和业务绑在一起。
    catalog: Any = None
    # 「隐藏已售完商品」这个勾选**是不是本任务取消的**。收尾要把它还原，而画面上
    # 「我们取消的」和「用户本来就没勾」长得一模一样，只能靠这里记一笔。
    hide_sold_toggled: bool = False
    # 仅在单次打工任务内保存翻页、编队与待确认的提交状态。
    dispatch: Any = None
    # 指定主线的翻页足迹和当前帧数字只在这一次选关中有效。
    story_search: Any = None
    # 推图只比较已验证的剧情概要。换任务后不得沿用旧的重复次数。
    story_prompt: Any = None
    story_ink: Any = None
    story_labels: tuple = ()
    story_probe: tuple = ()
    expedition: Any = None
    # 培欲室配置、已实查的加速舱和当前帧的识别结果，不跨任务保存。
    rooms: Any = None
    room_view: Any = None
    # 只在素材任务第一次出击或打开速通前记录，跨场必须逐次减少。
    material_tickets: int | None = None
    # 只保留当次速通面板的计划。确认前复读同一窗口，跨批按实际提交的场数计算。
    sweep: Any = None
    sweep_extra: int = 0
    # 推关补给确认时的预期值。只有核实实际余额后才能恢复原出击节点。
    refill: Any = None
    # 队尾两次核对使用同一个连接和 PID，任务结束即丢弃。
    emulator: Any = None
    # 每日与每周分别从首屏校验。只读扫描完毕后释放本轮内容。
    survey: Any = None
    quest_page: Any = None
    quest_day: str = ""
    quest_activity: Any = None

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


def finish_session(task_id: int) -> None:
    """完成、失败或取消后释放当轮的帧、表格和业务标记，不碰其他任务。"""
    _SESSIONS.pop(int(task_id), None)

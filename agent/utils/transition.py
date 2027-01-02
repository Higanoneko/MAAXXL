"""跨帧超时时找出原来的候选列表。只生成本次等待的覆盖，不接触控制器。"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Callable


# 仅允许无消耗、可再次定位且以命中框中心为目标的点击。加号只打开兑换窗口。
# 不得加入开局、兑换确认、速通确认、出击、领奖、派遣、切换开关及购买动作。
REENTER = frozenset({
    "TapToStart", "PassMallOpen", "PassTab",
    "SessionPlanSetup", "SessionPlanBack", "SessionPlanRoster", "SessionRosterOpen",
    "SessionRosterBack", "SessionRosterEnd", "SessionReturnRooms",
    "SessionOpen", "SessionDailyFirst", "SessionDailySecond",
    "SessionDailyExchange", "SessionXPExchange", "SessionRound1", "SessionRound2", "SessionRound3",
    "SessionBackToList", "SessionLeave", "WorkAutoOpen", "QuestOpenRegular", "CheckMail",
    "IntoGacha", "IntoSausageEnergy", "GuildOpenLobby", "GuildOpenQuests", "QuestEventGo",
    "QuestEventMenu", "QuestEventTicket", "NavGoHome", "NavReturn", "SweepOpen", "EventFarmSweepOpen",
    "StoryFarmEnter", "StoryFarmMenu", "StoryNormalSweepOpen", "StoryHardSweepOpen",
    "GuildOpenWish", "GuildOpenPool", "GuildOpenEscape", "GuildOpenContribution", "BattleChallengeFromHome",
    # 剧情刚淡入时 SKIP 可见但可能不响应。只重开确认框，不能复按确认或下一关。
    "SkipStory", "SkipEventStory", "StoryBattleSkip",
})
CARD_ROUNDS = frozenset({"SessionRound1", "SessionRound2", "SessionRound3"})
RETRIES = ("FlowRetryFirst", "FlowRetrySecond")
RECLICKS = ("FlowReenterFirst", "FlowReenterSecond")
FAILURE = "FlowTransitionFailed"
INTERNAL = {*RETRIES, *RECLICKS, FAILURE}


def poll_timeout(base_ms: int, poll_ms: int) -> int:
    """慢截图或识别时尽量留出三帧，两帧一致前允许一帧过渡。"""
    return max(base_ms, min(15000, poll_ms * 3))


@dataclass(frozen=True)
class Transition:
    source: str
    candidates: tuple[str, ...]
    reenter: str | None = None


def _edge(edge: str | dict) -> str:
    """Maa 返回 NodeAttr。保留 JumpBack、Anchor 和原顺序，避免退回未应用 PI 的文件值。"""
    if isinstance(edge, str):
        return edge
    return ("[JumpBack]" if edge.get("jump_back") else "") + ("[Anchor]" if edge.get("anchor") else "") + edge["name"]


def safe_click(name: str, node: dict) -> bool:
    action = node.get("action", {})
    param = action.get("param", {})
    recognition = node.get("recognition", {})
    # 打工必须由 Work.View 重新核对原窗口、目标行和可派状态，不能用旧坐标重开。
    if name == "DispatchOpenRow":
        allowed = (recognition.get("type") == "Custom"
                   and recognition.get("param", {}).get("custom_recognition") == "Work.View")
    else:
        allowed = name in REENTER and recognition.get("type") == "And"
    return (
        allowed and node.get("enabled", True) and not node.get("inverse", False)
        and action.get("type") == "Click" and param.get("target", True) is True
        and param.get("target_method") == "Center" and not any(param.get("target_offset", ()))
        and node.get("repeat", 1) == 1
    )


def locate(entry: str, history, read: Callable[[str], dict]) -> Transition:
    """还原发生识别超时的等待点。空名是失败的识别轮，空 next 的子任务须回到 JumpBack 调用方。"""
    lookup = lru_cache(maxsize=None)(read)
    records = [n for n in history if n.name and n.name not in INTERNAL]
    if not records:
        # 入口本身未命中，尚无动作发生。仅重新识别原入口。
        if entry in INTERNAL or lookup(entry) is None:
            raise ValueError("入口无效")
        return Transition(entry, (entry,))
    last = records[-1]
    current = lookup(last.name)
    if current is None:
        raise ValueError("缺少当前节点")
    if not last.completed:
        # Custom 失败可能代表业务否决，不能当作页面转场，也不能执行其成功路径。
        if current.get("action", {}).get("type") != "Click":
            raise ValueError("非点击动作未完成")
    origin = last.name
    if not current.get("next"):
        # 只遇到末端子任务时回溯栈。通用导航中存在多层 JumpBack。
        stack: list[str] = []
        active = ""
        for record in records:
            if active:
                for edge in lookup(active).get("next", ()):
                    if _edge(edge) == "[JumpBack]" + record.name:
                        stack.append(active)
                        break
            active = record.name
            if not lookup(active).get("next"):
                active = stack.pop() if stack else ""
        if not active:
            raise ValueError("无法确认回跳来源")
        origin = active
    choices = tuple(map(_edge, lookup(origin)["next"]))
    if not choices or any(key.removeprefix("[JumpBack]") in INTERNAL for key in choices):
        raise ValueError("不可重入的候选列表")
    return Transition(origin, choices, last.name if safe_click(last.name, current) else None)


def recovery_patch(transition: Transition, index: int, read: Callable[[str], dict], *, poll_ms: int = 0) -> dict:
    """同帧先检查业务后继。只有原页面仍命中时才允许重按白名单控件。"""
    retry, click = RETRIES[index], RECLICKS[index]
    choices = list(transition.candidates)
    patch = {retry: {"next": choices.copy()}}
    base = (4500, 6500)[index]
    if poll_ms:
        # 当前任务上一次恢复可能遇到慢帧。恢复后按本轮耗时重新计算。
        configured = (read(retry) or {}).get("timeout", base)
        patch[retry]["timeout"] = poll_timeout(min(configured, base), poll_ms)
    if transition.reenter:
        original = read(transition.reenter)
        if not original or not safe_click(transition.reenter, original):
            raise ValueError("原控件已不可安全复按")
        # 同一次任务可发生多次互不相关的超时。显式替换上次的锚点、稳定等待与时限。
        # 选牌原本就已等待一整段动画。复按成功后也留足下一段动画的时间。
        timeout = min(base, max(1, original.get("timeout", 6500)))
        if transition.reenter in CARD_ROUNDS:
            timeout = min(55000, max(1, original.get("timeout", 55000)))
        patch[click] = {
            "enabled": True,
            "recognition": {"type": "And", "param": {"all_of": [transition.reenter], "box_index": 0}},
            "anchor": original.get("anchor", {}),
            "pre_wait_freezes": original.get("pre_wait_freezes", 0),
            "post_wait_freezes": original.get("post_wait_freezes", 0),
            "timeout": poll_timeout(timeout, poll_ms),
            "next": choices,
        }
        patch[retry]["next"].append(click)
    return patch

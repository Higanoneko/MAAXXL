"""单次回放的耗时。只记录顶层节点间隔，不把嵌套识别、等待或截图耗时重复相加。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from time import monotonic_ns


@dataclass(frozen=True)
class Interval:
    node_id: int
    source: str
    elapsed_ns: int
    result: str


@dataclass
class NodeTimes:
    """PipelineNode.Starting 报告的是上个节点。结束后按 node_id 找到本轮选中的节点。"""

    active: dict[int, tuple[str, int]] = field(default_factory=dict)
    records: list[Interval] = field(default_factory=list)
    dialog_checks: Counter = field(default_factory=Counter)
    nested_dialogs: int = 0
    nested_after_guard: Counter = field(default_factory=Counter)
    _guarded: dict[int, tuple[int, str]] = field(default_factory=dict)

    def recognition(self, detail):
        """只关联本次识别列表和发起嵌套检查的识别号，不记录图像或复用识别结果。"""
        parent = detail.parent or {}
        if parent.get("kind") != "list":
            return
        key = detail.task_id, parent["id"]
        self._guarded.pop(detail.task_id, None)
        if detail.name == "GemDialog":
            self.dialog_checks[key] += 1
        elif key in self.dialog_checks:
            self._guarded[detail.task_id] = detail.reco_id, detail.name

    def nested(self, detail):
        self.nested_dialogs += 1
        caller = getattr(detail, "task_parent", None) or {}
        prior = self._guarded.get(detail.parent_task_id)
        if prior and caller.get("kind") == "recognition" and caller.get("id") == prior[0]:
            self.nested_after_guard[prior[1]] += 1

    def gem_summary(self):
        return {"pipeline": sum(self.dialog_checks.values()), "nested": self.nested_dialogs,
                "repeated_in_list": sum(n - 1 for n in self.dialog_checks.values()),
                "nested_after_guard": dict(self.nested_after_guard)}

    def start(self, node_id, source):
        self.active[node_id] = source, monotonic_ns()

    def end(self, node_id, result):
        started = self.active.pop(node_id, None)
        if started:
            source, at = started
            self.records.append(Interval(node_id, source, monotonic_ns() - at, result))

    def report(self, nodes, waits, status, *, battle=False, starts=(), stops=()):
        hits = {node.node_id: node.name for node in nodes if node.name and getattr(node, "node_id", None)}
        intervals = []
        phases = Counter()
        fighting = False
        last = None
        for interval in self.records:
            selected = hits.get(interval.node_id, "")
            name = selected or interval.source
            if battle:
                phase = battle_phase(name, fighting, starts, stops)
                if selected in starts and interval.result == "completed":
                    fighting = True
                elif selected and (reached_result(selected) or selected in stops or phase == "recovery"):
                    fighting = False
            else:
                phase = task_phase(name)
            phases[phase] += interval.elapsed_ns
            if selected and interval.result == "completed":
                last = selected
            intervals.append(dict(source=interval.source, node=selected, phase=phase, result=interval.result,
                                  ms=round(interval.elapsed_ns / 1_000_000, 1)))
        counts = Counter()
        durations = Counter()
        for row in waits:
            key = row["node"], row["phase"]
            counts[key] += 1
            durations[key] += row["elapsed_ms"] or 0
        return {
            "status": status, "last_completed": last, "interval_count": len(intervals),
            "node_time_ms": round(sum(phases.values()) / 1_000_000, 1),
            "phases_ms": {key: round(value / 1_000_000, 1) for key, value in phases.items()},
            "slowest": sorted(intervals, key=lambda i: -i["ms"])[:3],
            "unfinished": [name for name, _ in self.active.values()],
            "wait_ms": sum(durations.values()),
            "failed_waits": sum(not w["ok"] for w in waits),
            "repeated_waits": [dict(node=key[0], phase=key[1], count=counts[key], ms=value)
                               for key, value in durations.most_common() if counts[key] > 1],
            "gem_checks": self.gem_summary(),
        }


NAVIGATION = ("Nav", "CheckHomepage", "TaskStartHome", "AtHomepage", "QueueHome", "BackToHomepage",
              "PressBackToHomepage", "QueuePage", "WorkshopReturn", "WorkshopListBack", "WorkshopPrepareBack", "WorkshopMenuReady", "Main")

# 只影响离线报告。先列出同一功能内的细分阶段，未知节点仍纳入总时长。
TASK_PHASES = (
    ("recovery", ("Flow", "NavSsl", "GemDialog", "StartupSsl", "StartupTimedOut", "Proxy", "StartupProxy")),
    ("navigation", NAVIGATION),
    ("login_event", ("EventLogin", "RewardPopupClose_Event")),
    ("login_daily", ("DailyLogin", "RewardPopupClose_Daily", "StartupResumeDaily")),
    ("recommendation", ("Recommendation", "StartupRecommendation")),
    ("login", ("Startup", "TapToStart", "RegionLogin")),
    ("finish", ("End",)),
    ("mail", ("ExpandMenu_Mail", "CheckMail", "GetMail", "Mail")),
    ("energy_result", ("SausageResult", "SausageReward")),
    ("energy", ("IntoSausage", "Sausage", "ClickGetEnergy", "RollSausage")),
    ("gacha_animation", ("GachaReveal", "CloseGachaResult", "GachaDrawConfirmed")),
    ("gacha", ("IntoGacha", "Gacha", "ClickFreeGacha")),
    ("passport", ("Pass", "MonthPass")),
    ("chests", ("QuestDailyChest", "QuestWeeklyChest", "QuestEnergy")),
    ("quests", ("Quest",)),
    ("guild_pool", ("GuildPool", "GuildOpenPool", "GuildDonation")),
    ("guild_escape", ("GuildEscape", "GuildEnterEscape", "GuildLeaveEscape")),
    ("guild", ("Guild",)),
    ("market_refresh", ("MarketRefresh", "DailyMarketRefresh", "EssenceMarketRefresh")),
    ("market_payment", ("MarketPanel", "MarketMax", "MarketReward", "MarketCancel",
                        "EventMarketMax", "EventMarketPay", "DailyMarketBuy", "WorkMarketBuy", "EssenceMarketBuy")),
    ("market_shelf", ("DailyMarket", "EssenceMarket", "EssenceConversion", "WorkMarket", "EventMarket")),
    ("work_quota", ("WorkQuota",)),
    ("work_picker", ("DispatchPick",)),
    ("work_detail", ("DispatchOpenRow", "DispatchLeaveTeam", "DispatchEmpty")),
    ("work_submit", ("DispatchForm", "DispatchFilled", "DispatchSubmit", "WorkAutoSent", "WorkAutoConfirm")),
    ("work_list", ("Work", "Dispatch")),
    ("room_plan", ("SessionPlan",)),
    ("room_play", ("SessionRound", "SessionDailyPlay", "SessionXPPlay", "SessionCloseGame", "SessionAccelerate")),
    ("room", ("Session",)),
    ("receipt", ("RewardPopup",)),
)


def task_phase(name):
    return next((phase for phase, prefixes in TASK_PHASES if name.startswith(prefixes)), "pipeline")


def reached_result(name):
    return name.startswith("CheckBattleFinish_") or name.endswith(("Result", "ThreeStars", "TrialStars"))


def battle_phase(name, fighting, starts, stops):
    """出击后到首次识别结算的耗时含战斗、加载和结果页等待，不推断游戏内时钟。"""
    if name.startswith(("Flow", "NavSsl", "GemDialog", "BattleRefill")):
        return "recovery"
    if name in starts:
        return "launch"
    if name.startswith(("SkipStory", "SkipEventStory", "StoryBattle", "StoryMainPrompt", "StoryEventPrompt")):
        return "story"
    if fighting:
        return "battle_to_result"
    if name in stops or reached_result(name) or name.startswith((
        "BattleResult", "SweepResult", "SweepReward", "ExpeditionRewards",
        "ExpeditionChest", "ExpeditionAnyGlow", "ExpeditionBoxes", "ExpeditionSettled",
        "MaterialSweepComplete", "EventFarmComplete", "StoryReward", "RewardPopup", "EventFarmStars",
    )):
        return "result"
    if name.startswith(("NextLevel_", "FarmReserve", "FarmSelected", "BattleTrialClimbNext", "ExpeditionNext",
                        "TowerClimbNext", "SwipeToFind", "IntoLatestEventBattleLevel")):
        return "next_stage"
    if name.startswith(("Sweep", "Batch", "MaterialSweep", "FarmLastPass", "FarmMaterial")):
        return "sweep"
    if name.startswith(NAVIGATION):
        return "navigation"
    return "preparation"

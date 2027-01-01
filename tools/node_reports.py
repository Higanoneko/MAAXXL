"""把 MaaFramework 的节点记录整理成业务结果，供 CLI 和离线回放共用。"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

if __package__:
    from .paths import ROOT
else:
    from paths import ROOT

if TYPE_CHECKING:
    from maa.define import NodeDetail
    from maa.resource import Resource


# 仅统计每次出击后负责首次确认三星的节点，收尾复核不再次计数。
BATTLE_ENTRIES = {
    "CheckIsBattle_Auto_Main_Story", "CheckIsBattle_Auto_Event_Story",
    "StoryFarm", "StoryFarmNormal", "StoryFarmHard", "StoryNormalReady", "StoryHardReady",
    "BattleSingle", "CheckIfAtBattleLevel_Auto_Battle_Only", "CheckHomepage_Auto_Main_Story",
    "CheckHomepage_Auto_Event_Story", "CheckHomepage_Daily_Event_Battle",
    "BattleWorkshopPreview", "BattleWorkshopReady", "BattleGymPreview", "BattleGymReady",
    "BattleTrial", "BattleTrialReady", "SweepFarmSelected",
    "BattleInspectResult", "BattleSingleResult", "BattleTrialResult", "BattleTrialClimb",
    "TowerTeams", "TowerResult", "BattleExpedition", "ExpeditionReady", "ExpeditionResult",
}
BATTLE_STARTS = {
    "EventFarmFight": "EventFarmStars",
    "StoryNormalStart": "StoryFarmThreeStars",
    "StoryHardStart": "StoryFarmThreeStars",
    "BattleSingleStart": "BattleSingleFinish",
    "BattleWorkshopStart": "BattleMaterialThreeStars",
    "BattleGymStart": "BattleMaterialThreeStars",
    "BattleTrialClimbStart": "BattleTrialStars",
    "TowerClimbStart": "TowerThreeStars",
    "ExpeditionStart": "ExpeditionThreeStars",
    "StartBattleCheckIfAtBattleLevel_Auto_Battle_Only": "BattleOnlyThreeStars",
    "StartBattle_Auto_Main_Story": "BattleMainThreeStars",
    "StartBattle_Auto_Event_Story": "BattleEventThreeStars",
    "StartBattle_Daily_Event_Battle": "BattleDailyThreeStars",
}
BATTLE_STOPS = {prefix + stars: value for prefix in ("Battle", "Expedition")
                for value, stars in enumerate(("ZeroStars", "OneStar", "TwoStars"))}
MATERIAL_LOCKS = {
    "BattleWorkshopJellyLocked", "BattleWorkshopToyLocked", "BattleGymFightLocked", "BattleGymJudoLocked",
    "BattleGymSpinLocked", "BattleGymCardioLocked", "BattleGymYogaLocked", "BattleMaterialUnavailable",
}

FARM_STOPS = {
    f"BattleMaterial{place}{suffix}": reason
    for place in ("Row", "Start")
    for suffix, reason in (("BothLow", "insufficient_energy_and_attempts"),
                           ("NoAttempts", "attempts_exhausted"), ("NoEnergy", "insufficient_energy"))
}

BATTLE_SKIPS = {
    **FARM_STOPS,
    "StoryNormalNoTarget": "no_three_star_stage",
    "StoryHardNoTarget": "no_three_star_stage",
    "StoryHardShortage": "insufficient_hard_resources",
    "BattleMainNoVisibleNew": "no_visible_new",
    "BattleEventNoVisibleNew": "no_visible_new",
    "AdventureEventZero": "event_normal_stages_complete",
    "BattleTrialCompleted": "already_three_stars",
    "BattleTrialForestPreview": "partial_team_preview",
    "TrialClimbNoTarget": "no_visible_new",
    "TrialClimbUnavailable": "trial_region_unavailable",
    "TowerIncompleteFirst": "first_team_unconfirmed",
    "TowerIncompleteSecond": "second_team_unconfirmed",
    "ExpeditionNoTarget": "no_visible_new",
    "BattleEnergyLow": "insufficient_energy",
    "EnergyNotEnough_Daily_Event_Battle": "insufficient_energy",
    "BattleRefillStop": "refill_declined",
    "BattleMaterialLow": "insufficient_material_resources",
    **dict.fromkeys(MATERIAL_LOCKS, "material_locked"),
    "MaterialSweepCancel": "unverified_material_sweep",
    "BattleWorkshopShortage": "insufficient_material_resources",
    "BattleGymShortage": "insufficient_material_resources",
    "GemDialog": "gem",
    "SweepCancel": "unverified_sweep",
}


def skip_notices(resource: Resource, nodes: list[NodeDetail], *, texts: dict[str, str] | None = None) -> list[str]:
    """CLI 与客户端共用实际命中分支的提示。识别失败、未完成和正常单抽收尾均不报跳过。"""
    messages = []
    for node in nodes:
        if (node.name not in MATERIAL_LOCKS and node.name not in FARM_STOPS
                and node.name not in ("TrialClimbNoTarget", "TrialClimbUnavailable", "BattleTrialForestPreview",
                                      "GachaTicketOnly", "SausageEntryUnavailable", "QuestEnergyAlready",
                                      "QuestEnergyBelow", "QuestEnergyReceived")):
            continue
        if not (node.completed and node.recognition and node.recognition.hit and node.recognition.algorithm == "And"):
            continue
        data = resource.get_node_data(node.name)
        message = (data or {}).get("focus", {}).get("Node.Action.Starting", {}).get("content")
        if isinstance(message, str) and message.startswith("$"):
            # CLI 报告使用简中以便和历史实录比较。MXU 由界面语言选择同一键的译文。
            if texts is None:
                path = ROOT / "assets/i18n/zh_cn.json"
                texts = json.loads(path.read_text(encoding="utf-8"))
            message = texts[message[1:]]
        if isinstance(message, str) and message and message not in messages:
            messages.append(message)
    return messages


def is_battle(entry: str) -> bool:
    return entry in BATTLE_ENTRIES or entry in BATTLE_STARTS or entry.startswith("CheckBattleFinish_")


def battle_summary(entry: str, nodes: list[NodeDetail]) -> dict | None:
    """按实际成功的出击点击和后续三星识别计数，保留失败前的部分进度。"""
    if not is_battle(entry):
        return None
    starts = victories = 0
    potion_clicks = potion_verified = skip_confirms = 0
    awaiting_refill = False
    expected = reason = None
    last_stars = None
    for node in nodes:
        if not node.completed or not node.recognition or not node.recognition.hit:
            continue
        clicked = node.action and node.action.success and node.action.action == "Click"
        if node.name == "StoryPotionConfirm" and clicked:
            potion_clicks += 1
            awaiting_refill = True
        elif node.name in {"SkipStoryConfirm", "SkipEventStoryConfirm", "StoryBattleSkipConfirm"} and clicked:
            skip_confirms += 1
        elif node.name in BATTLE_STARTS:
            if clicked:
                starts += 1
                expected = BATTLE_STARTS[node.name]
                # 沿用报告字段，只统计用药确认后确实继续出击的次数。
                if awaiting_refill:
                    potion_verified += 1
                    awaiting_refill = False
        elif node.name == expected and node.recognition.algorithm == "And":
            victories += 1
            expected = None
        elif node.name in BATTLE_STOPS and node.recognition.algorithm == "And":
            last_stars = BATTLE_STOPS[node.name]
            expected = None
            reason = "defeat" if last_stars == 0 else "below_three_stars"
        elif node.name == "BattleThreeStars" and entry == "BattleInspectResult" and node.recognition.algorithm == "And":
            last_stars = 3
        elif node.name in BATTLE_SKIPS and node.recognition.algorithm == "And":
            reason = BATTLE_SKIPS[node.name]
    summary = {
        "start_clicks": starts,
        "three_star_results": victories,
        "no_visible_target": reason == "no_visible_new",
    }
    if entry in {"BattleExpedition", "ExpeditionReady", "ExpeditionResult"}:
        from battle.expedition import Expedition, read_value, RESULTS
        progress = Expedition()
        claimed = []
        for node in nodes:
            if not node.completed or not node.recognition or not node.recognition.hit:
                continue
            if node.name in {"ExpeditionReady", "ExpeditionSettled"} or node.name in RESULTS:
                try:
                    progress = progress.advance(node.name, read_value(node.recognition, total=node.name == "ExpeditionSettled"))
                except ValueError:
                    break
            for tier in (20, 40, 60):
                if node.name == f"ExpeditionChest{tier}Done":
                    claimed.append(tier)
        summary["expedition"] = {"floor": progress.floor or (21 if progress.total == 63 else None),
                                 "stars": progress.stars, "total": progress.total, "cleared": progress.cleared,
                                 "claimed": claimed}
    if potion_clicks:
        summary.update(potion_confirm_clicks=potion_clicks, potion_verified=potion_verified)
    if skip_confirms:
        summary["story_skip_confirm_clicks"] = skip_confirms
    if reason:
        summary["skip_reason"] = reason
    if last_stars is not None:
        summary["last_stars"] = last_stars
    return summary


def sweep_summary(nodes: list[NodeDetail]) -> dict | None:
    """分开记录批数和实收场数。预览、遗失回执与重复出现的结算页不增加实收场数。"""
    submitted = confirmed = 0
    selected = pending = completed_runs = 0
    batches = []
    expected = None
    finishes = {"EventFarmConfirm": "EventFarmComplete", "EventFarmLastPass": "EventFarmComplete",
                "SweepConfirm": "SweepComplete", "MaterialWorkshopConfirm": "MaterialSweepComplete",
                "MaterialGymConfirm": "MaterialSweepComplete", "StoryHardConfirm": "MaterialSweepComplete"}
    for node in nodes:
        if node.name in ("BatchSelect", "BatchAdjust") and node.completed:
            detail = _custom_info(node)
            runs = detail.get("selected")
            selected = (runs if type(runs) is int and 1 <= runs <= 999 and detail.get("target") == runs
                        and detail.get("route") == "BatchReady" else 0)
            continue
        if not (node.completed and node.recognition and node.recognition.hit
                and node.recognition.algorithm == "And" and node.action
                and node.action.success and node.action.action == "Click"):
            continue
        if node.name in finishes:
            submitted += 1
            pending, selected = selected, 0
            batches.append(pending)
            expected = finishes[node.name]
        elif node.name == expected:
            confirmed += 1
            completed_runs += pending
            pending = 0
            expected = None
    if not submitted:
        return None
    result = {"confirm_clicks": submitted, "results": confirmed}
    if all(batches):
        result.update(batches=batches, submitted_runs=sum(batches), completed_runs=completed_runs)
    return result


def month_pass_summary(nodes: list[NodeDetail]) -> dict:
    """分开记录领取点击、收据和白勾复核。上次已领的勾不计入本次收益。"""
    clicks, receipts, verified = [], [], []
    pending = None
    saw_receipt = False
    for node in nodes:
        if not (node.completed and node.recognition and node.recognition.hit):
            continue
        clicked = node.action and node.action.success and node.action.action == "Click"
        if node.name in ("PassUpperClaim", "PassLowerClaim") and clicked:
            pending = "upper" if node.name == "PassUpperClaim" else "lower"
            saw_receipt = False
            clicks.append(pending)
        elif node.name == "PassReceipt" and clicked and pending:
            saw_receipt = True
            if pending not in receipts:
                receipts.append(pending)
        elif pending and saw_receipt and node.name == f"Pass{pending.title()}After":
            if pending not in verified:
                verified.append(pending)
            pending = None
    return {"clicked": clicks, "receipts": receipts, "verified": verified}


def _custom_info(node) -> dict:
    detail = getattr(getattr(node.recognition, "best_result", None), "detail", None)
    if isinstance(detail, str):
        try:
            detail = json.loads(detail)
        except ValueError:
            return {}
    return detail if isinstance(detail, dict) else {}


def activity_summary(nodes: list[NodeDetail]) -> dict:
    found = {}
    for node in nodes:
        if not node.completed or not node.recognition or not node.recognition.hit:
            continue
        for period, target in (("Daily", 100), ("Weekly", 1000)):
            key = f"Quest{period}"
            if node.name in (key + "FinalClaimed", key + "FinalLocked"):
                claimed = node.name.endswith("Claimed")
                found[period] = {"goal": target, "completed": claimed, "chest": "claimed" if claimed else "locked"}
    return found


def transition_summary(entry: str, nodes: list[NodeDetail]) -> dict | None:
    """保留复核点和最终失败节点。Maa 的空名表示一次识别超时。"""
    last = entry
    attempts = []
    repeats = 0
    failed = None
    for node in nodes:
        if node.name in ("FlowRetryFirst", "FlowRetrySecond"):
            attempts.append(last)
        elif node.name in ("FlowReenterFirst", "FlowReenterSecond"):
            repeats += int(node.completed and bool(node.action) and node.action.success and node.action.action == "Click")
        elif node.name == "FlowTransitionFailed":
            failed = last
        elif node.name:
            last = node.name
    if not attempts and not failed:
        return None
    return {"retry_after": attempts, "repeat_clicks": repeats, "failed_after": failed}


def session_summary(entry: str, nodes: list[NodeDetail]) -> dict | None:
    """按已确认的面板和结算计数。三次中间选牌只算一个小游戏，按钮点击不代表已兑换。"""
    if entry not in {"SessionDaily", "SessionXP"}:
        return None
    hits = [n for n in nodes if n.completed and n.recognition and n.recognition.hit]
    clicks = [n.name for n in hits if n.action and n.action.success and n.action.action == "Click"]
    reasons = {
        "SessionXPComplete": "full", "SessionXPGem": "gem", "SessionDailyGem": "gem",
        "SessionXPEmpty": "empty", "SessionDailyEmpty": "empty", "SessionNoRoom": "no_room",
        "SessionExchangeGem": "gem", "SessionExchangeUnknown": "unverified_exchange",
        "SessionXPLimit": "limit", "SessionPlanUnknownRank": "unverified_bond",
        "SessionPlanAllFull": "full",
    }
    summary = {
        "exchange_clicks": sum(key in {"SessionDailyVoucher", "SessionXPVoucher"} for key in clicks),
        "exchanges_confirmed": sum(n.name in {"SessionDailyGotOne", "SessionXPGotOne", "SessionExchangeRemaining"} for n in hits),
        "middle_cards": sum(key in {"SessionRound1", "SessionRound2", "SessionRound3"} for key in clicks),
        "direct_confirmations": clicks.count("SessionAccelerate"),
        # 最后一局也可能直接进入解锁提示，没有可点的结算框。
        "game_results": clicks.count("SessionCloseGame") + sum(
            n.name == "SessionDirectUnlock" and n.recognition.algorithm == "And" for n in hits
        ),
        "idle_results": clicks.count("SessionClaimResult") + clicks.count("SessionHarvestReceipt"),
        "stop_reason": next((reasons[n.name] for n in reversed(hits) if n.name in reasons), None),
    }
    if any(n.name == "SessionPlanList" for n in hits):
        route = [(n.name, _custom_info(n).get("room")) for n in hits
                 if n.name in {"SessionPlanProbe", "SessionPlanUse", "SessionPlanRelease"}
                 and n.action and n.action.success]
        summary.update({
            "probed_rooms": [number for name, number in route if name == "SessionPlanProbe"],
            "chosen_room": next((number for name, number in reversed(route)
                                 if name == "SessionPlanUse" or
                                 (name == "SessionPlanProbe" and any(n.name == "SessionPlanDraw" for n in hits))), None),
            "release_requests": [number for name, number in route if name == "SessionPlanRelease"],
            "release_confirmations": clicks.count("SessionPlanConfirmRelease"),
            "config_confirmations": clicks.count("SessionPlanSubmit"),
            "roster_pages": sum(n.name == "SessionRosterScan" for n in hits),
        })
    return summary


def summarize(entry: str, nodes: list[NodeDetail], resource: Resource) -> dict:
    """只报告已复核的结果。月卡即使没有可领取项也要保留上下卡的检查记录。"""
    report = {}
    if (notices := skip_notices(resource, nodes)):
        report["notices"] = notices
    if (summary := battle_summary(entry, nodes)):
        report["battle"] = summary
    if (summary := sweep_summary(nodes)):
        report["sweep"] = summary
    if entry in ("QuestDaily", "QuestWeekly", "QuestRewards") and (summary := activity_summary(nodes)):
        report["activity"] = summary
    if (summary := transition_summary(entry, nodes)):
        report["transition"] = summary
    if entry in ("MonthPass", "QuestRewards"):
        report["month_pass"] = month_pass_summary(nodes)
    if (summary := session_summary(entry, nodes)):
        report["session"] = summary
    return report

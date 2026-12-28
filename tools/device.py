#!/usr/bin/env python3
"""设备探索与回放工具（开发期，不经 Client）。

实机探索要求「截图 / OCR / 识别 / 回放」都走同一套 Controller 与 Resource 语义，
这样采到的几何才会与 Pipeline 基线（短边 720）一致。maafw-cli 的数据目录固定在
`%LOCALAPPDATA%\\MaaXYZ\\maafw-cli`，在受限环境下无法写入；本脚本用 maafw 的 Python
binding 完成同样的事，并把产物写进工作区。

用法（环境由 uv 按 pyproject.toml 建立）：

    uv run python tools/device.py adb
    uv run python tools/device.py shot evidence/market/current.png
    uv run python tools/device.py ocr --save evidence/market/current.png
    uv run python tools/device.py ocr --roi 0,400,720,600 --expected 限购
    uv run python tools/device.py reco TemplateMatch --param '{"template":["MainPageTarget.png"]}'
    uv run python tools/device.py click 360 690
    uv run python tools/device.py swipe 360 1000 360 500 --duration 400
    uv run python tools/device.py key 4
    uv run python tools/device.py nodes
    uv run python tools/device.py run DailyMarket --override-file DevDocs/evidence/navigation-20261226/preview.json

`ocr`、`reco` 和 `run` 默认加载 `assets/resource/base` 作为一个 Bundle，并把 `agent/custom` 注册成
Custom 识别与动作，因此 `run` 走的就是最终形态的资源加载路径（等价于 Client 的
「AgentServer + Bundle」组合，只是把 Agent 换成了同进程注册）。
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager, nullcontext
from tempfile import TemporaryDirectory
import importlib
import json
import re
import sys
import time
from pathlib import Path

from maa.context import ContextEventSink
from maa.event_sink import NotificationType
from maa.controller import AdbController
from maa.define import NodeDetail
from maa.resource import Resource
from maa.tasker import Tasker
from maa.toolkit import Toolkit

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RESOURCE = PROJECT_ROOT / "assets" / "resource" / "base"
TARGET_PACKAGE = "com.nightfun.xxlwoofia"
# MaaFramework 输出的受支持基线是 9:16 竖屏的 720×1280。
TARGET_SHORT_SIDE = 720
STANDARD_RESOLUTION = (720, 1280)
STOP_GRACE_SECONDS = 5

# 仅统计每次出击后负责首次确认三星的节点，收尾复核不再次计数。
BATTLE_ENTRIES = {
    "CheckIsBattle_Auto_Main_Story", "CheckIsBattle_Auto_Event_Story",
    "StoryFarm", "StoryFarmNormal", "StoryFarmHard", "StoryNormalReady", "StoryHardReady",
    "BattleSingle", "CheckIfAtBattleLevel_Auto_Battle_Only", "CheckHomepage_Auto_Main_Story",
    "CheckHomepage_Auto_Event_Story", "CheckHomepage_Daily_Event_Battle",
    "BattleWorkshopPreview", "BattleGymPreview", "BattleTrial", "BattleTrialReady", "SweepFarmSelected",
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
    "TowerIncompleteFirst": "first_team_unconfirmed",
    "TowerIncompleteSecond": "second_team_unconfirmed",
    "ExpeditionNoTarget": "no_visible_new",
    "BattleEnergyLow": "insufficient_energy",
    "EnergyNotEnough_Daily_Event_Battle": "insufficient_energy",
    "BattleRefillStop": "refill_declined",
    "BattleMaterialLow": "insufficient_material_resources",
    **dict.fromkeys(MATERIAL_LOCKS, "material_locked"),
    "MaterialSweepRejectGem": "gem",
    "MaterialSweepCancel": "unverified_material_sweep",
    "BattleWorkshopShortage": "insufficient_material_resources",
    "BattleGymShortage": "insufficient_material_resources",
    "SweepRejectGem": "gem",
    "SweepCancel": "unverified_sweep",
}


def skip_notices(resource: Resource, nodes: list[NodeDetail], *, texts: dict[str, str] | None = None) -> list[str]:
    """CLI 与客户端共用实际命中分支的提示。识别失败、未完成和正常单抽收尾均不报跳过。"""
    messages = []
    for node in nodes:
        if (node.name not in MATERIAL_LOCKS and node.name not in FARM_STOPS
                and node.name not in ("GachaTicketOnly", "SausageEntryUnavailable", "QuestEnergyAlready",
                                      "QuestEnergyBelow", "QuestEnergyReceived")):
            continue
        if not (node.completed and node.recognition and node.recognition.hit and node.recognition.algorithm == "And"):
            continue
        data = resource.get_node_data(node.name)
        message = (data or {}).get("focus", {}).get("Node.Action.Starting", {}).get("content")
        if isinstance(message, str) and message.startswith("$"):
            # CLI 报告使用简中以便和历史实录比较。MXU 由界面语言选择同一键的译文。
            if texts is None:
                path = PROJECT_ROOT / "assets/i18n/zh_cn.json"
                texts = json.loads(path.read_text(encoding="utf-8"))
            message = texts[message[1:]]
        if isinstance(message, str) and message and message not in messages:
            messages.append(message)
    return messages


def battle_summary(entry: str, nodes: list[NodeDetail]) -> dict | None:
    """按实际成功的出击点击和后续三星识别计数，保留失败前的部分进度。"""
    if entry not in BATTLE_ENTRIES and entry not in BATTLE_STARTS and not entry.startswith("CheckBattleFinish_"):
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
        elif node.name == "StoryPotionVerified" and awaiting_refill and node.recognition.algorithm == "And":
            potion_verified += 1
            awaiting_refill = False
        elif node.name in {"SkipStoryConfirm", "SkipEventStoryConfirm", "StoryBattleSkipConfirm"} and clicked:
            skip_confirms += 1
        elif node.name in BATTLE_STARTS:
            if clicked:
                starts += 1
                expected = BATTLE_STARTS[node.name]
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
            if node.name == f"QuestAudit{period}Activity" and node.recognition.algorithm == "Custom":
                info = _custom_info(node)
                if info.get("period") == period and isinstance(info.get("activity"), dict):
                    found[period] = info["activity"]
            elif node.name in (key + "FinalClaimed", key + "FinalLocked"):
                claimed = node.name.endswith("Claimed")
                found[period] = {"goal": target, "completed": claimed, "chest": "claimed" if claimed else "locked"}
    return found


def quest_summary(nodes: list[NodeDetail]) -> dict:
    """仅输出已经由对应 Done 节点复核的整张清单。"""
    pages, verified = {}, {}
    for node in nodes:
        if not node.completed or not node.recognition or not node.recognition.hit:
            continue
        for period in ("Daily", "Weekly"):
            prefix = f"QuestAudit{period}"
            if node.name == prefix + "Scan" and node.recognition.algorithm == "Custom":
                info = _custom_info(node)
                if info.get("period") == period:
                    pages[period] = info.get("list")
            if node.name == prefix + "Done" and pages.get(period):
                verified[period] = pages[period]
    return verified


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
        "SessionExchangeGemCancel": "gem", "SessionExchangeUnknown": "unverified_exchange",
        "SessionXPLimit": "limit", "SessionPlanUnknownRank": "unverified_bond",
        "SessionPlanAllFull": "full",
    }
    summary = {
        "exchange_clicks": sum(key in {"SessionDailyVoucher", "SessionXPVoucher"} for key in clicks),
        "exchanges_confirmed": sum(n.name in {"SessionDailyGotOne", "SessionXPGotOne"} for n in hits),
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


def wait_for_task(tasker, job, timeout: int) -> tuple[str, bool | None]:
    """任务超时后只请求停止一次，给控制器有限的收尾时间。"""
    deadline = time.monotonic() + timeout
    while not job.done:
        if time.monotonic() >= deadline:
            stop = tasker.post_stop()
            limit = time.monotonic() + STOP_GRACE_SECONDS
            while not (stop.done and job.done) and time.monotonic() < limit:
                time.sleep(0.1)
            return "timeout", job.done and stop.succeeded
        time.sleep(0.1)
    return ("succeeded" if job.succeeded else "failed"), None


def pick_device(address: str | None = None, name_filter: str | None = None):
    """挑设备。同机多开时（MuMu 常见）必须显式指定：默认取名字里含 XXL 的那台。

    曾经因为默认取第一台而连到了另一款游戏，截出来的是横屏画面——所以这里宁可
    报错也不「随便选一台」。
    """
    devices = Toolkit.find_adb_devices()
    if not devices:
        raise SystemExit("未发现任何 ADB 设备。请先启动模拟器。")
    if address:
        for device in devices:
            if device.address == address:
                return device
        known = ", ".join(f"{d.name}@{d.address}" for d in devices)
        raise SystemExit(f"未找到地址为 {address} 的设备。当前可用：{known}")
    if name_filter:
        matched = [d for d in devices if name_filter.lower() in d.name.lower()]
        if not matched:
            known = ", ".join(f"{d.name}@{d.address}" for d in devices)
            raise SystemExit(f"没有名字含「{name_filter}」的设备。当前可用：{known}")
        devices = matched
    if len(devices) > 1:
        known = ", ".join(f"{d.name}@{d.address}" for d in devices)
        raise SystemExit(f"发现多台匹配设备，请用 --address 指定（当前可用：{known}）")
    return devices[0]


def check_target(controller: AdbController, image) -> None:
    """仅校验截图基线，无法由尺寸确定前台应用或账号。

    **只支持 9:16（720×1280）基线。** 横屏或其他竖屏比例都会直接拒绝，继续运行会让
    网格行数与已标定的点击/识别证据不一致，不能把这种状态当作一次可接受的验证。
    """
    height, width = image.shape[:2]
    if width > height:
        raise SystemExit(
            f"截图是横屏 {width}x{height}，请确认设备和前台应用。"
        )
    if min(width, height) != TARGET_SHORT_SIDE:
        raise SystemExit(
            f"截图短边是 {min(width, height)}，与基线 {TARGET_SHORT_SIDE} 不符："
            "检查是否连到了同机的另一台模拟器/另一个游戏。"
        )
    if (width, height) != STANDARD_RESOLUTION:
        raise SystemExit(
            f"截图是 {width}x{height}，本项目只支持 "
            f"{STANDARD_RESOLUTION[0]}x{STANDARD_RESOLUTION[1]}（9:16）竖屏基线，请使用 9:16 竖屏。"
        )


def connect(address: str | None = None, name_filter: str | None = None):
    Toolkit.init_option(str(PROJECT_ROOT))
    device = pick_device(address, name_filter)
    controller = AdbController(
        adb_path=device.adb_path,
        address=device.address,
        screencap_methods=device.screencap_methods,
        input_methods=device.input_methods,
        config=device.config,
    )
    if not controller.post_connection().wait().succeeded:
        raise SystemExit(f"连接 {device.address} 失败")
    return controller, device.address


def capture(controller: AdbController):
    """截图。`Job.wait()` 返回 Job 本身，图像要再取一层 `.get()`。"""
    job = controller.post_screencap().wait()
    if not job.succeeded:
        raise SystemExit("截图失败，拒绝使用缓存帧")
    frame = job.get()
    if frame is None or not frame.size:
        raise SystemExit("控制器返回空帧")
    return frame


def save_image(image, path: Path, *, compress_level: int = 6) -> None:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(image[:, :, ::-1]).save(path, compress_level=compress_level)


class RecognitionFrames(ContextEventSink):
    """在节点结束时取框架原图，按节点 ID 暂存，任务结束后按实际执行顺序命名。"""

    CACHE_COUNT = 8
    DEFAULT_COUNT = 4096  # 当前锁定版本 Tasker.set_reco_image_cache_limit 的默认值

    def __init__(self, directory: Path):
        self.directory = directory
        self.staged: dict[int, Path] = {}
        self.warning = ""

    @contextmanager
    def recording(self, tasker):
        # 独立 CLI 进程只采集原图，不打开调试模式或保留整场标注图。
        with TemporaryDirectory(prefix=".record-", dir=self.directory) as folder:
            self.folder = Path(folder)
            sink_id = None
            try:
                if not Tasker.set_reco_image_cache_limit(self.CACHE_COUNT) or not Tasker.set_reco_image_raw(True):
                    raise SystemExit("开启识别帧缓存失败，未开始任务")
                sink_id = tasker.add_context_sink(self)
                if sink_id is None:
                    raise SystemExit("注册识别帧监听失败，未开始任务")
                yield
            finally:
                if sink_id is not None:
                    tasker.remove_context_sink(sink_id)
                Tasker.set_reco_image_raw(False)
                Tasker.set_reco_image_cache_limit(self.DEFAULT_COUNT)

    def on_node_pipeline_node(self, context, noti_type, detail):
        if noti_type == NotificationType.Starting or self.warning or detail.node_id in self.staged:
            return
        try:
            node = context.tasker.get_node_detail(detail.node_id)
            reco = node and node.recognition
            if not node or not node.name or not reco or not reco.hit:
                return
            image = reco.raw_image
            if image is None or not image.size:
                return
            path = self.folder / f"{detail.node_id}.png"
            save_image(image, path, compress_level=1)
            self.staged[detail.node_id] = path
        except Exception as exc:
            # 取证失败不能触发再次购买或出击，也不能在 ctypes 回调里抛异常。
            self.warning = f"节点 {detail.node_id} 保存截图失败，{type(exc).__name__}"

    def export(self, nodes: list[NodeDetail]) -> list[str]:
        saved = []
        for index, node in enumerate(nodes, 1):
            reco = node.recognition
            if not node.name or not reco or not reco.hit:
                continue
            slug = re.sub(r"[^\w.-]", "_", node.name)[:96]
            name = f"{index:03d}-{slug}.png"
            path = self.directory / name
            staged = self.staged.get(getattr(node, "node_id", None))
            try:
                if staged:
                    staged.rename(path)
                else:
                    # 没有收到通知时仅使用原识别缓存。DirectHit 通常无图。
                    frame = reco.raw_image
                    if frame is None or not frame.size:
                        if reco.algorithm != "DirectHit" and not self.warning:
                            self.warning = f"节点 {index} 缺少原始识别帧"
                        continue
                    save_image(frame, path, compress_level=1)
                saved.append(name)
            except OSError as exc:
                self.warning = f"节点 {index} 导出截图失败，{type(exc).__name__}"
                break
        return saved


def load_bundle(resource_path: Path) -> Resource:
    resource = Resource()
    if not resource.post_bundle(str(resource_path)).wait().succeeded:
        raise SystemExit(f"资源加载失败：{resource_path}")
    return resource


def register_agent_customs(resource: Resource) -> list[str]:
    """把 agent/custom 的显式注册表挂到 Resource 上（等价于 AgentServer 的注册）。"""
    agent_dir = PROJECT_ROOT / "agent"
    if str(agent_dir) not in sys.path:
        sys.path.insert(0, str(agent_dir))
    custom = importlib.import_module("custom")
    custom.register_all(resource)
    return custom.registered_names()


def make_tasker(address: str | None, resource_path: Path, name_filter: str | None = None):
    controller, address = connect(address, name_filter)
    check_target(controller, capture(controller))
    resource = load_bundle(resource_path)
    names = register_agent_customs(resource)
    tasker = Tasker()
    tasker.add_sink(importlib.import_module("custom.lifecycle").SessionExpiry())
    if not tasker.bind(resource, controller):
        raise SystemExit("Tasker 绑定失败")
    # 回放要能看到节点级日志：框架默认把日志丢进 resources 的 debug 目录，
    # 这里显式指到工作区，便于事后核对每个节点的识别结论。
    log_dir = PROJECT_ROOT / "debug" / "maa"
    log_dir.mkdir(parents=True, exist_ok=True)
    Tasker.set_log_dir(str(log_dir))
    Tasker.set_stdout_level(2)  # Error，避免框架信息日志混入 JSON 输出
    return controller, tasker, address, names


def _run_reco(tasker: Tasker, reco_type: str, param: dict, image):
    """按框架的 post_recognition(类型, 参数, 图像) 语义执行一次识别，返回识别详情。"""
    from maa.pipeline import (
        JAnd,
        JColorMatch,
        JCustomRecognition,
        JDirectHit,
        JFeatureMatch,
        JOCR,
        JOr,
        JTemplateMatch,
    )

    builders = {
        "DirectHit": JDirectHit,
        "TemplateMatch": JTemplateMatch,
        "FeatureMatch": JFeatureMatch,
        "ColorMatch": JColorMatch,
        "OCR": JOCR,
        "And": JAnd,
        "Or": JOr,
        "Custom": JCustomRecognition,
    }
    if reco_type not in builders:
        raise SystemExit(f"不支持的识别类型：{reco_type}")
    job = tasker.post_recognition(reco_type, builders[reco_type](**param), image)
    task_detail = job.wait().get()
    if task_detail is None or not task_detail.nodes:
        return None
    return task_detail.nodes[0].recognition


def detail_to_dict(detail) -> dict:
    if detail is None:
        return {"hit": False, "reason": "识别流程未能启动"}
    best = detail.best_result
    return {
        "node": detail.name,
        "algorithm": str(detail.algorithm),
        "hit": detail.hit,
        "box": list(best.box) if best is not None and getattr(best, "box", None) else None,
        "text": getattr(best, "text", None),
        "score": getattr(best, "score", None),
        "all": [
            {
                "box": list(r.box) if getattr(r, "box", None) else None,
                "text": getattr(r, "text", None),
                "score": getattr(r, "score", None),
            }
            for r in detail.filtered_results
        ],
        "raw": detail.raw_detail,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="MAAXXL 设备探索工具")
    parser.add_argument("--address", default=None, help="ADB 地址")
    parser.add_argument(
        "--device",
        default="XXL",
        help="设备名关键字（默认 XXL）。多台匹配时用 --address 指定地址。",
    )
    parser.add_argument("--resource", default=str(DEFAULT_RESOURCE), help="Bundle 目录")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("adb", help="列出发现的 ADB 设备")

    shot = sub.add_parser("shot", help="截图并保存")
    shot.add_argument("path", nargs="?", default=None)

    ocr = sub.add_parser("ocr", help="对当前画面执行 OCR")
    ocr.add_argument("--roi", default=None, help="x,y,w,h")
    ocr.add_argument("--expected", default=None, help="正则，默认全部")
    ocr.add_argument("--threshold", type=float, default=0.3)
    ocr.add_argument("--only-rec", action="store_true")
    ocr.add_argument("--save", default=None)

    reco = sub.add_parser("reco", help="对当前画面直接执行一次识别（不经过节点）")
    reco.add_argument("reco_type", help="识别类型：OCR / TemplateMatch / ColorMatch / Custom …")
    reco.add_argument("--param", default=None, help="该类型的 JSON 参数")
    reco.add_argument("--save", default=None)

    click = sub.add_parser("click", help="点击坐标")
    click.add_argument("x", type=int)
    click.add_argument("y", type=int)

    swipe = sub.add_parser("swipe", help="滑动")
    swipe.add_argument("x1", type=int)
    swipe.add_argument("y1", type=int)
    swipe.add_argument("x2", type=int)
    swipe.add_argument("y2", type=int)
    swipe.add_argument("--duration", type=int, default=500)

    key = sub.add_parser("key", help="按键")
    key.add_argument("code", type=int)

    sub.add_parser("nodes", help="列出 Bundle 里的全部节点名")

    run = sub.add_parser("run", help="回放一个入口节点")
    run.add_argument("entry")
    run.add_argument("--timeout", type=int, default=360, help="任务最长秒数，超时请求停止并报告失败")
    run.add_argument("--override", default=None, help="JSON 覆盖")
    run.add_argument(
        "--override-file",
        default=None,
        help="从文件读 JSON 覆盖（PowerShell 传内嵌双引号的参数会把首尾引号吃掉，长覆盖用这个）",
    )
    run.add_argument("--save", default=None)
    run.add_argument("--frames", type=Path, help="新建目录，逐节点保存命中时的原始识别截图，可能包含账号信息")

    args = parser.parse_args()

    if args.command == "adb":
        for device in Toolkit.find_adb_devices():
            print(json.dumps({
                "name": device.name,
                "adb_path": str(device.adb_path),
                "address": device.address,
            }, ensure_ascii=False))
        return 0

    resource_path = Path(args.resource)

    if args.command == "nodes":
        resource = load_bundle(resource_path)
        print(json.dumps(sorted(resource.node_list), ensure_ascii=False, indent=2))
        return 0

    if args.command == "ocr":
        controller, tasker, address, _ = make_tasker(args.address, resource_path, args.device)
        param: dict = {"expected": [args.expected] if args.expected else [".+"], "threshold": args.threshold}
        if args.roi:
            param["roi"] = [int(v) for v in args.roi.split(",")]
        if args.only_rec:
            param["only_rec"] = True
        image = capture(controller)
        print(json.dumps(
            {"address": address, **detail_to_dict(_run_reco(tasker, "OCR", param, image))},
            ensure_ascii=False, indent=2,
        ))
        if args.save:
            save_image(image, Path(args.save))
        return 0

    if args.command == "reco":
        controller, tasker, address, _ = make_tasker(args.address, resource_path, args.device)
        param = json.loads(args.param) if args.param else {}
        image = capture(controller)
        print(json.dumps(
            {"address": address, **detail_to_dict(_run_reco(tasker, args.reco_type, param, image))},
            ensure_ascii=False, indent=2,
        ))
        if args.save:
            save_image(image, Path(args.save))
        return 0

    if args.command == "run":
        if args.timeout <= 0:
            parser.error("--timeout 必须为正数")
        raw_override = args.override
        if args.override_file:
            raw_override = Path(args.override_file).read_text(encoding="utf-8-sig")
        override = json.loads(raw_override) if raw_override else None
        if args.frames:
            args.frames.mkdir(parents=True, exist_ok=False)
        started = time.monotonic()
        controller, tasker, address, names = make_tasker(args.address, resource_path, args.device)
        recorder = RecognitionFrames(args.frames) if args.frames else None
        with recorder.recording(tasker) if recorder else nullcontext():
            job = tasker.post_task(args.entry, override)
            status, stopped = wait_for_task(tasker, job, args.timeout)
            detail = job.get() if job.done else None
            nodes = detail.nodes if detail else []
            if recorder:
                saved = recorder.export(nodes)
        report = {
            "address": address,
            "entry": args.entry,
            "registered_customs": names,
            "status": status,
            "nodes": [node.name for node in nodes],
            "elapsed": round(time.monotonic() - started, 2),
        }
        if stopped is not None:
            report["stop_confirmed"] = stopped
        if detail and (notices := skip_notices(tasker.resource, nodes)):
            report["notices"] = notices
        if detail and (summary := battle_summary(args.entry, nodes)):
            report["battle"] = summary
        if detail and (summary := sweep_summary(nodes)):
            report["sweep"] = summary
        if args.entry in ("QuestAudit", "QuestDaily", "QuestWeekly", "QuestRewards") and (summary := activity_summary(nodes)):
            report["activity"] = summary
        if args.entry == "QuestAudit" and (summary := quest_summary(nodes)):
            report["quests"] = summary
        if detail and (summary := transition_summary(args.entry, nodes)):
            report["transition"] = summary
        if detail and args.entry in ("MonthPass", "QuestRewards"):
            report["month_pass"] = month_pass_summary(nodes)
        if detail and (summary := session_summary(args.entry, nodes)):
            report["session"] = summary
        if recorder:
            report["frames"] = saved
            if recorder.warning:
                report["frame_warning"] = recorder.warning
        if args.save and stopped is not False:
            save_image(capture(controller), Path(args.save))
        print(json.dumps(report, ensure_ascii=False), flush=True)
        return 0 if status == "succeeded" else 1

    controller, address = connect(args.address, args.device)
    if args.command == "shot":
        target = Path(args.path) if args.path else PROJECT_ROOT / "debug" / "current.png"
        image = capture(controller)
        check_target(controller, image)
        save_image(image, target)
        print(json.dumps({"address": address, "shape": list(image.shape), "path": str(target)}))
    elif args.command == "click":
        check_target(controller, capture(controller))
        job = controller.post_click(args.x, args.y).wait()
        print(json.dumps({"address": address, "clicked": [args.x, args.y], "succeeded": job.succeeded}))
    elif args.command == "swipe":
        check_target(controller, capture(controller))
        job = controller.post_swipe(args.x1, args.y1, args.x2, args.y2, args.duration).wait()
        print(json.dumps({
            "address": address,
            "swipe": [args.x1, args.y1, args.x2, args.y2],
            "succeeded": job.succeeded,
        }))
    elif args.command == "key":
        check_target(controller, capture(controller))
        job = controller.post_click_key(args.code).wait()
        print(json.dumps({"address": address, "key": args.code, "succeeded": job.succeeded}))
    if args.command in {"click", "swipe", "key"} and not job.succeeded:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

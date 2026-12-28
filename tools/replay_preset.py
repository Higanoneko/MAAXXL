r"""仅回放本仓库的三套日常预设。扩展日常包含领取报酬和补派打工。默认离线打印计划，不发现设备。

    .venv\Scripts\python.exe -X utf8 tools/replay_preset.py 免费日常
    .venv\Scripts\python.exe -X utf8 tools/replay_preset.py 扩展日常
    .venv\Scripts\python.exe -X utf8 tools/replay_preset.py 市集仅领免费 --execute --address 127.0.0.1:16384

实跑前请核对设备与当前账号。默认在 debug/ 下新建 JSON 报告，可用 --report 指定新文件。
每项使用独立 device.py run 进程。仅支持当前 PI 的选项形态，不接受外部覆盖。
--frames <新目录> 可选，按任务保存命中节点的识别帧及结束截图，默认不留图。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import jsonc

if __package__:
    from .check_interface_i18n import LANGUAGE_FILES
    from .reward_review import ANCHORS, ANCHOR_READERS, PHASES, check_rewards
else:
    from check_interface_i18n import LANGUAGE_FILES
    from reward_review import ANCHORS, ANCHOR_READERS, PHASES, check_rewards

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
MARKET = "每日市集购物"
ENERGY = "体力领取方式"
SESSION = "培欲处理"
SESSION_ROOMS = {"只领取": None, **{label + "抽一次": slot for slot, label in
                                 enumerate(("自动选舱", "第一间", "第二间", "第三间"))}}
SESSION_GATES = {"SessionPlanBegin"}
SESSION_CLAIMS = {"SessionDaily", "SessionOpen", "SessionBackToList", "SessionClaim",
                  "SessionClaimResult", "SessionDone", "SessionDismissLevel", "SessionDeclineMemory"}
MODES = {"掷骰 20～180": True, "固定 50": False}
SWITCHES = {"购买打折商品": "buy_discount", "购买金币商品": "buy_coin"}
LISTS = {"打折商品": "discount", "金币商品": "coin"}
ENTRIES = {
    "启动与登录": "Startup",
    "领取邮件": "CheckHomepage_Mail",
    "领取体力": "CheckHomepage_Energy",
    "每日免费单抽": "CheckHomepage_Gacha",
    MARKET: "DailyMarket",
    "日常培欲": "SessionDaily",
    "领取奖励": "QuestRewards",
}
EXTRA_ENTRIES = {
    "公会每日奖励": "GuildDailyRewards",
    "自动打工": "WorkAuto",
}
AFTER_MARKET = list(ENTRIES).index(MARKET) + 1
PRESETS = {
    "免费日常": list(ENTRIES),
    "市集仅领免费": [MARKET],
    "扩展日常": [*list(ENTRIES)[:AFTER_MARKET], *EXTRA_ENTRIES, *list(ENTRIES)[AFTER_MARKET:]],
}
# 仅供 PI 和打包审核。耗券任务不进入免费回放命令的可执行列表。
MATERIAL_PRESET = "每日素材（消耗体力和券）"
# 每类领取先绑定同一收据节点的返回页。只允许这组固定的绑定和调用者。
CLAIM_RETURNS = {
    "GuildClaim": "GuildClaimDone", "WorkAutoClaim": "WorkAutoAfterReceipt",
    **{f"Quest{k}Claim": f"Quest{k}Done" for k in ("Daily", "Weekly", "Milestones", "Event")},
}
WORK_NODES = {
    "WorkAuto", "WorkAutoOpen", "WorkAutoInspect", "WorkAutoClaim", "WorkAutoAfterReceipt",
    "WorkBoardCleared", "WorkDispatch", "DispatchScan", "DispatchUp", "DispatchDown",
    "DispatchOpenRow", "DispatchEmpty", "DispatchForm", "DispatchFilled", "DispatchLeaveTeam",
    "DispatchSubmit", "DispatchShortfall", "DispatchFinish",
}
BLOCKED_NODES = {"StoryPotionMainOpen", "StoryPotionEventOpen", "StoryPotionConfirm",
                 "DailyMarketBuyClick", "WorkMarketBuyClick", "WorkAutoMatch", "WorkAutoConfirm",
                 *SESSION_GATES, "SessionXP", "SessionDailyPlay", "SessionXPPlay", "SessionAccelerate",
                 "SessionDailyExchange", "SessionXPExchange", "SessionDailyVoucher", "SessionXPVoucher"}
OPTIONS = {"领取体力": {ENERGY}, "日常培欲": {SESSION},
           "自动打工": {"一键打工", "派遣数量"}, MARKET: {*SWITCHES, *LISTS}}
FREE_ITEMS = {"CheckHomepage_Gacha", "CheckHomepage_Energy"}


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def review_materials(pi: dict) -> None:
    """确认耗券预设独立存在，并且两个票池各只运行一次。"""
    presets = unique((p["name"], p) for p in pi["preset"])
    tasks = unique((t["name"], t) for t in pi["task"])
    require(MATERIAL_PRESET in presets, "缺少每日素材预设")
    expected = []
    for name, prefix, kind in (("日常观光工坊", "工坊", "Workshop"), ("日常健身中心", "健身", "Gym")):
        required = {prefix+"分类": "按开放情况选择", "日常通关方式": "速通", "素材刷取限制": "当前体力上限"}
        task = tasks[name]
        require(task["entry"] == f"Battle{kind}Preview" and task["default_check"] is False
                and set(task["option"]) == set(required), f"{name} 入口或选项改变")
        require(not task.get("pipeline_override"), f"{name} 不可覆盖任务")
        expected.append({"name": name, "option": required})
    require(presets[MATERIAL_PRESET]["task"] == expected, "两种日常素材任务必须各一轮")
    require(not any(t["name"] == "全能试炼推关" for p in presets.values() for t in p["task"]),
            "全能试炼属于一次性推关")


def review_claims(pi: dict) -> None:
    """日活领取与付出资源的任务互不跳转，不接受旧补足开关。"""
    tasks = unique((t["entry"], t) for t in pi["task"])
    retired = {"DailyOnce", "QuestAudit", "QuestGoal", "WorkClaimRewards", "BattleTrial",
               "ExpeditionRewards", "CheckHomepage_Template", *PHASES}
    require(not retired.intersection(tasks), "已合并的内部任务不能公开")
    require("日活补足方式" not in pi["option"] and all(
        key in tasks and not tasks[key].get("option") and not tasks[key].get("pipeline_override")
        for key in ("QuestRewards", "QuestDailyEnergy")), "领取奖励和领取每日任务体力必须只领奖")
    require(set(PRESETS) | {MATERIAL_PRESET} == {p["name"] for p in pi["preset"]}, "预设列表异常")


def unique(pairs) -> dict:
    result = {}
    for name, value in pairs:
        require(name not in result, f"重复定义 {name}")
        result[name] = value
    return result


def read_json(path: Path) -> dict:
    return jsonc.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def fields(obj: dict, allowed: set[str], where: str) -> None:
    require(isinstance(obj, dict) and obj.keys() <= allowed, f"{where} 存在不支持的配置")


def expected_patch(option: str, case: str, pool: list[str]) -> dict:
    if option == SESSION:
        require(case in SESSION_ROOMS, f"未知培欲选项 {case}")
        room = SESSION_ROOMS[case]
        if room is None:
            return {"SessionPlanBegin": {"enabled": False, "attach": {"room": 0}},
                    "SessionDailyExchange": {"enabled": False}}
        return {"SessionPlanBegin": {"enabled": True, "attach": {"room": room}}}
    if option == "一键打工":
        require(case in ("Yes", "No"), "未知派遣方式")
        return {"WorkAuto": {"attach": {"quick": case == "Yes"}}, "WorkAutoMatch": {"enabled": case == "Yes"},
                "WorkAutoConfirm": {"enabled": case == "Yes"}}
    if option == "派遣数量":
        require(bool(re.fullmatch(r"在岗 [1-5] 项", case)), "在岗目标无效")
        return {"WorkDispatch": {"attach": {"limit": int(case.split()[1])}}}
    if option == ENERGY:
        require(case in MODES, f"未知体力选项 {case}")
        return {name: {"enabled": MODES[case] == is_roll} for name, is_roll in (
            ("RollSausageEnergy", True), ("ClickGetEnergy", False),
        )}
    if option in SWITCHES:
        require(case in ("Yes", "No"), f"未知购买选项 {case}")
        attach = {SWITCHES[option]: case == "Yes"}
    else:
        require(case in pool, f"未知商品 {case}")
        attach = {f"pick_{LISTS[option]}_{case}": True}
    return {"DailyMarketConfig": {"attach": attach}}


def resolve_option(key: str, definition: dict, explicit: dict, pool: list[str]) -> tuple:
    fields(definition, {"type", "label", "description", "default_case", "cases"}, key)
    kind = "checkbox" if key in LISTS else "switch" if key in SWITCHES or key == "一键打工" else "select"
    require(definition["type"] == kind, f"{key} 类型不符")
    cases = unique((case["name"], case) for case in definition["cases"])
    for name, case in cases.items():
        allowed = {"name", "label", "pipeline_override"}
        if key in LISTS:
            allowed.add("icon")
        if key == SESSION and name != "只领取":
            allowed.add("option")
            require(case.get("option") == ["日常用券兑换"], "用券选项改变")
        fields(case, allowed, f"{key}/{name}")
        expected = expected_patch(key, name, pool)
        # JSON 里 0/1 和 false/true 是不同类型，不能用 Python 的字典相等代替。
        require(json.dumps(case["pipeline_override"], sort_keys=True) == json.dumps(expected, sort_keys=True),
                f"{key}/{name} 含未知覆盖")
    default = definition["default_case"]
    selected = explicit.get(key, default)
    for value in (default, selected):
        values = value if kind == "checkbox" else [value]
        require(isinstance(values, list) and all(isinstance(v, str) and v in cases for v in values)
                and len(set(values)) == len(values), f"{key} 选项值无效")
    if key in ("一键打工", "派遣数量"):
        expected = "No" if key == "一键打工" else "在岗 5 项"
        require(selected == default == expected, "扩展日常只能逐项补到在岗 5 项")
    if key in SWITCHES:
        require(explicit.get(key) == "No", f"{key} 未明确关闭，拒绝回放")
    if key == SESSION:
        require(explicit.get(key) == "只领取", "免费预设必须明确选择只领取，不使用 XP 卡机会")
    chosen = selected if kind == "checkbox" else [selected]
    return selected, [c["pipeline_override"] for n, c in cases.items() if n in chosen]


def plan_step(item: dict, task: dict, options: dict, pool: list[str]) -> dict:
    name = item["name"]
    fields(item, {"name", "enabled", "option"}, name)
    allowed = {"name", "entry", "doc", "label", "description", "default_check", "option", "group"}
    fields(task, allowed, name)
    require(task["entry"] == (ENTRIES | EXTRA_ENTRIES)[name], f"{name} 入口不符")
    keys = task.get("option", [])
    require(isinstance(keys, list) and len(keys) == len(set(keys)) and set(keys) == OPTIONS.get(name, set()),
            f"{name} 绑定了未知选项或缺少选项")
    explicit = item.get("option", {})
    fields(explicit, set(keys), name)
    selected, override, attach = {}, {}, {}
    for key in keys:
        selected[key], patches = resolve_option(key, options[key], explicit, pool)
        for patch in patches:
            if key in (ENERGY, SESSION, "派遣数量", "一键打工"):
                override.update(patch)
            else:
                attach.update(patch["DailyMarketConfig"]["attach"])
    # 即使当前任务无市集选项，也无条件关闭付费购买。
    override["DailyMarketConfig"] = {"attach": {**attach, "buy_discount": False, "buy_coin": False}}
    return {"name": name, "entry": task["entry"], "options": selected, "override": override}


def build_plan(pi: dict, name: str, nodes: dict) -> list[dict]:
    require(pi["interface_version"] == 2 and name in PRESETS, "仅支持本项目的免费预设")
    fields(pi, {"interface_version", "languages", "name", "description", "license", "welcome", "version", "icon",
                "controller", "resource", "agent", "group", "task", "preset", "option"}, "PI")
    require(pi.get("icon") == "./MAAXXL.png", "仅支持本地 MAAXXL 图标")
    require(pi.get("languages") == LANGUAGE_FILES, "仅支持本地五语文件")
    require(pi["resource"] and all(r["path"] == ["./resource/base"] and set(r) == {"name", "label", "path"}
                                   for r in pi["resource"]), "仅支持 base 资源")
    require(pi["controller"] == [{"name": "安卓端", "label": "$controller.android",
                                  "type": "Adb", "display_short_side": 720}],
            "仅支持短边 720 的安卓控制器")
    preset = unique((p["name"], p) for p in pi["preset"])[name]
    fields(preset, {"name", "description", "label", "task"}, name)
    require([t["name"] for t in preset["task"]] == PRESETS[name], f"{name} 任务或顺序已变化")
    tasks = unique((t["name"], t) for t in pi["task"])
    pool = nodes["DailyMarketConfig"]["attach"]["pool"]
    plan = []
    for item in preset["task"]:
        enabled = item.get("enabled", True)
        require(type(enabled) is bool, f"{item['name']} 的 enabled 必须是布尔值")
        step = plan_step(item, tasks[item["name"]], pi["option"], pool)
        if enabled:
            # 同时拦住动态跳转。只覆盖当前资源中存在的节点，避免创建空节点。
            blocked = BLOCKED_NODES if step["entry"] == "WorkAuto" else BLOCKED_NODES | WORK_NODES
            for key in sorted(blocked.intersection(nodes)):
                step["override"][key] = {"enabled": False}
            if "WorkMarketConfig" in nodes:
                step["override"]["WorkMarketConfig"] = {"attach": {"buy_work": False}}
            plan.append(step)
    require(bool(plan), "没有启用的任务")
    check_actions(nodes, [s["entry"] for s in plan])
    return plan


def reviewed_actions() -> dict:
    """只读比对已审查的动作，不向游戏发送这里的坐标或动作。"""
    center = {"target_method": "Center"}
    clicks = dict.fromkeys((
        "TapToStart", "CheckMail", "ClickFreeGacha", "ClickGetEnergy", "GachaReveal", "CloseGachaResult", "DailyLoginReward",
        "DailyLoginRewardClose", "ExpandMenu_Mail", "GetMailReward", "IntoGacha", "IntoSausageEnergy",
        "NavGoHome", "NavReturn", "NavGuildSignClose", "NavSslRetry", "BattleRefillCancel", "ProxyConfirm", "StartupSslRetry", "StartupTimedOut", "QuestOpenRegular", "RecommendationCheckbox",
        "RollSausageEnergy", "SausageResultReturn",
        "GuildOpenLobby", "GuildSignConfirm", "GuildOpenQuests", "GuildClaim",
        "SessionOpen", "SessionBackToList", "SessionClaim", "SessionDismissLevel", "SessionDeclineMemory",
        "QuestEventGo", "QuestEventMenu", "QuestEventTicket",
        "PassMallOpen", "PassTab", "PassUpperClaim", "PassLowerClaim",
    ), center)
    clicks["QuestEventCard"] = {**center, "target_offset": [229, -2, 0, 0]}
    clicks["QuestEventClaim"] = {**center, "target": [359, 1212]}
    # 日活与周活的宝箱同列，均在确认所属页签、灰态、红标和光效后才能点。
    for prefix, step in (("QuestDailyChest", 20), ("QuestWeeklyChest", 200)):
        for index, x in enumerate((235, 319, 402, 485, 569), 1):
            clicks[f"{prefix}{index * step}"] = {**center, "target": [x, 330]}
        clicks[prefix + "Close"] = {**center, "target": [362, 901]}
    for node, point in {
        "NavCancelPurchase": [259, 811], "QuestCloseReward": [362, 901], "PassReceipt": [360, 901],
        "SessionClaimResult": [360, 910],
        "QuestDailyClaim": [359, 1212], "QuestMilestonesClaim": [359, 1212], "QuestWeeklyClaim": [359, 1212],
        "QuestDailySwitch": [120, 1132], "QuestMilestonesSwitch": [600, 1132], "QuestWeeklySwitch": [360, 1132],
        "RewardPopupClose_Template": [360, 1216], "SausageRewardClose": [360, 1216],
    }.items():
        clicks[node] = {**center, "target": point}
    for node, point in {
        "DailyMarketCancelUnconfirmed": [259, 811], "DailyMarketPanelCancel": [259, 811],
        "DailyMarketHideSoldFix": [56, 323], "DailyMarketHideSoldRestore": [56, 323],
        "EventLoginReward": [360, 1200], "EventLoginRewardClose": [360, 1200],
        "RewardPopupClose_Daily": [360, 1200], "RewardPopupClose_Event": [360, 1200],
    }.items():
        clicks[node] = {"target": point}
    actions = {node: {"type": "Click", "param": param} for node, param in clicks.items()}
    for node in ("DailyMarketOpenMarket", "DailyMarketBuyFreeClick"):
        actions[node] = {"type": "Click"}
    for node in ("PressBackToHomepage_Template", "RecommendationBack"):
        actions[node] = {"type": "ClickKey", "param": {"key": [4]}}
    actions["Startup"] = {"type": "StartApp", "param": {"package": "com.nightfun.xxlwoofia"}}
    actions["DailyMarketSwipe"] = {"type": "Swipe", "param": {
        "begin": [360, 1000], "end": [360, 640], "duration": 400,
    }}
    restore = {"restore_node": "DailyMarketHideSoldRestore", "restore_confirmed_node": "DailyMarketRestoreConfirmed",
               "abort_node": "DailyMarketAborted"}
    for node, custom, extra in (
        ("Aborted", "MarkFailed", {"fatal": True}),
        ("FailureCleanup", "PickAction", {**restore, "abort_reason": "市集操作或购买结果未确认，终止本轮购买"}),
        ("HideSoldFixMark", "HideSoldFixMark", None),
        ("MarkFailed", "MarkFailed", None),
        ("MaxClick", "MaxVerify", None),
        ("PanelReady", "PanelGuard", None),
        ("Pick", "PickAction", {**restore, "finish_next": ["CheckHomepage_Template"],
                                "scroll_node": "DailyMarketSwipe", "panel_node": "DailyMarketPanelReady",
                                "quantity_node": "DailyMarketMaxClick", "free_node": "DailyMarketBuyFreeClick",
                                "paid_node": "DailyMarketBuyClick"}),
        ("RewardClose", "RewardClose", {"close": [360, 1216]}),
    ):
        param = {"custom_action": f"DailyMarket.{custom}"}
        if node not in ("Aborted", "FailureCleanup"):
            param["target"] = [0, 0, 0, 0]
        if extra:
            param["custom_action_param"] = extra
        actions["DailyMarket" + node] = {"type": "Custom", "param": param}
    for name in ("WorkAutoOpen", "WorkAutoClaim", "DispatchOpenRow", "DispatchForm",
                 "DispatchLeaveTeam", "DispatchSubmit"):
        actions[name] = {"type": "Click", "param": center}
    for name in ("WorkDispatch", "DispatchScan", "DispatchEmpty", "DispatchFilled", "DispatchShortfall"):
        actions[name] = {"type": "Custom", "param": {"custom_action": "Work.Route"}}
    for name, y1, y2 in (("DispatchUp", 520, 820), ("DispatchDown", 820, 520)):
        actions[name] = {"type": "Swipe", "param": {"begin": [360, y1], "end": [360, y2], "duration": 650}}
    return actions


def check_claim_guards(nodes: dict, extended: bool) -> None:
    """活动包含在两种日常内。公会和派遣仅在扩展日常启用。"""
    guards = {
        "GuildOpenLobby": (1, ["AtHomepage_Template", "GuildHomeFlag"]),
        "GuildSignConfirm": (4, ["GuildSignLobby", "GuildSignPeople", "GuildSignCoin", "GuildSignEdge", "GuildSignFill"]),
        "GuildOpenQuests": (0, ["GuildLobbyReady"]),
        "GuildClaim": (2, ["GuildQuestsReady", "QuestClaimReady", "GuildClaimFill"]),
        "WorkAutoOpen": (1, ["AtHomepage_Template", "WorkHomePin"]),
        "WorkAutoClaim": (3, ["WorkPageReady", "WorkGoldLeft", "WorkGoldRight", "WorkGoldFill"]),
        "QuestEventGo": (0, ["AtHomepage_Template"]),
        "QuestEventMenu": (0, ["BattleModeEventArrow", "BattleModeChallengeHex", "NavGo"]),
        "QuestEventCard": (0, ["BattleEventCard", "BattleEventHeader", "NavHome"]),
        "QuestEventTicket": (1, ["BattleEventLobby", "BattleEventTicket"]),
        "QuestEventClaim": (0, ["QuestEventInspect", "QuestClaimReady"]),
    }
    for name, (box, anchors) in guards.items():
        if not extended and not name.startswith("QuestEvent"):
            continue
        node = nodes[name]
        require(node.get("max_hit") == 1 and node["recognition"] == {
            "type": "And", "param": {"all_of": anchors, "box_index": box},
        }, f"{name} 的点击条件已变化")
    if not extended:
        return
    # 打工页左侧为一键打工。点击目标必须是右侧金色领取按钮，不能只检查动作类型。
    for name, x, y in (("WorkGoldFill", 376, 1188), ("GuildClaimFill", 283, 1188), ("GuildSignFill", 283, 799)):
        require(nodes[name]["recognition"] == {"type": "ColorMatch", "param": {
            "roi": [x, y, 153, 46], "lower": [233, 205, 50], "upper": [255, 239, 85],
            "connected": False, "count": 4600, "method": 4,
        }}, f"{name} 的目标区域或金色判据已变化")


def check_energy(nodes: dict) -> None:
    """只检查从柜台进入、每份提交后必须经历的凭据和原路返回。"""
    require(nodes["CheckHomepage_Energy"]["next"] == [
        "[JumpBack]TaskStartHome", "SausageResultReturn", "SausageInspect", "IntoSausageEnergy",
        "SausageWaitEntrance", "[JumpBack]BackToHomepage_Template",
    ], "体力须直接从主页检查入口")
    require(nodes["SausageChoices"]["recognition"] == {"type": "And", "param": {
        "all_of": ["SausagePageReady", "SausageFixedLabel", "SausageDiceLabel",
                   "SausageFixedButton", "SausageDiceButton"], "box_index": 0,
    }}, "两组数值和两个免费按钮必须同时可见")
    proof = ["SausageRewardClose", "SausageResultReturn", "SausageClosed"]
    for name, checks, index, targets in (
        ("SausageInspect", ["SausagePageReady"], 0, ["SausageClosed", "ClickGetEnergy", "RollSausageEnergy"]),
        ("RollSausageEnergy", ["SausageChoices", "SausageDiceButton"], 1, proof),
        ("ClickGetEnergy", ["SausageChoices", "SausageFixedButton"], 1, proof),
        ("SausageRewardClose", ["RewardPopupVisible_Template"], 0, ["SausageResultReturn", "SausageInspect"]),
        ("SausageResultReturn", ["SausageResultReady", "NavBack"], 1, ["SausageInspect"]),
        ("SausageClosed", ["SausagePageReady", "SausageEmptyCounter", "SausageClosedBanner"], 0,
         ["CheckHomepage_Template"]),
    ):
        node = nodes[name]
        require("max_hit" not in node and "on_error" not in node and node["next"] == targets
                and node["recognition"] == {"type": "And", "param": {"all_of": checks, "box_index": index}},
                f"{name} 须先确认本次领取结果，才可复查柜台")
    require(nodes["SausageResultReady"]["recognition"] == {"type": "And", "param": {
        "all_of": ["SausageBolt", "NavBack", "NavHome", "SausagePower", "SausageGain"], "box_index": 0,
    }} and nodes["RewardPopupVisible_Template"]["recognition"] == {"type": "And", "param": {
        "all_of": ["RewardStripeTop", "RewardStripeBottom"], "box_index": 0,
    }}, "领取回执不可省略或改成柜台识别")


def check_actions(nodes: dict, entries: list[str]) -> None:
    notice = nodes["NavGuildSignClose"]
    require(notice.get("max_hit") == 1 and not notice.get("next") and notice["recognition"] == {
        "type": "And", "param": {"all_of": ["GuildSignConfirm"], "box_index": 0},
    } and nodes["GuildSignConfirm"]["recognition"] == {"type": "And", "param": {
        "all_of": ["GuildSignLobby", "GuildSignPeople", "GuildSignCoin", "GuildSignEdge", "GuildSignFill"],
        "box_index": 4,
    }}, "公共回家只能关闭已入包的公会签到收据")
    refill = nodes["BattleRefillCancel"]
    require(refill.get("max_hit") == 1 and refill["recognition"] == {"type": "And", "param": {
        "all_of": ["BattleRefillFlag", "BattleRefillBefore", "BattleRefillAfter", "BattleRefillArrow",
                   "BattleRefillAccept", "BattleRefillDecline"], "box_index": 5,
    }} and nodes["BattleRefillDecline"]["recognition"]["param"]["roi"] == [180, 856, 160, 54],
            "补充能量弹窗只能点左侧取消")
    for name, target in (("FlowRetryFirst", "FlowRetrySecond"), ("FlowRetrySecond", "FlowTransitionFailed"),
                         ("FlowTransitionFailed", "")):
        node = nodes[name]
        require(node.get("action") == {"type": "Custom", "param": {"custom_action": "Flow.Recover"}}
                and not node.get("next") and node.get("on_error") == ([target] if target else []),
                f"{name} 重试策略已变化")
    for name, target in (("FlowReenterFirst", "FlowRetrySecond"), ("FlowReenterSecond", "FlowTransitionFailed")):
        node = nodes[name]
        require(node.get("action") == {"type": "Click", "param": {"target_method": "Center"}}
                and node.get("enabled") is False and not node.get("next") and node.get("on_error") == [target],
                f"{name} 不应默认发出动作")
    extended = bool(set(entries).intersection(EXTRA_ENTRIES.values()))
    if extended or "QuestRewards" in entries:
        check_claim_guards(nodes, extended)
    if "QuestRewards" in entries or "QuestDailyEnergy" in entries:
        check_rewards(nodes)
    if "CheckHomepage_Energy" in entries:
        check_energy(nodes)
    if "CheckHomepage_Gacha" in entries:
        require(nodes["CheckHomepage_Gacha"]["next"] == [
            "[JumpBack]TaskStartHome", "CloseGachaResult", "GachaReveal", "GachaInspect", "IntoGacha",
            "[JumpBack]BackToHomepage_Template",
        ] and nodes["GachaInspect"]["next"] == ["GachaTicketOnly", "ClickFreeGacha"],
                "每日单抽须直接从游戏核实免费状态，先排除券价")
        for key, checks in (
            ("GachaRegularSingle", ["GachaPageReady", "GachaRegularPool", "GachaSingleMark"]),
            ("GachaTicketOnly", ["GachaRegularSingle", "GachaTicketPrice"]),
            ("GachaDrawConfirmed", ["GachaTicketOnly"]),
        ):
            require(nodes[key]["recognition"] == {"type": "And", "param": {"all_of": checks, "box_index": 0}},
                    f"{key} 须核对常驻单抽和价格")
        for key in ("GachaTicketOnly", "GachaDrawConfirmed"):
            require(nodes[key]["next"] == ["CheckHomepage_Template"] and "on_error" not in nodes[key],
                    f"{key} 需券时只允许回主页")
        for key, checks, index, targets in (
            ("ClickFreeGacha", ["GachaRegularSingle", "GachaFreeBadge", "GachaFreeText"], 2,
             ["CloseGachaResult", "GachaReveal"]),
            ("GachaReveal", ["GachaDoorPlate", "GachaHangingSign", "GachaTouchGlow"], 2, ["CloseGachaResult"]),
            ("CloseGachaResult", ["GachaResultReady"], 0, ["GachaDrawConfirmed"]),
        ):
            node = nodes[key]
            require(node.get("max_hit") == 1 and node.get("next") == targets and node["recognition"] == {
                "type": "And", "param": {"all_of": checks, "box_index": index},
            }, f"{key} 的单次免费召唤保护已变化")
        require(nodes["GachaResultReady"]["recognition"] == {"type": "And", "param": {
            "all_of": ["GachaResultOne", "GachaResultTen", "GachaCloseEdge", "GachaCloseFill"], "box_index": 3,
        }} and nodes["GachaCloseFill"]["recognition"]["param"]["roi"] == [283, 1188, 153, 46]
                and nodes["GachaTouchGlow"]["recognition"]["param"]["roi"] == [232, 1011, 254, 92],
                "召唤结果只能点触摸提示与底部关闭")
    if "SessionDaily" in entries:
        for key, guards, box in (
            ("SessionOpen", ["AtHomepage_Template", "SessionHomeLink"], 1),
            ("SessionBackToList", ["SessionRoomReady", "NavBack"], 1),
            ("SessionClaim", ["SessionListReady", "WorkGoldLeft", "WorkGoldRight", "WorkGoldFill"], 3),
            ("SessionClaimResult", ["SessionResult", "SessionDimFilm"], 0),
        ):
            require(nodes[key].get("max_hit") == 1 and nodes[key]["recognition"] == {
                "type": "And", "param": {"all_of": guards, "box_index": box},
            }, f"{key} 的点击条件已变化")
        for key, checks, index, limit in (
            ("SessionDeclineMemory", ["SessionNoticeBase", "SessionMemoryConfirm", "SessionMemoryCancel",
                                      "SessionMemoryText"], 2, 3),
            ("SessionDismissLevel", ["SessionNoticeBase", "SessionLevelFill", "SessionLevelText"], 1, 5),
        ):
            require(nodes[key].get("max_hit") == limit and nodes[key]["recognition"] == {
                "type": "And", "param": {"all_of": checks, "box_index": index},
            }, f"{key} 弹窗确认条件有变化")
        require(nodes["WorkGoldFill"]["recognition"]["param"]["roi"] == [376, 1188, 153, 46],
                "培欲结算必须使用右侧领取区域")
    require("DailyMarketBuyClick" in nodes, "付费禁用目标缺失")
    config = nodes["DailyMarketConfig"]["attach"]
    fields(config, {"page_node", "grid_roi", "badge_roi", "ocr_threshold", "allow_scroll",
                    "buy_discount", "buy_coin", "pool", "discount_pick", "coin_pick"}, "市集参数")
    require(config["page_node"] == "DailyMarketPageReady", "市集页面判据已变化")
    require(nodes["DailyMarketPick"]["attach"] == {"carrier": "DailyMarketConfig"}, "市集参数来源已变化")
    require(nodes["DailyMarketPick"]["recognition"] ==
            {"type": "Custom", "param": {"custom_recognition": "DailyMarket.Pick"}}, "市集选品识别已变化")
    require(nodes["DailyMarketBuyFreeClick"]["recognition"] == {"type": "And", "param": {
        "all_of": ["DailyMarketBuyButton", "DailyMarketFreePrice", "DailyMarketZeroText"]
    }} and nodes["DailyMarketZeroText"]["recognition"]["param"]["expected"] == ["^0$"], "市集零价校验已变化")
    require(nodes["DailyMarketBuyButton"]["recognition"] == {"type": "And", "param": {
        "all_of": ["MarketPurchaseDialog", "DailyMarketBuyLeft", "DailyMarketBuyRight", "DailyMarketBuyFill"],
        "box_index": 3,
    }} and nodes["DailyMarketBuyFill"]["recognition"]["param"]["roi"] == [383, 786, 153, 46],
            "市集确认按钮或点击区域已变化")
    receipt = nodes["QuestCloseReward"]
    require(receipt.get("next") == ["[Anchor]QuestAfterClaim"] and receipt.get("max_hit") == 4
            and receipt["recognition"] == {"type": "And", "param": {
                "all_of": ["RewardPopupVisible_Template"], "box_index": 0,
            }}, "领取后必须先确认收据，再返回原页面")
    # PickAction 还会用 override_next 跳到静态 next 中看不到的动作。
    pending = entries + ["DailyMarketSwipe", "DailyMarketHideSoldRestore", "DailyMarketBuyFreeClick"]
    actions, seen = reviewed_actions(), set()
    if "WorkAuto" in entries:
        submit = nodes["DispatchSubmit"]
        require(submit.get("max_hit") == 5 and submit.get("enabled") is True and submit["recognition"] == {
            "type": "Custom", "param": {"custom_recognition": "Work.View"}} and submit.get("next") == ["DispatchScan"],
            "派遣必须复核满队并回到列表核实结果")
        require(nodes["WorkAuto"]["next"] == ["[JumpBack]TaskStartHome", "WorkAutoOpen",
                                                "[JumpBack]BackToHomepage_Template"]
                and nodes["WorkAutoOpen"]["next"] == ["WorkAutoInspect"]
                and nodes["WorkAutoInspect"]["next"] == ["WorkAutoClaim", "WorkBoardCleared", "WorkDispatch"]
                and nodes["WorkAutoAfterReceipt"]["next"] == ["WorkBoardCleared", "WorkDispatch"],
                "打工必须先核查产出，领取后留在原列表")
        start = nodes["WorkDispatch"]
        require(start["recognition"] == {"type": "And", "param": {"all_of": ["WorkClaimDone"], "box_index": 0}}
                and start.get("next") == ["DispatchScan"] and start.get("max_hit") == 1
                and nodes["WorkClaimDone"]["recognition"] == {"type": "And", "param": {
                    "all_of": ["WorkPageReady", "WorkGrayLeft", "WorkGrayRight", "WorkGrayFill"], "box_index": 0}},
                "必须在领取灰态下开始且只初始化一次打工")
        for key in ("DispatchScan", "DispatchEmpty", "DispatchFilled"):
            require(nodes[key]["attach"]["routes"] == nodes[key]["next"], "打工分支与许可范围不一致")
    while pending:
        name = pending.pop()
        require(not name.startswith("Once") and name != "DailyOnce", "免费任务禁止进入旧档案或记录分支")
        if name in seen:
            continue
        seen.add(name)
        if name.startswith(("Work", "Dispatch")):
            require("WorkAuto" in entries and name in WORK_NODES, f"未知打工节点 {name}")
        if name.startswith("Session"):
            require("SessionDaily" in entries and name in SESSION_CLAIMS, f"禁止培欲非领取节点 {name}")
        if name.startswith("Guild"):
            require(extended, f"原免费预设不可进入扩展节点 {name}")
        if name.startswith(("QuestEvent", "Pass", "MonthPass")):
            require("QuestRewards" in entries, f"{name} 必须通过领取奖励进入")
        node = nodes[name]
        if name in CLAIM_RETURNS:
            after = CLAIM_RETURNS[name]
            require(node.get("anchor") == {"QuestAfterClaim": after}
                    and node.get("next") == ["QuestCloseReward"] and node.get("max_hit") == 1
                    and "on_error" not in node, f"{name} 的单次领取或收据返回页已变化")
            pending.append(after)
        elif name in ANCHORS:
            require(node.get("anchor") == ANCHORS[name], f"{name} 的领奖返回页已变化")
            pending.extend(ANCHORS[name].values())
        else:
            require("anchor" not in node, f"{name} 未经审查的锚点")
        fields(node, {"$__mpe_code", "action", "anchor", "attach", "desc", "enabled", "focus", "max_hit", "next",
                      "on_error", "post_delay", "post_wait_freezes", "pre_delay", "pre_wait_freezes",
                      "rate_limit", "recognition", "timeout"} | ({"inverse"} if name == "PassNoAlerts" else set()), name)
        require(name not in BLOCKED_NODES
                and node.get("action") == actions.get(name),
                f"未经审查的动作 {name}")
        for key in ("next", "on_error"):
            for target in node.get(key, []):
                require(isinstance(target, str), f"{name} 跳转配置已变化")
                # 只跳过入口处被 PI 显式关闭、并在每步执行前再次强制禁用的房间分支。
                if name == "SessionDaily" and key == "next" and target in SESSION_GATES:
                    continue
                if name == "DispatchScan" and key == "next" and target == "WorkAutoMatch":
                    continue  # 每一步都禁用一键与确认。
                if key == "next" and target == ANCHOR_READERS.get(name):
                    continue  # 仅允许固定调用者。每个绑定点的目标已加入检查，未绑定的边由框架跳过。
                literal = target.removeprefix("[JumpBack]")
                require(not literal.startswith("[Anchor]"), f"{name} 包含未经审查的动态跳转")
                if literal == "QuestCloseReward":
                    require(name in CLAIM_RETURNS and key == "next", f"未经审查的领奖调用 {name}")
                if literal == "PassReceipt":
                    require(name in ("PassUpperClaim", "PassLowerClaim") and key == "next",
                            f"未经审查的月卡调用 {name}")
                pending.append(literal)


def load_plan(name: str, *, assets: Path = ASSETS) -> list[dict]:
    pipeline = assets / "resource/base/pipeline"
    defaults = read_json(pipeline.parent / "default_pipeline.json")
    require(defaults["Default"].get("on_error") == ["FlowRetryFirst"], "默认的错误处理入口已变化")
    require("action" not in defaults["Default"] and defaults["Click"]["action"] ==
            {"type": "Click", "param": {"target": True}}, "默认动作已变化")
    nodes = unique((key, node) for path in sorted(pipeline.rglob("*"))
                   if path.suffix in (".json", ".jsonc")
                   for key, node in read_json(path).items() if not key.startswith("$"))
    return build_plan(read_json(assets / "interface.json"), name, nodes)


def reward_summary(entry: str, nodes: list[str]) -> dict:
    """只报告实际观察到的弹窗和后置状态，避免把回主页当成领取凭证。"""
    confirmed, observations = [], []

    def observed(*sequence: str) -> bool:
        trace = iter(nodes)
        return all(key in trace for key in sequence)

    if entry == "QuestRewards":
        # 每页都可能出现同名的关闭收据节点，只在本页的执行区间内找。
        starts = [i for i, node in enumerate(nodes) if node in PHASES]
        for start, end in zip(starts, [*starts[1:], len(nodes)]):
            part = reward_summary(nodes[start], nodes[start:end])
            confirmed.extend(part["confirmed"])
            period = {"QuestDaily": "每日", "QuestWeekly": "每周"}.get(nodes[start], "")
            observations.extend(period + s if s.startswith("活跃度") else s for s in part["observations"])
    elif entry == "QuestDailyEnergy":
        part = reward_summary("QuestDaily", nodes)
        confirmed.extend(part["confirmed"])
        observations.extend(part["observations"])
        if "QuestEnergyAlready" in nodes:
            observations.append("每日任务体力已领")
        elif "QuestEnergyBelow" in nodes:
            observations.append("每日活跃度未满 20")
        elif "QuestEnergyReceived" in nodes and "日活跃度 20 档宝箱" in confirmed:
            observations.append("已领 20 体力，游戏同时结算其他已解锁的宝箱")
    elif entry == "MonthPass":
        # 上、下卡共用弹层。切到下一张卡后，收据不能补记到上一张。
        starts = [i for i, n in enumerate(nodes) if n in ("PassUpperClaim", "PassLowerClaim")]
        for start, end in zip(starts, [*starts[1:], len(nodes)]):
            kind = nodes[start].removesuffix("Claim")
            label = "上方月卡" if kind == "PassUpper" else "下方月卡"
            segment = iter(nodes[start:end])
            if "PassReceipt" in segment and kind + "After" in segment:
                confirmed.append(label)
            else:
                observations.append(label + "已点击，未确认领取结果")
        if not starts and ("PassBothDone" in nodes or "PassExit" in nodes):
            observations.append("月卡当前无可领项目")
    elif entry == "Startup":
        if observed("DailyLoginReward", "RewardPopupClose_Daily"):
            confirmed.append("每日签到")
        if observed("EventLoginReward", "RewardPopupClose_Event"):
            confirmed.append("限时登录奖励")
        observations.append("已确认主页")
    elif entry == "CheckHomepage_Energy":
        # 同一份体力可能同时出现奖励弹窗和掷骰结果。凭据只归给最近一次提交，不能重复计数。
        methods = {"RollSausageEnergy": "掷骰体力", "ClickGetEnergy": "固定体力"}
        pending = None
        for node in nodes:
            if node in methods:
                pending = methods[node]
            elif pending and node in ("SausageRewardClose", "RewardPopupClose_Template", "SausageResultReturn"):
                confirmed.append(("额外" if confirmed else "") + pending)
                pending = None
            elif node in ("SausageInspect", "SausageClosed", "CheckHomepage_Template"):
                pending = None
        if "SausageEntryUnavailable" in nodes:
            observations.append("本次未见体力入口")
        elif "SausageClosed" in nodes:
            observations.append("柜台已无可领取体力")
    elif entry == "CheckHomepage_Gacha":
        if observed("ClickFreeGacha", "CloseGachaResult", "GachaDrawConfirmed"):
            confirmed.append("常驻免费单抽")
        elif observed("CloseGachaResult", "GachaDrawConfirmed"):
            observations.append("已收尾先前的召唤")
        elif "GachaTicketOnly" in nodes:
            observations.append("今日已抽取，单抽需券，本次跳过")
    elif entry == "DailyMarket":
        if observed("DailyMarketBuyFreeClick", "DailyMarketRewardClose"):
            confirmed.append("市集免费商品")
        elif "DailyMarketBuyFreeClick" in nodes:
            observations.append("已点击免费购买，未确认奖励弹窗")
        else:
            observations.append("本次未点击免费购买")
    else:
        claims = {
            "CheckHomepage_Mail": ("GetMailReward", "RewardPopupClose_Template", "MailNothingToClaim", "邮件"),
            "GuildDailyRewards": ("GuildClaim", "QuestCloseReward", "GuildClaimDone", "公会任务"),
            "WorkAuto": ("WorkAutoClaim", "QuestCloseReward", "WorkAutoAfterReceipt", "打工产出"),
            "SessionDaily": ("SessionClaim", "SessionClaimResult", "SessionDone", "培欲放置"),
            **{name: (name + "Claim", "QuestCloseReward", name + "Done", label) for name, label in (
                ("QuestDaily", "每日任务"), ("QuestWeekly", "每周任务"),
                ("QuestEvent", "活动任务"), ("QuestMilestones", "里程碑"),
            )},
        }
        if observed("GuildSignConfirm", "GuildOpenQuests"):
            confirmed.append("公会签到")
        if entry == "WorkAuto":
            attempts = nodes.count("DispatchSubmit")
            if "DispatchFinish" in nodes:
                if "WorkBoardCleared" in nodes:
                    observations.append("今日打工列表已清空")
                else:
                    observations.append(f"打工检查结束，逐项提交 {attempts} 次")
            elif "DispatchShortfall" in nodes:
                observations.append("没有可确认的候选，在岗数量未达到目标")
            elif attempts:
                observations.append(f"已尝试逐项派遣 {attempts} 次，未确认最终在岗数量")
        if entry in claims:
            click, popup, done, label = claims[entry]
            # WorkAutoAfterReceipt 是锚点的路由节点。必须再次看到列表灰键或空列表。
            settled = (any(observed(click, popup, done, page) for page in ("WorkDispatch", "WorkBoardCleared"))
                       if entry == "WorkAuto" else observed(click, popup, done))
            if settled:
                confirmed.append(label)
            elif entry == "WorkAuto" and observed(click, popup):
                observations.append("已识别打工奖励弹窗，未确认收尾")
            elif click in nodes:
                observations.append(f"{label}已点击，未确认奖励弹窗")
            elif done in nodes:
                observations.append(f"{label}当前无可领项目")
        for name in nodes:
            if match := re.fullmatch(r"Quest(Daily|Weekly)Chest(\d+)Confirmed", name):
                prefix = name.removesuffix("Confirmed")
                if observed(prefix, prefix + "Reward", f"Quest{match[1]}ChestClose", name):
                    period = "日" if match[1] == "Daily" else "周"
                    confirmed.append(f"{period}活跃度 {match[2]} 档宝箱")
        if entry + "FinalClaimed" in nodes:
            observations.append("活跃度末档已领")
            if entry == "QuestDaily":
                observations.append("每日已完成，其他任务可选")
        elif entry + "FinalLocked" in nodes:
            observations.append("活跃度末档未达标")
        elif "QuestActivityUnverified" in nodes:
            observations.append("活跃度状态未确认")
    return {"confirmed": confirmed, "observations": observations}


def work_visits(nodes: list[str]) -> list[int]:
    """保留起点回家的自由，只约束进入打工之后。每个返回值对应一轮新建表。"""
    require(nodes[:1] == ["WorkAuto"] and nodes[-1:] == ["AtHomepage_Template"], "入口或收尾不符")
    for name in ("WorkAutoOpen", "WorkAutoInspect", "DispatchFinish"):
        require(nodes.count(name) == 1, f"{name} 缺失或重复")
    start, end = nodes.index("WorkAutoOpen"), nodes.index("DispatchFinish")
    visit = nodes[start:end + 1]
    require(nodes[:start].count("TaskStartHome") == 1 and "AtHomepage_Template" in nodes[:start],
            "进入打工前未确认主页")
    inspect = nodes.index("WorkAutoInspect")
    require(start < inspect < end, "未确认打工页")
    # 入口点击丢失时没有进过列表。只有仍匹配主页定位针的复按能夹在这两步之间。
    opening = [name for name in nodes[start + 1:inspect] if name]
    for suffix in ("First", "Second"):
        if not opening or opening[0] != "FlowRetry" + suffix:
            break
        opening.pop(0)
        if opening and opening[0] == "FlowReenter" + suffix:
            opening.pop(0)
    require(not opening, "打工进页前出现额外动作或异常复按")
    require(not any(name.startswith("FlowReenter") for name in nodes[inspect:end]),
            "不允许复按领取或派遣")
    require(not {"DispatchHome", "DispatchNickname", "DispatchIdentity", "TaskStartHome", "AtHomepage_Template",
                 "NavGoHome", "NavReturn", "CheckHomepage_Template", "BackToHomepage_Template"}.intersection(visit),
            "打工途中离开列表或进入旧身份分支")
    require(sum(name in ("NavReturn", "NavGoHome") for name in nodes[end:]) == 1, "收尾没有正常返回")
    require(all(start <= i <= end for i, n in enumerate(nodes) if i and n.startswith(("Work", "Dispatch"))),
            "列表之外出现打工操作")
    chain = ["WorkAutoClaim", "QuestCloseReward", "WorkAutoAfterReceipt"]
    actions = [n for n in visit if n in (*chain, "WorkDispatch", "WorkBoardCleared")]
    stop = "WorkBoardCleared" if "WorkBoardCleared" in visit else "WorkDispatch"
    require(actions in ([stop], [*chain, stop]), "领取或收据顺序不符")
    check = nodes.index(stop, start)
    require(not any(name.startswith("Dispatch") or name in {"WorkAutoMatch", "WorkAutoConfirm", "WorkAutoSent"}
                    for name in nodes[start:check]), "确认领取状态前已操作派遣")
    require("DispatchShortfall" not in visit, "缺额不能计为完成")
    submissions = [i for i, name in enumerate(nodes) if name in ("DispatchSubmit", "WorkAutoConfirm")]
    require(all(check < i < end for i in submissions), "未先领取或未确认列表就已提交")
    if stop == "WorkBoardCleared":
        require(not any(n.startswith(("Work", "Dispatch")) for n in nodes[check + 1:end]),
                "空列表仍发生派遣")
        return []
    rounds = [check, *submissions]
    for begin, finish in zip(rounds, [*submissions, end], strict=True):
        require("DispatchScan" in nodes[begin+1:finish], "没有完成初次建表或派遣后的重扫")
    return rounds


def device_report(stdout: str) -> dict:
    """设备驱动和 Custom 的日志可出现在报告两侧。只有唯一一份结构完整的报告才可继续。"""
    reports = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{") or not ('"address"' in line or '"entry"' in line):
            continue
        data = json.loads(line, object_pairs_hook=unique)
        if isinstance(data, dict) and ("address" in data or "entry" in data):
            reports.append(data)
    require(len(reports) == 1, f"设备报告数量异常，期望 1 份，实际 {len(reports)} 份")
    return reports[0]


def run_step(step: dict, address: str, frames: Path | None = None) -> dict:
    entry = step["entry"]
    # 参数数组直接交给 Python，不经过 PowerShell 的字符串转义或命令拼接。
    cmd = [sys.executable, "-X", "utf8", str(ROOT / "tools/device.py"), "--address", address,
           "run", entry, "--override", json.dumps(step["override"], ensure_ascii=False)]
    # 长列表可能需要多轮试编队及全表回读。增加整项时限，任何单步卡住仍按原规则停止。
    task_timeout = 900 if entry == "WorkAuto" else 360
    if entry == "WorkAuto":
        cmd.extend(["--timeout", str(task_timeout)])
    if frames is not None:
        cmd.extend(["--frames", str(frames), "--save", str(frames.with_suffix(".png"))])
    try:
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=task_timeout + 60)
    except subprocess.TimeoutExpired:
        return {"status": "failed", "error": "设备进程超时，需人工核对设备", "stop_confirmed": False}
    except OSError as exc:
        return {"status": "failed", "error": type(exc).__name__}
    result = {"status": "failed", "exit_code": proc.returncode}
    try:
        data = device_report(proc.stdout)
        require(data["entry"] == entry and data["address"] == address, "回放入口或设备地址不符")
        nodes = data["nodes"]
        result.update(nodes=nodes, elapsed=data.get("elapsed"), device_status=data["status"])
        for key in ("transition", "session", "activity", "month_pass", "frames", "frame_warning", "notices"):
            if key in data:
                result[key] = data[key]
        if frames is not None:
            result["frame_dir"] = frames.name
        if "stop_confirmed" in data:
            result["stop_confirmed"] = data["stop_confirmed"]
        require(isinstance(nodes, list) and nodes and nodes[0] == entry, "缺少入口执行记录")
        terminal = "Main" if entry == "Startup" else "AtHomepage_Template"
        require(not BLOCKED_NODES.intersection(nodes), "付费保护异常")
        require(all(isinstance(n, str) and (not n.startswith("Session")
                    or (entry == "SessionDaily" and n in SESSION_CLAIMS)) for n in nodes),
                "出现培欲非领取节点")
        require(all(isinstance(n, str) and (not n.startswith(("Work", "Dispatch"))
                    or (entry == "WorkAuto" and n in WORK_NODES)) for n in nodes),
                "打工节点出现在未授权任务中")
        if entry == "WorkAuto":
            require(nodes.count("WorkAutoOpen") <= 1 and nodes.count("WorkDispatch") <= 1
                    and nodes.count("WorkAutoClaim") <= 1, "打工重复进入、初始化或领取")
            require(nodes.count("DispatchSubmit") <= 5, "派遣提交次数超过目标")
            if "DispatchSubmit" in nodes:
                require("WorkDispatch" in nodes and nodes.index("WorkDispatch") < nodes.index("DispatchSubmit"),
                        "打工未先核实领取状态")
        # 进程正常收到了当前任务的失败终态才允许下一项接手。失联、错设备或停止未确认必须中断。
        if proc.returncode == 1 and (
            (data["status"] == "failed" and nodes[-1] in ("FlowTransitionFailed", "DispatchShortfall"))
            or (data["status"] == "timeout" and data.get("stop_confirmed") is True)
        ):
            last = next((n for n in reversed(nodes) if n and not n.startswith("Flow")), entry)
            result.update(status="skipped", error=f"{entry} 在 {last} 后未进入下一步，已跳过当前任务")
            if entry in ("WorkAuto", "QuestRewards"):
                # 后续页停滞不能抹掉已核实的报酬或奖励。
                result["rewards"] = reward_summary(entry, nodes)
                if last == "DispatchShortfall":
                    result["error"] = "自动打工未补足目标数量，已跳过当前任务"
            return result
        require(proc.returncode == 0 and data["status"] == "succeeded",
                f"device.py {data['status']} (退出码 {proc.returncode})")
        require(nodes[-1] == terminal and "FlowTransitionFailed" not in nodes, "结束节点异常")
        if entry == "WorkAuto":
            work_visits(nodes)
        result["rewards"] = reward_summary(entry, nodes)
        result["status"] = "succeeded"
    except (ValueError, IndexError, KeyError, TypeError) as exc:
        result["error"] = str(exc)
        if proc.stderr:
            result["stderr"] = proc.stderr.strip()[-500:]
    return result


def execute(name: str, plan: list[dict], address: str, path: Path, frames_root: Path | None = None) -> int:
    report = {"preset": name, "address": address, "total": len(plan), "steps": [], "skipped": []}
    if frames_root is not None:
        require(not path.exists(), f"报告已存在 {path}")
        require(path.resolve() != frames_root.resolve(), "报告与截图目录不能重名")
        frames_root.mkdir(parents=True, exist_ok=False)
        report["frames_root"] = str(frames_root)
    path.parent.mkdir(exist_ok=True, parents=True)
    # 执行前先确保报告可写。保留已完成的部分，不覆盖已有证据。
    with path.open("x", encoding="utf-8") as output:
        print(f"报告 {path}", file=sys.stderr, flush=True)
        for index, step in enumerate(plan, 1):
            print(f"回放 {step['name']} ({step['entry']})", file=sys.stderr, flush=True)
            frames = frames_root / f"{index:02d}-{step['entry']}" if frames_root is not None else None
            result = run_step(step, address, frames)
            if rewards := result.get("rewards"):
                received = "、".join(rewards["confirmed"])
                if received:
                    print(f"已确认 {received}", file=sys.stderr, flush=True)
                for status in rewards["observations"]:
                    print(status, file=sys.stderr, flush=True)
            report["steps"].append({"entry": step["entry"], "options": step["options"], **result})
            if result["status"] == "skipped":
                report["skipped"].append(step["entry"])
                print(result["error"], file=sys.stderr, flush=True)
            report["status"] = result["status"]
            if result["status"] != "failed":
                report["status"] = "partial" if report["skipped"] else "succeeded"
                if len(report["steps"]) < len(plan):
                    report["status"] = "running"
            output.seek(0)
            json.dump(report, output, ensure_ascii=False, indent=2)
            output.truncate()
            output.flush()
            if result["status"] == "failed":
                break
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["status"] == "succeeded" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MAAXXL 日常回放，扩展日常含派遣，默认只打印计划", allow_abbrev=False)
    parser.add_argument("preset", choices=PRESETS, nargs="?", default="免费日常")
    parser.add_argument("--execute", action="store_true", help="逐项执行，转场重试耗尽后跳过该项，失联或保护异常则停止")
    parser.add_argument("--address", help="ADB 设备地址，执行时必填")
    parser.add_argument("--report", type=Path, help="新建 JSON 报告文件，默认写入 debug/")
    parser.add_argument("--frames", type=Path, help="新建目录，按任务保存识别帧及结束截图，仅用于短程诊断")
    args = parser.parse_args(argv)
    if args.execute and (not args.address or not args.address.strip() or args.address.startswith("-")):
        parser.error("--execute 必须提供 --address")
    try:
        plan = load_plan(args.preset)
        if not args.execute:
            print(json.dumps({"preset": args.preset, "execute": False, "steps": plan}, ensure_ascii=False, indent=2))
            return 0
        path = args.report or ROOT / "debug" / f"preset-{datetime.now():%Y%m%d-%H%M%S-%f}.json"
        return execute(args.preset, plan, args.address, path, args.frames)
    except (ValueError, KeyError, OSError, TypeError, AttributeError) as exc:
        parser.error(f"停止回放，{exc}")


if __name__ == "__main__":
    raise SystemExit(main())

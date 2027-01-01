"""复核静态点选取、实机记录和实际配置。默认只用 OpenCV，加 --native 逐页离线运行。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from tools.measure.stability_inventory import BASE, EVIDENCE, ROOT, inventory
from tools.pipeline_nodes import read_json

SOURCE = EVIDENCE / "stability-20261230"
DAILY = EVIDENCE / "daily-20261227"
STORY = EVIDENCE / "story-daily-20261227"
ROUTINE = EVIDENCE / "routines-20261228"
GUILD = EVIDENCE / "guild-20261229"
NAV = EVIDENCE / "navigation-20261226"
TRIAL = EVIDENCE / "assistant-20261226"
REFRESH = EVIDENCE / "refresh-20261227"


def pages():
    """只列原始帧。选人、打工、调整数量和结算不应意外进入慢路径。"""
    frames = {
        "CheckIfAtBattleLevel_Auto_Battle_Only": NAV / "11-prepare.png",
        "CheckIsBattle_Auto_Main_Story": NAV / "11-prepare.png",
        "CheckIsBattle_Auto_Event_Story": NAV / "26-event-prepare.png",
        "EnergyEnough_Daily_Event_Battle": NAV / "11-prepare.png",
        "BattleTrialClimbReady": TRIAL / "39-trial-prep.png",
        "StoryPotionWait": EVIDENCE / "event-i18n-20261227/65-cn-refill-other.png",
        "TrialClimbInspect": EVIDENCE / "progression-20261231/07-mountain.png",
        "TowerReady": EVIDENCE / "tower-20261227/14-two-floors-frames/004-TowerReady.png",
        "ExpeditionInspect": EVIDENCE / "explore-20261227/27-expedition-final-frames/006-ExpeditionInspect.png",
        "ExpeditionFloorLoaded": EVIDENCE / "explore-20261227/27-expedition-final-frames/009-ExpeditionReady.png",
        "ExpeditionBoxes": EVIDENCE / "explore-20261227/25-reward-40-frames/002-ExpeditionBoxes.png",
        "EventFarmMode": DAILY / "04-event-prepare.png",
        "EventFarmInspect": DAILY / "09-event-one.png",
        "BattleWorkshopSelect": TRIAL / "23-workshop.png",
        "BattleGymSelect": TRIAL / "28-gym.png",
        "BattleWorkshopReady": TRIAL / "25-workshop-prepare.png",
        "BattleGymReady": TRIAL / "30-gym-prepare.png",
        "StoryNormalReady": STORY / "17-normal-prepare.png",
        "StoryHardReady": STORY / "12-hard-prepare.png",
        "StoryHardInspect": STORY / "57-hard-sweep-preview.png",
        "SweepInspect": STORY / "18-normal-confirm.png",
        "MaterialGymInspect": REFRESH / "27-gym-sweep.png",
        "MaterialWorkshopInspect": REFRESH / "24-workshop-sweep.png",
        "SessionDailyDecide": DAILY / "21-card-room.png",
        "SessionXPDecide": DAILY / "36-zero.png",
        "SessionAfterVoucher": DAILY / "53-full-room-one.png",
        "SessionDailyInspectExchange": DAILY / "50-play-add.png",
        "SessionXPInspectExchange": DAILY / "50-play-add.png",
        "DailyMarketPageReady": SOURCE / "13-market-free-frames/006-DailyMarketPageReady.png",
        "WorkMarketPageReady": SOURCE / "12-workmarket-preview-frames/007-WorkMarketPageReady.png",
        "MarketPanelReady": NAV / "03-free-panel.png",
        "EssenceMarketPageReady": EVIDENCE / "market-20261230/06-essence-list.png",
        "EventMarketPageReady": EVIDENCE / "event-market-20261231/entered.png",
        "MarketRefreshPrompt": EVIDENCE / "market-20261230/09-essence-refresh.png",
        "MarketRefreshReturned": EVIDENCE / "market-20261230/08-essence-back.png",
        "MailInspect": SOURCE / "07-mail-frames/006-MailInspect.png",
        "SausageInspect": SOURCE / "08-energy-frames/006-SausageInspect.png",
        "GachaInspect": SOURCE / "09-free-gacha-frames/006-GachaInspect.png",
        "WorkQuotaPage": EVIDENCE / "work-income-20261229/08-basic-month.png",
        "GuildGiftLobbyLoaded": EVIDENCE / "wishes-20270101/37-guild.png",
        "GuildGiftListLoaded": EVIDENCE / "wishes-20270101/01-start.png",
        "GuildGiftPanelLoaded": EVIDENCE / "wishes-20270101/02-member.png",
        "BellShelfLoaded": EVIDENCE / "wishes-20270101/20-limited.png",
        "BellPanelLoaded": EVIDENCE / "wishes-20270101/21-free.png",
        "QuestEventSecondInspect": EVIDENCE / "wishes-20270101/32-second.png",
        "GuildSignLoaded": REFRESH / "10-latest.png",
        "GuildLobbyLoaded": GUILD / "03-lobby.png",
        "GuildPoolCardLoaded": GUILD / "04-wish.png",
        "GuildDoorLoaded": GUILD / "16-return.png",
        "GuildEscapePageLoaded": GUILD / "17-escape.png",
        "GuildQuestsTargetLoaded": GUILD / "24-back.png",
        "GuildPoolLoaded": GUILD / "05-pool-panel.png",
        "GuildEscapeLoaded": GUILD / "18-escape-panel.png",
        "GuildInspect": GUILD / "34-guild-complete-frames/015-GuildInspect.png",
    }
    for name in ("009-QuestDailyInspect", "015-QuestWeeklyInspect", "021-QuestMilestonesInspect",
                 "029-PassPage", "041-QuestEventInspect"):
        frames[name[4:]] = SOURCE / f"11-quest-rewards-frames/{name}.png"
    return frames


def strict_waits():
    return {row["node"]: row["checked"] for row in inventory(True)["rows"] if "checked" in row}


def read(path):
    import cv2
    import numpy as np

    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[:2] != (1280, 720):
        raise ValueError(str(path))
    return image


def crop(image, region):
    x, y, width, height = region
    return image[y:y+height, x:x+width]


def score(before, after, rect):
    import cv2

    return round(float(cv2.matchTemplate(crop(before, rect), crop(after, rect), cv2.TM_CCOEFF_NORMED)[0, 0]), 6)


def home():
    """用既有主页锚点求模板在画面中的实际内部位置，并评估相同页面的动态干扰。"""
    import cv2

    nodes = read_json(BASE / "pipeline/infra/mainpage.json")
    start, end = (read(SOURCE / f"{name}-last.png") for name in ("05-startup-pilot", "06-home-inside"))
    result = {}
    for name in ("MainPage_Template", "NavDrink"):
        param = nodes[name]["recognition"]["param"]
        roi = param["roi"]
        icon = cv2.imread(str(BASE / "image" / param["template"][0]))
        values = cv2.matchTemplate(crop(start, roi), icon, cv2.TM_CCOEFF_NORMED)
        _, match, _, (x, y) = cv2.minMaxLoc(values)
        inner = [x + roi[0], y + roi[1], icon.shape[1], icon.shape[0]]
        result[name] = dict(roi=roi, inner=inner, match=round(match, 5),
                            whole=score(start, end, roi), detail=score(start, end, inner))
    spec = nodes["AtHomepage_Template"]["post_wait_freezes"]
    if spec["target"] != result["NavDrink"]["inner"] or result["NavDrink"]["detail"] < spec["threshold"]:
        raise ValueError("未确认主页饮料图标内部位置")
    return result


def contrasts():
    """实拍两态及显式标注的虹石合成反例。只保留分数，原帧不变。"""
    import cv2

    frames, specs = pages(), strict_waits()
    gem = cv2.imread(str(BASE / "image/daily/market_currency_diamond.png"))
    checks = [
        ("SessionDailyDecide", DAILY / "36-zero.png", [262, 1175, 199, 75]),
        ("SessionDailyDecide", (393, 1200), [262, 1175, 199, 75]),
        ("SessionDailyInspectExchange", (443, 716), [156, 482, 400, 262]),
        ("StoryPotionWait", EVIDENCE / "event-i18n-20261227/64-cn-refill.png", [165, 592, 392, 315]),
        ("StoryHardReady", ROUTINE / "59-hard-red-frames/016-StoryHardShortage.png", [370, 1180, 180, 72]),
        ("EventFarmMode", DAILY / "90-event-low.png", [370, 1180, 180, 72]),
        ("BattleGymReady", ROUTINE / "61-gym-close-frames/003-BattleMaterialStartNoAttempts.png",
         [370, 1180, 180, 72]),
        ("MailInspect", ROUTINE / "35-real-extended-frames/02-CheckHomepage_Mail/007-GetMailReward.png", None),
        ("GuildGiftLobbyLoaded", frames["GuildGiftListLoaded"], None),
        ("GuildGiftListLoaded", EVIDENCE / "wishes-20270101/08-scroll.png", None),
        ("GuildGiftPanelLoaded", EVIDENCE / "wishes-20270101/05-two.png", [116, 555, 490, 283]),
        ("GuildGiftPanelLoaded", EVIDENCE / "wishes-20270101/03-max.png", None),
        ("BellPanelLoaded", EVIDENCE / "wishes-20270101/23-small.png", [115, 494, 491, 311]),
        ("BellPanelLoaded", EVIDENCE / "wishes-20270101/25-simple.png", [115, 494, 491, 311]),
        ("BellShelfLoaded", EVIDENCE / "mall-gift-pack.png", None),
        ("QuestEventSecondInspect", EVIDENCE / "wishes-20270101/31-first.png", None),
        ("GuildLobbyLoaded", REFRESH / "10-latest.png", [186, 228, 87, 86]),
        ("GuildPoolCardLoaded", GUILD / "27-wish-done.png", None),
        ("GuildDoorLoaded", TRIAL / "14-guild.png", None),
        ("GuildEscapePageLoaded", GUILD / "23-escape-done.png", None),
        ("GuildQuestsTargetLoaded", GUILD / "25-quests.png", None),
        ("GuildInspect", TRIAL / "15-guild-quests.png", None),
        ("GachaInspect", REFRESH / "02-morning-frames/04-CheckHomepage_Gacha/004-ClickFreeGacha.png", None),
        ("MarketPanelReady", REFRESH / "02-morning-frames/05-DailyMarket/012-DailyMarketBuyFreeClick.png", None),
    ]
    results = []
    for name, alternate, previous in checks:
        before = read(frames[name])
        if isinstance(alternate, tuple):
            x, y = alternate
            after = before.copy()
            after[y:y+gem.shape[0], x:x+gem.shape[1]] = gem
            source = f"synthetic gem at {x},{y}"
        else:
            after = read(alternate)
            source = alternate.relative_to(EVIDENCE).as_posix()
        spec = specs[name]
        value = score(before, after, spec["target"])
        results.append(dict(node=name, sample=source, target=spec["target"], similarity=value,
                            previous=score(before, after, previous) if previous else None,
                            resets=value < spec["threshold"]))
    return results


def unchanged_controls():
    """相同费用在不同页面、不同舱室之间仍应保持稳定。"""
    frames, specs = pages(), strict_waits()
    checks = (
        ("StoryPotionWait", EVIDENCE / "event-i18n-20261227/68-cn-refill-small-tick.png"),
        ("BattleGymReady", frames["BattleWorkshopReady"]),
        ("BattleGymReady", STORY / "57-hard-sweep-preview-frames/011-StoryHardReady.png"),
        ("EventFarmMode", frames["StoryNormalReady"]),
        ("SessionDailyDecide", DAILY / "53-full-room-one.png"),
        ("SessionXPDecide", DAILY / "75-first-max.png"),
        ("GuildGiftListLoaded", EVIDENCE / "wishes-20270101/04-cancel.png"),
        ("BellShelfLoaded", EVIDENCE / "wishes-20270101/22-back.png"),
        ("QuestEventSecondInspect", EVIDENCE / "discovery-20261226/17-activity-quests.png"),
        ("GuildPoolLoaded", GUILD / "13-pool-ready.png"),
        ("GuildLobbyLoaded", GUILD / "24-back.png"),
        ("GuildSignLoaded", ROUTINE / "35-real-extended-frames/06-GuildDailyRewards.png"),
        ("GuildQuestsTargetLoaded", TRIAL / "14-guild.png"),
        ("GuildEscapeLoaded", GUILD / "21-escape-ready.png"),
    )
    rows = []
    for node, other in checks:
        spec = specs[node]
        value = score(read(frames[node]), read(other), spec["target"])
        rows.append(dict(node=node, sample=other.relative_to(EVIDENCE).as_posix(), target=spec["target"],
                         similarity=value, stable=value >= spec["threshold"]))
    return rows


def visits(folder=SOURCE):
    records = {}
    for path in sorted(folder.glob("[0-9][0-9]-*.json")):
        data = read_json(path)
        if not isinstance(data, dict) or "waits" not in data or "address" not in data:
            continue
        waits = data["waits"]
        records[path.stem] = dict(entry=data["entry"], status=data["status"], seconds=data["elapsed"],
                                  waits=len(waits), elapsed_ms=sum(w["elapsed_ms"] for w in waits),
                                  failed=[w["node"] for w in waits if not w["ok"]])
    return records


def native():
    """截断检查节点的后继，使用原始识别和完整时长，不为尚未采集的操作造结果。"""
    sys.path.insert(0, str(ROOT / "tools"))
    from device import DEFAULT_RESOURCE, WaitEvents, load_bundle, register_agent_customs
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker
    from tools.measure.startup import bind

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    frames, specs = pages(), strict_waits()
    if frames.keys() != specs.keys():
        raise ValueError(frames.keys() ^ specs.keys())
    resource = load_bundle(DEFAULT_RESOURCE)
    assert "Flow.WaitStable" in register_agent_customs(resource)
    controller, tasker = bind(resource, [read(next(iter(frames.values())))])
    sink = WaitEvents()
    rows = []
    # 四个市集共用一份检查，仍逐一回放各自的面板。
    samples = [
        *frames.items(),
        ("MarketPanelReady", EVIDENCE / "work-market-20261226/historical-work-5of5.png"),
        ("MarketPanelReady", EVIDENCE / "market-20261230/07-essence-panel.png"),
        ("MarketPanelReady", EVIDENCE / "event-market-20261231/silver.png"),
    ]
    with sink.monitor(tasker):
        for name, path in samples:
            controller.frame = read(path)
            sink.waits.clear()
            job = tasker.post_task(name, {name: {"next": [], "on_error": []}}).wait()
            waits = list(sink.waits)
            success = bool(job.succeeded and not controller.inputs and len(waits) == 1
                           and waits[0]["ok"] and waits[0]["roi"] == specs[name]["target"]
                           and waits[0]["elapsed_ms"] >= specs[name]["time"])
            row = dict(node=name, source=path.relative_to(EVIDENCE).as_posix(), waits=waits, ok=success)
            rows.append(row)
            print(name, success, file=sys.stderr, flush=True)
        # 面板静止不代表可速通，试炼三人队也不能当成默认要求的满队。
        for name, wrong in (
            ("StoryHardInspect", STORY / "13-hard-sweep-low.png"),
            ("BattleTrialClimbReady", EVIDENCE / "challenge-20261227/40-forest-93-ready.png"),
        ):
            controller.frame = read(wrong)
            sink.waits.clear()
            job = tasker.post_task(name, {name: {"next": [], "timeout": 800, "on_error": []}}).wait()
            rejected = bool(not job.succeeded and not controller.inputs and not sink.waits)
            rows.append(dict(node=name, source=wrong.relative_to(EVIDENCE).as_posix(),
                             negative=True, ok=rejected, waits=list(sink.waits)))
            print(name, "rejects", wrong.name, rejected, file=sys.stderr, flush=True)
        return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.native:
        result = native()
        ok = all(item["ok"] for item in result)
    else:
        result = {"home": home(), "contrasts": contrasts(), "unchanged": unchanged_controls(),
                  "visits": visits()}
        ok = all(item["resets"] for item in result["contrasts"]) and all(
            item["stable"] for item in result["unchanged"])
    body = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.out:
        args.out.write_text(body, encoding="utf8")
    else:
        print(body, end="")
    if not ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()

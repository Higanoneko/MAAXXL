"""从已解压的 ZIP 和 MXU 原始选项回放余下入口。仅接收已有内存控制器，按输入逐帧读图。"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from tools.device import wait_for_task
from tools.node_reports import battle_summary, skip_notices, sweep_summary
from tools.measure.escape import recorded_sweep
from tools.measure.event_list import LAST_STAGE
from tools.measure.progression import main_story_skip_frame
from tools.measure.startup import LoginSlides
from tools.measure.work_visit import current_frames
from tools.package_local_mxu import require
from tools.probe_pipeline import read_frame
from tools.replay.reports import work_visits
from tools.replay.work_round import run_two

from tools.paths import EVIDENCE as E
NAV = E / "navigation-20261226"
TRIAL = E / "assistant-20261226"
D = E / "daily-20261227"
REFRESH = E / "refresh-20261227"
R = E / "routines-20261228"
TOWER = E / "tower-20261227"
EVENT = E / "event-i18n-20261227"
BOSS = {"主线难度": "普通", "主线选关": "指定章节和关卡", "指定主线关卡": {"chapter": "1", "stage": "18"},
        "刷取限制": "手动填写场数", "手填刷取场数": {"runs": "1"}, "日常通关方式": "逐场战斗"}


def frames(directory, *numbers):
    for index in numbers:
        path, = directory.glob(f"{index:03d}-*.png")
        yield path


def event_and_wishes(run):
    """同一客户端按 MXU 默认值串接各入口。合成帧只留在离线控制器中。"""
    from tools.measure.event_replay import sample
    from tools.measure.wishes_replay import HOME, REWARD, has_report, report_frames, shot, sold, stock
    from tools.replay.rewards import five_claims

    # 限定品已齐，兑换和仍在售的高价值商品均为红价，中价值两种自选包仍有货。
    run("event_value_lock", "EventMarket", [
        sample("top", sold=(2, 3, 5), red=(1, 6, 11, 12, 13)),
        sample("bottom", red=(1, 2, 3, 9, 10)), HOME,
    ], counts={"EventMarketDown": 1, "EventMarketOpen": 0, "EventMarketPay": 0})
    run("free_bells", "BellShop", [HOME, shot(18), shot(19), shot(20), shot(21), REWARD, sold(0), HOME],
        counts={"BellPay0": 1, "BellSold0": 1, "BellOpen300": 0, "BellOpen400": 0})
    if has_report():
        # 报错前五笔实际经过奖励弹窗。另一条直接回名单的路径由 wishes_replay 覆盖。
        run("guild_gifts", "GuildGiveWishes", [HOME, shot(37), *report_frames(with_reward=True)],
            counts={"GuildGiftOpen": 2, "GuildGiftSubmit": 2, "GuildGiftReward": 2,
                    "GuildGiftAfterSubmit": 2, "GuildGiftSwipe": 3})
    else:
        remaining = stock(15, (None, 2, None))
        run("guild_gifts", "GuildGiveWishes", [
            HOME, shot(37), shot(1), shot(2), shot(3), REWARD, remaining, remaining, remaining, HOME,
        ], counts={"GuildGiftSubmit": 1, "GuildGiftAfterSubmit": 1, "GuildGiftSwipe": 2})
    run("event_rewards_both", "QuestRewards", five_claims(read_frame),
        counts={"QuestEventClaim": 1, "QuestEventSecondSwitch": 1, "QuestEventSecondClaim": 1, "QuestCloseReward": 5})


def first_clear(run):
    """用客户端原始选项执行首通。拼入实拍二星结算，使每条路径自然停止。"""
    scenes = E / "progression-20261231"
    low = E / "challenge-20261227/33-forest-88-result.png"
    run("main_story_first", "CheckHomepage_Auto_Main_Story",
        [*frames(scenes / "21-main-story-frames", 6, 7, 9, 11, 12, 14, 15, 18, 20), low],
        end="BattleTwoStars", counts={"ClickLatestAvailableLevel": 2, "SkipStoryConfirm": 1,
                                     "StoryRewardGone": 1, "StartBattle_Auto_Main_Story": 1})
    run("event_story_first", "CheckHomepage_Auto_Event_Story",
        [*frames(scenes / "14-event-opening-frames", 7, 8, 9, 10, 12, 13, 15),
         scenes / "14-event-opening.png", scenes / "15-event-list.png",
         *frames(scenes / "16-event-frames", 14, 17, 19), low],
        end="BattleTwoStars", counts={"BattleEventOpenStory": 1, "SkipEventStoryConfirm": 1,
                                     "StoryRewardGone": 1, "BattleEventOpenFight": 1,
                                     "StartBattle_Auto_Event_Story": 2, "NextLevel_Auto_Event_Story": 1})
    run("continuous_story", "CheckIfAtBattleLevel_Auto_Battle_Only",
        [*frames(scenes / "26-event-transition-frames", 34, 37, 38, 40, 41, 44, 46), low],
        end="BattleTwoStars", counts={"BattleOnlyThreeStars": 1, "SkipEventStoryConfirm": 1,
                                     "StoryRewardGone": 1, "StartBattle_Auto_Event_Story": 1})
    # 同一画面跨过首次点击代表游戏未响应。实际跳过和确认都必须走原识别，保留包内等待。
    stuck = main_story_skip_frame()
    run("main_skip_lost", "CheckHomepage_Auto_Main_Story",
        [*frames(scenes / "20-main-before-story-frames", 7, 8, 10, 12, 14, 17, 19, 22, 24, 28),
         stuck, stuck, *frames(scenes / "21-main-story-frames", 14, 15, 18, 20), low],
        end="BattleTwoStars", recovery=("FlowRetryFirst", "FlowReenterFirst"),
        counts={"SkipStoryConfirm": 1, "StoryRewardGone": 1, "StartBattle_Auto_Main_Story": 4,
                "NextLevel_Auto_Main_Story": 3})
    run("event_skip_lost", "CheckHomepage_Auto_Event_Story",
        [*frames(scenes / "26-event-transition-frames", 7, 8, 9, 10, 12, 14, 17, 19, 22, 24, 27,
                 29, 32, 34, 37, 38, 38, 38, 40, 41, 44, 46), low],
        end="BattleTwoStars", recovery=("FlowRetryFirst", "FlowReenterFirst", "FlowRetrySecond", "FlowReenterSecond"),
        counts={"SkipEventStoryConfirm": 1, "StoryRewardGone": 1, "StartBattle_Auto_Event_Story": 6,
                "NextLevel_Auto_Event_Story": 5})
    run("trial_first", "BattleTrialClimb",
        [*frames(scenes / "18-trial-auto-frames", 2, 3, 5, 7, 10, 12, 15, 17), low],
        end="BattleTwoStars", counts={"TrialClimbOpen": 1, "BattleTrialClimbStart": 2,
                                     "BattleTrialClimbNext": 1, "TowerClimbStart": 0})
    run("trial_three", "BattleTrialClimb", [*frames(scenes / "25-trial-forest-frames", 3, 6, 7)],
        option=("试炼区域", "古树林地"), end="BattleTrialForestPreview", counts={"BattleTrialClimbStart": 0})
    run("trial_closed", "BattleTrialClimb", [scenes / "02-trials.png"],
        option=("试炼区域", "地热峡谷"), end="TrialClimbUnavailable", counts={"TrialClimbPick": 0})


def replay(tasker, ctrl: LoginSlides, mxu: dict, *, work_visit: Path | None = None,
           texts: dict[str, str] | None = None) -> dict:
    require(isinstance(ctrl, LoginSlides) and tasker.controller.uuid == "maaxxl-offline",
            "仅接受测试控制器")
    report = {}
    home = NAV / "01-start.png"
    reward = D / "10-event-reward.png"

    def run(label, entry, pictures, *, option=None, counts=None, end="AtHomepage_Template", recording=None,
            recovery=()):
        choices = ([step for step in mxu["variants"] if step["entry"] == entry and
                    (step["name"], step["value"]) == option] if option else
                   [step for step in mxu["defaults"] if step["entry"] == entry])
        require(len(choices) == 1, f"没有唯一的 MXU 选项 {entry} {option}")
        ctrl.inputs.clear()
        # 只在内存拼接时序。塔的最后一帧遮去下一关按钮，模拟已到顶。
        def read(path):
            if isinstance(path, np.ndarray):
                return path
            frame = read_frame(path)
            if label == "tower" and path == TOWER / "11-one-result.png":
                frame = frame.copy()
                frame[1187:1235, 376:531] = 0
            if entry == "WorkAuto":
                # 整条打工回放屏蔽原昵称区域，包含入口和收尾，原始证据保持不变。
                frame = frame.copy()
                frame[68:104, 118:263] = 0
            return frame
        require(all((path.shape == (1280, 720, 3) and path.dtype == np.uint8) if isinstance(path, np.ndarray)
                    else path.is_file() and path.is_relative_to(E) for path in pictures), f"{label} 缺失或非法图片")
        ctrl.frames = (read(path) for path in pictures)
        ctrl.frame = next(ctrl.frames)
        print("offline", label, entry, flush=True)
        job = tasker.post_task(entry, choices[0]["patches"])
        status, _ = wait_for_task(tasker, job, 900 if entry == "WorkAuto" else 120)
        require(status != "timeout", f"{label} 超时，已请求停止")
        result = job.get()
        trace = [node.name for node in result.nodes]
        observed = tuple(n for n in trace if n.startswith("Flow"))
        require(status == "succeeded" and trace[-1:] == [end] and observed == recovery,
                f"{label} 路径异常 {trace}")
        require(len(ctrl.inputs) == len(pictures) - 1, f"{label} 意外输入 {ctrl.inputs}")
        require(not set(trace).intersection({"WorkMarketBuyClick", "StoryPotionConfirm", "WorkAutoConfirm"}),
                f"{label} 意外提交 {trace}")
        for name, count in (counts or {}).items():
            require(trace.count(name) == count, f"{label} {name} 次数不符 {trace}")
        if entry == "WorkAuto":
            work_visits(trace)
        report[label] = {"entry": entry, "option": option, "inputs": len(ctrl.inputs), "nodes": trace}
        if notices := skip_notices(tasker.resource, result.nodes, texts=texts):
            report[label]["notices"] = notices
        if recording is not None:
            source, expected, projected = recording
            require(trace == expected, f"{label} 与连续实录 {source} 的节点或顺序不同 {trace}")
            report[label]["projected_recording" if projected else "matched_recording"] = source
        for field, diagnose in (("battle", battle_summary(entry, result.nodes)), ("sweep", sweep_summary(result.nodes))):
            if diagnose:
                report[label][field] = diagnose

    def recorded_work(label, path, **counts):
        expected, images, projected = current_frames(path)
        # 未录制额度页的历史录像固定为原先的 5 项。新实录包含从其他页面回家的起点。
        option = None if "WorkQuotaStart" in expected else ("派遣数量", "在岗 5 项")
        checks = {"WorkAutoOpen": 1, "WorkAutoInspect": 1, "WorkDispatch": 1, "DispatchFinish": 1,
                  "WorkAutoMatch": 0, "AtHomepage_Template": 2, **counts}
        run(label, "WorkAuto", images, option=option, counts=checks, recording=(path.name, expected, projected))

    event_and_wishes(run)
    trace, pictures = recorded_sweep()
    run("guild_explore", "GuildExplore", pictures, option=("密室逃脱能量上限", {"energy": "5"}),
        counts={"EscapeOpen": 1, "EscapeReceipt": 1, "EscapePreview": 0, "EscapeFight": 0, "EscapeBag": 0},
        end="EscapeDone", recording=("guild-explore-20270102/60-final.log", trace, False))
    recorded_work("work_full", R / "43-work-single-visit.json", WorkAutoClaim=0, DispatchOpenRow=9,
                  DispatchLeaveTeam=9, DispatchPickOpen=0, DispatchForm=0, DispatchSubmit=0)
    visit = work_visit or E / "work-picker-20261229/81-readonly-six.json"
    recorded_work("work_recorded", visit)
    if visit.name == "81-readonly-six.json":
        recorded = report["work_recorded"]["nodes"]
        require(recorded.count("WorkQuotaStart") == 1 and not set(recorded).intersection(
                {"DispatchPickOpen", "DispatchSubmit", "DispatchForm", "WorkAutoClaim"})
                and recorded.count("DispatchOpenRow") == recorded.count("DispatchLeaveTeam") == 5,
                "上一班仍在岗时只能预读空队，不得编队")

    report["work_two_teams"] = run_two(tasker, ctrl, mxu)
    market = E / "market-20261230"
    run("work_market", "WorkMarket", [home, NAV / "02-market.png", TRIAL / "62-work-top.png",
                                       TRIAL / "63-work-bottom.png", home],
        option=("兑换打工商品", "No"), counts={"WorkMarketSwipe": 1, "MarketPanelReady": 0})
    run("shards", "EssenceMarket", [home, market / "02-daily.png", market / "06-essence-list.png", home],
        counts={"MarketPanelReady": 0, "MarketRefreshCommit": 0})
    run("shard_reserve", "EssenceMarketRefresh", [home, market / "02-daily.png",
        E / "essence-market-5col-a.png", home], counts={"EssenceMarketRefreshOpen": 0})
    run("daily_reserve", "DailyMarketRefresh", [home,
        E / "stability-20261230/13-market-free-frames/008-DailyMarketPick.png", home],
        counts={"DailyMarketRefreshOpen": 0})
    run("boss", "StoryFarm", [*frames(R / "16-normal-118-frames", 7, 9, 12, 14, 16, 18, 20, 22, 24, 26, 28,
                                      30, 33, 35), NAV / "14-three-star.png", home],
        option=("组合", BOSS), counts={"StoryTargetChapterLower": 4, "StoryTargetStageHigher": 5,
                                     "StoryNormalStart": 1, "FarmReserve": 1, "StoryFarmThreeStars": 1})
    run("hard", "StoryFarm", [*frames(R / "17-hard-114-frames", 7, 9, 11, 13, 16),
                             E / "story-daily-20261227/12-hard-prepare.png", home],
        option=("组合", {**BOSS, "主线难度": "困难", "指定主线关卡": {"chapter": "11", "stage": "4"},
                       "手填刷取场数": {"runs": "2"}}),
        counts={"StoryTargetVerify": 1, "StoryHardStart": 0, "StoryHardSweepOpen": 0})
    run("current", "SweepFarmSelected", [D / "04-event-prepare.png", D / "09-event-one.png", reward,
                                         D / "11-event-after.png", home], option=("手填刷取场数", {"runs":"1"}),
        counts={"SweepConfirm": 1, "FarmReserve": 1})
    # 复用实机 60 的结算动画和 61 的静止页。首次完成被动画吃掉，只允许再按完成。
    active = R / "60-gym-batch-frames"
    closed = R / "61-gym-close-frames"
    run("gym_batch", "BattleGymPreview", [
        *frames(active, 5, 6, 8, 11, 13, 19, 20, 26, 27), *frames(closed, 1, 2, 6)],
        counts={"BatchMax": 1, "MaterialGymConfirm": 1, "MaterialSweepComplete": 1,
                "MaterialSweepCompleteAgain": 1, "BattleMaterialStartNoAttempts": 1, "BattleGymStart": 0})
    require(report["gym_batch"]["sweep"]["completed_runs"] == 3, "健身结算场数异常")
    run("event_slider", "SweepFarmSelected", [
        R / "56-event-cancel.png", R / "56-event-preview.png", R / "56-event-slider2.png",
        R / "60-gym-batch.png", R / "56-event-cancel.png", home],
        option=("手填刷取场数", {"runs": "2"}),
        counts={"BatchSlide": 1, "SweepConfirm": 1, "FarmReserve": 1, "BatchMax": 0})
    require(report["event_slider"]["sweep"]["completed_runs"] == 2, "手填场数与识别不符")
    # 66 的五语实测到选满就取消。仅在内存里把取消后的画面换成共用结算页与体力不足。
    # 用未经改写的 MXU 默认参数跑正式提交分支，确保包内模型、滑块核价和 Agent 同时有效。
    for lang in ("cn", "tw", "en", "ja", "ko"):
        label = f"event_max_{lang}"
        prefix = f"66-{lang}-max"
        original = json.loads((R / f"{prefix}.json").read_text(encoding="utf8"))
        names = original["nodes"]
        require(original["status"] == "succeeded" and not original.get("sweep")
                and names.count("BatchMax") == names.count("SweepCancel") == 1,
                f"{prefix} 需要选满并取消的原始录像")
        images = [names.index(n)+1 for n in (
            "IntoBattle_Daily_Event_Battle", "IntoEventMainPage_Daily", "IntoLatestEvent_Daily",
            "IntoEventBattlePage_Daily", "SwipeToFind", "IntoLatestEventBattleLevel",
            "EventFarmSweepOpen", "BatchMax", "SweepCancel")]
        pictures = list(frames(R / f"{prefix}-frames", *images))
        pictures[images.index(names.index("IntoLatestEventBattleLevel") + 1)] = LAST_STAGE
        run(label, "CheckHomepage_Daily_Event_Battle", [
            *pictures, R / "60-gym-batch.png", D / "90-event-low.png",
            R / f"{prefix}.png"],
            counts={"BatchMax": 1, "BatchSlide": 0, "FarmReserve": 1, "EventFarmConfirm": 1,
                    "EventFarmComplete": 1, "EnergyNotEnough_Daily_Event_Battle": 1, "EventFarmFight": 0})
        data = report[label]
        require(data["nodes"][:names.index("SweepCancel")] == names[:names.index("SweepCancel")]
                and data["sweep"]["batches"] == [7] and data["sweep"]["completed_runs"] == 7,
                f"{prefix} 与实测选量过程不同或结算场数异常")
        data["recorded_until"] = {"report": prefix + ".json", "node": "BatchReady",
                                  "list_replaced_by": LAST_STAGE.relative_to(E).as_posix()}
        data["simulated_after"] = ["EventFarmConfirm", "EventFarmComplete",
                                   "EnergyNotEnough_Daily_Event_Battle"]
    run("workshop_empty", "BattleWorkshopPreview", list(frames(
        R / "59-workshop-red-frames", 5, 6, 8, 11, 13, 17)),
        counts={"BattleMaterialRowNoAttempts": 1, "BattleWorkshopStart": 0, "BattleWorkshopSweepOpen": 0})
    run("hard_empty", "StoryFarm", list(frames(R / "59-hard-red-frames", 6, 8, 10, 11, 14, 16, 20)),
        option=("主线难度", "困难"),
        counts={"BattleMaterialStartNoAttempts": 1, "StoryHardStart": 0, "StoryHardSweepOpen": 0})
    for kind, directory, start, panel in (
        ("Workshop", "23-workshop", 2, "24-workshop-sweep.png"), ("Gym", "26-gym", 6, "27-gym-sweep.png")
    ):
        ready = REFRESH / (directory + ".png")
        run(kind.lower(), "Battle" + kind + "Preview", [
            *frames(REFRESH / (directory + "-frames"), start, start+1, start+3, start+6, start+8),
            ready, REFRESH / panel, reward, ready, home], option=("手填素材场数", {"runs":"1"}),
            counts={"Material" + kind + "Confirm": 1, "MaterialSweepComplete": 1, "FarmReserve": 1})
    # 86 与 87 的双红以及 81 与 82 的体力红都是实拍。只在内存里接入从主页打开分类的前缀。
    for kind, folder, first, opened, row, prep, expected, reason in (
        ("Workshop", "23-workshop", 2, "22-workshop-list.png", "81-workshop-view.png",
         "82-workshop-low-view.png", "NoEnergy", "insufficient_energy"),
        ("Gym", "26-gym", 6, "25-gym-list.png", "86-gym-state.png",
         "87-gym-prepare-low.png", "BothLow", "insufficient_energy_and_attempts"),
    ):
        initial = list(frames(REFRESH / (folder + "-frames"), first, first+1, first+3))
        for place, stops in (("Row", [D / row]), ("Start", [E / "discovery-20261226" / opened, D / prep])):
            key = f"{kind.lower()}_{place.lower()}_red"
            node = f"BattleMaterial{place}{expected}"
            run(key, "Battle" + kind + "Preview", [*initial, *stops, home],
                counts={node: 1, "Battle" + kind + "Start": 0, "Battle" + kind + "SweepOpen": 0})
            require(report[key]["battle"].get("skip_reason") == reason
                    and len(report[key].get("notices", [])) == 1, f"{key} 应按费用分别提示并跳过")
    # 包内使用真正的客户端点名选项，不依赖采集时为了防止消耗而额外禁用的出击开关。
    for slug, kind, category in (
        ("jelly", "Workshop", "果冻工坊"), ("judo", "Gym", "柔术道馆"),
        ("spin", "Gym", "飞轮冲刺"), ("cardio", "Gym", "心肺训练"), ("yoga", "Gym", "瑜伽教室"),
    ):
        label = "locked_" + slug
        source = R / f"55-{slug}-locked.json"
        real = json.loads(source.read_text(encoding="utf-8-sig"))
        stem = "Battle" + kind
        option = "工坊分类" if kind == "Workshop" else "健身分类"
        locked = stem + slug.title() + "Locked"
        pictures = list(frames(R / (source.stem + "-frames"), 5, 6, 8, 10, 13))
        run(label, stem + "Preview", pictures, option=(option, category),
            counts={locked: 1, stem + "Start": 0, "Material" + kind + "Confirm": 0, stem + "Ready": 0},
            recording=(source.name, real["nodes"], False))
        require(report[label]["battle"].get("skip_reason") == "material_locked"
                and report[label]["notices"] == real["notices"]
                and category in real["notices"][0] and "关卡未开放" in real["notices"][0],
                f"{label} 分类或跳过提示不符")
    first_clear(run)
    run("main", "CheckHomepage_Auto_Main_Story",
        [*frames(EVENT / "55-cn-main-frames", 3, 4, 6, 7), home],
        counts={"BattleMainNoVisibleNew": 1, "StartBattle_Auto_Main_Story": 0})
    run("event", "CheckHomepage_Auto_Event_Story",
        [*frames(EVENT / "61-cn-event-no-new-frames", 3, 4, 5, 6, 7, 14)],
        counts={"BattleEventNoVisibleNew": 1, "StartBattle_Auto_Event_Story": 0})
    for key, entry, result in (("continuous", "CheckIfAtBattleLevel_Auto_Battle_Only", "41-trial.png"),
                               ("trial", "BattleTrialClimb", "71-trial-finish.png")):
        run(key, entry, [TRIAL / "39-trial-prep.png", TRIAL / result, home])
        battle = report[key]["battle"]
        require(battle["start_clicks"] == battle["three_star_results"] == 1, f"{key} 三星结算异常")
    run("tower", "TowerTeams", [TOWER / "03-one-team1.png", TOWER / "04-one-team2.png",
                                  TOWER / "03-one-team1.png", TOWER / "11-one-result.png", home],
        counts={"TowerClimbStart": 1, "TowerThreeStars": 1})
    run("expedition", "BattleExpedition", [*frames(R / "18-expedition-frames", 4, 6, 7, 9, 10, 17)],
        counts={"NavGoHome": 2, "ExpeditionSettled": 1, "ExpeditionStart": 0})
    conclusion = report["expedition"]["battle"]["expedition"]
    require(conclusion["cleared"] and conclusion["floor"] == 21 and conclusion["total"] == 63,
            f"秘境通关结论异常 {conclusion}")
    ctrl.game_state = "running"
    ctrl.shell_checks.clear()
    run("close_game", "EndSession", [home, home], end="EndFinish", counts={"EndStopGame": 1})
    require(ctrl.inputs == [["stop", "com.nightfun.xxlwoofia"]] and ctrl.game_state == "stopped"
            and len(ctrl.shell_checks) == 2, "游戏关闭前后没有完整复核进程状态")
    run("already_closed", "EndSession", [home], end="EndFinish", counts={"EndStopGame": 0})
    require(not ctrl.inputs and len(ctrl.shell_checks) == 4, "不应重复停止已关闭的游戏")
    return report

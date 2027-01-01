"""复用解压包的 Agent 与 MXU 选项，在内存中按需解码当前操作对应的一帧。"""

from __future__ import annotations

from tools.device import wait_for_task
from tools.node_reports import battle_summary, session_summary, sweep_summary
from tools.measure.event_list import LAST_STAGE
from tools.measure.startup import LoginSlides
from tools.package_local_mxu import require
from tools.replay.rooms import EVIDENCE, frame, steps
from tools.probe_pipeline import read_frame


def replay(tasker, ctrl: LoginSlides, mxu: dict) -> dict:
    require(isinstance(ctrl, LoginSlides) and tasker.controller.uuid == "maaxxl-offline",
            "只允许使用内存控制器")
    report = {}

    def run(label, entry, sequence, *, option=None, counts=None):
        if option:
            key, value = option
            matches = [step for step in mxu["variants"] if step["entry"] == entry
                       and ((key == "日常用券兑换" and step["name"] == key and step["value"] == "Yes"
                             and step["selection"]["培欲处理"] == value)
                            or (key != "日常用券兑换" and step["name"] == key and step["value"] == value))]
        else:
            matches = [step for step in mxu["defaults"] if step["entry"] == entry]
        require(len(matches) == 1, f"{entry} 缺少唯一的客户端配置 {option}")
        pictures = list(sequence)
        ctrl.frames = (frame(num) for num in pictures)
        ctrl.frame = next(ctrl.frames)
        ctrl.inputs.clear()
        job = tasker.post_task(entry, matches[0]["patches"])
        status, _ = wait_for_task(tasker, job, 150)
        require(status != "timeout", f"{label} 超时，已请求中止")
        result = job.get()
        trace = [node.name for node in result.nodes]
        end = "SessionXPComplete" if entry == "SessionXP" else "AtHomepage_Template"
        require(status == "succeeded" and trace[-1:] == [end]
                and not any(name.startswith("Flow") for name in trace), f"{label} 结束状态不符 {trace}")
        require(len(ctrl.inputs) == len(pictures) - 1, f"{label} 意外输入 {ctrl.inputs}")
        for node, count in (counts or {}).items():
            require(trace.count(node) == count, f"{label} {node} 次数异常 {trace}")
        report[label] = {"entry": entry, "option": option, "inputs": len(ctrl.inputs), "nodes": trace}
        return result.nodes

    # 月卡、活动任务的领取与重入已在 replay_refresh.run_queue 的合并任务中验证。
    # 用真实活动窗口选 12 场。结果层借用三场实拍，只验证共用关闭与体力不足收尾。
    event = "CheckHomepage_Daily_Event_Battle"
    def current(name):
        return read_frame(EVIDENCE.parent / "routines-20261228" / f"{name}.png")
    def through_tail(record):
        yield from steps(record, 2, 4, 5, 6, 7)
        yield read_frame(LAST_STAGE)
    nodes = run("sweep", event, [*through_tail(32), current("56-event-cancel"),
                                 current("56-event-preview"), current("56-event-max"),
                                 current("60-gym-batch"), *steps(32, 39, 42)],
                counts={"EventFarmFight": 0, "BatchMax": 1, "EventFarmConfirm": 1,
                        "EnergyNotEnough_Daily_Event_Battle": 1})
    report["sweep"]["sweep"] = sweep_summary(nodes)
    require(report["sweep"]["sweep"] == {"confirm_clicks": 1, "results": 1, "batches": [12],
                                         "submitted_runs": 12, "completed_runs": 12}, "批量速通未完成")
    nodes = run("fight", event, [*through_tail(31), *steps(31, 10, 13), *steps(32, 39, 42)],
                option=("日常通关方式", "逐场战斗"),
                counts={"EventFarmSweepOpen": 0, "EventFarmFightAgain": 1,
                        "EnergyNotEnough_Daily_Event_Battle": 1})
    battle = battle_summary(event, nodes)
    require(battle and battle["start_clicks"] == battle["three_star_results"] == 1,
            f"逐场三星结算异常 {battle}")
    report["fight"]["battle"] = battle

    def room(label, sequence, expected, mode=None):
        entry = "SessionDaily" if mode else "SessionXP"
        key = "培欲处理" if mode == "只领取" else "日常用券兑换"
        nodes = run(label, entry, sequence, option=(key, mode) if mode else None)
        summary = session_summary(entry, nodes)
        require(summary and all(k in summary and summary[k] == v for k, v in expected.items()),
                f"{label} 培欲结算异常 {summary}")
        report[label]["session"] = summary

    before = steps(66, 2, 4, 5, 7, 9, 10, 12, 14, 16)
    after = steps(67, 8, 10, 12, 13, 15, 17, 19, 21, 23, 25, 27, 29, 31, 32, 33, 34, 35, 36, 39)
    one = {"exchanges_confirmed": 1, "exchange_clicks": 1, "direct_confirmations": 1, "game_results": 1}
    room("replace", [*before, 66, *after],
         {**one, "idle_results": 1, "chosen_room": 1, "probed_rooms": [1, 2, 3], "release_requests": [2],
          "release_confirmations": 1, "config_confirmations": 1}, "自动选舱抽一次")
    room("fixed", steps(69, 2, 5, 7, 9, 11, 12, 13, 14, 15, 16, 19),
         {**one, "chosen_room": 3, "probed_rooms": [], "release_requests": []}, "第三间抽一次")
    room("full", steps(68, 6), {"stop_reason": "full", "exchange_clicks": 0, "game_results": 0})
    room("draw", ["old:"+str(n) for n in (21, 23, 26, 31, 35, 38)],
         {"stop_reason": "full", "middle_cards": 3, "exchange_clicks": 0, "game_results": 1})
    room("harvest", [*steps(66, 2, 4, 5, 7), 59],
         {"idle_results": 1, "exchange_clicks": 0, "game_results": 0}, "只领取")
    return report

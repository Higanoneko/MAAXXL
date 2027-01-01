"""只用内存控制器验证双班。真实列表和空队，候选页只替换同一条件栏，原片不写回。"""

from __future__ import annotations

from tools.measure.work_crew import LIVE, read
from tools.measure.work_rewards import HALF
from tools.measure.work_visit import basic_handover_frames, current_frames, empty_frames, with_empty_visits
from tools.replay.policy import require
from work.picker_vision import OFFSET, agrees, seated
from work.vision import read_team


def preview_inputs(*, complete=False):
    """把同一份十二项实录按行号重排。末屏最后一项直接进选人预览。"""
    _, images, projected = current_frames(HALF.with_name("38-work-half.json"))
    require(projected, "预览样本来自带有历史等级操作的录像")
    cutoff = images.index(HALF / "076-DispatchEmpty.png")
    visits = {6: empty_frames(HALF, 68, 72, 76, 64, 54), 7: empty_frames(HALF, 58, 50, 28),
              8: empty_frames(HALF, 32, 36, 40)}
    end, = empty_frames(HALF, 44)
    require({p for p in images[:cutoff+1] if "DispatchEmpty" in p.stem}
            == {end, *sum(visits.values(), [])}, "全表空队不完整")
    for path in with_empty_visits(images[:11], visits):
        yield read(path)
    # 只在内存对齐末项条件栏。预览不授权实际派遣。
    team = read(end)
    yield team
    need = read_team(team, preview=False).need
    first = read(LIVE / "099-DispatchPickRead.png")
    first[920+OFFSET:975+OFFSET] = team[920:975]
    require(seated(first, ()) and agrees(first, need, 0), "选人条件未对齐")
    if not complete:
        # 故意固定在同一排。两次滚动后不得虚构其他伙伴，更不能提交残缺班次。
        yield from (first, first, first, team, read(images[10]))
        return

    # 正例是合成回放。八排候选来自多种工作，不将同屏以外的箭头视作实际加成。
    # 第 5 项观光券的正式选人、确认绿字和派遣回执全部来自该项的连续实录。
    for n in (57, 75, 99, 123, 149, 151, 153, 179):
        sighting = first.copy()
        sighting[758:1155] = read(LIVE / f"{n:03}-DispatchPickRead.png")[758:1155]
        yield sighting
    yield team
    yield read(images[10])
    # 取消预览后才为定位第 5 项上滑，复用与第 71 帧回执对应的首屏。
    yield read(images[8])
    yield read(images[6])
    for n in (55, 57, 59, 61, 63, 65, 67, 69, 71):
        path, = LIVE.glob(f"{n:03}-*.png")
        yield read(path)


def replay_preview(tasker, controller, patches):
    from tools.device import wait_for_task
    from tools.measure.startup import LoginSlides

    require(isinstance(controller, LoginSlides) and tasker.controller.uuid == "maaxxl-offline",
            "只接受内存控制器")
    flow = preview_inputs()
    controller.frame, controller.frames, controller.inputs = next(flow), flow, []
    job = tasker.post_task("WorkAuto", patches)
    status, _ = wait_for_task(tasker, job, 90)
    names = [n.name for n in job.get().nodes]
    counts = {"WorkQuotaBack": 1, "WorkAutoOpen": 1, "WorkAutoInspect": 1, "WorkDispatch": 1,
              "DispatchOpenRow": 12, "DispatchEmpty": 12, "DispatchLeaveTeam": 12,
              "DispatchPickOpen": 1, "DispatchPickMore": 2, "DispatchPickCancel": 1,
              "DispatchPickConfirm": 0, "DispatchPickMember": 0, "DispatchForm": 0,
              "WorkAutoMatch": 0, "DispatchSubmit": 0, "DispatchShortfall": 1}
    require(status == "failed" and all(names.count(k) == v for k, v in counts.items()), str((status, names)))
    require(names.count("DispatchUp") == 1 and names.index("DispatchEmpty") < names.index("DispatchDown"),
            "预读未在首次下滑前开始，或曾回滚补读")
    require(names[-4:] == ["DispatchPickCancel", "DispatchLeaveTeam", "DispatchScan", "DispatchShortfall"],
            f"取消预览未安全退出 {names[-8:]}")
    require(next(flow, None) is None, "尚有未使用的回放帧")
    return {"mode": "offline-projected-shortfall", "nodes": names, "inputs": len(controller.inputs)}


def replay_first_receipt(tasker, controller, patches):
    """核实一张回执后，在向下一项滚动时停止。内存控制器不会连接设备。"""
    from threading import Event
    from time import monotonic
    from tools.measure.startup import LoginSlides

    require(isinstance(controller, LoginSlides) and tasker.controller.uuid == "maaxxl-offline",
            "只接受内存控制器")
    end = Event()

    def inputs():
        yield from preview_inputs(complete=True)
        end.set()  # 第 5 项已变为在岗，下一次输入应为定位第 11 项的滑动

    stream = inputs()
    controller.frame, controller.frames, controller.inputs = next(stream), stream, []
    job = tasker.post_task("WorkAuto", patches)
    deadline = monotonic() + 90
    while not job.done and monotonic() < deadline and not end.wait(0.05):
        pass
    if not job.done:
        tasker.post_stop().wait()
    names = [node.name for node in job.wait().get().nodes]
    counts = {"WorkAutoOpen": 1, "DispatchOpenRow": 13, "DispatchLeaveTeam": 12, "DispatchPickOpen": 2,
              "DispatchPickMore": 7, "DispatchPickCancel": 1, "DispatchPickConfirm": 1,
              "DispatchPickMember": 5, "DispatchForm": 0, "DispatchSubmit": 1, "DispatchShortfall": 0}
    require(end.is_set() and all(names.count(k) == v for k, v in counts.items()), str((end.is_set(), names)))
    confirm = names.index("DispatchPickConfirm")
    require(names[confirm:confirm+4] == ["DispatchPickConfirm", "DispatchFilled", "DispatchSubmit", "DispatchScan"]
            and controller.inputs[-1][:3] == ["swipe", 360, 820], f"回执后未按原队列往下定位 {names[-8:]}")
    return {"mode": "offline-projected-first-receipt", "nodes": names, "inputs": len(controller.inputs)}


def exercise_package(folder, pi, client, resource, slides):
    """用包内默认选项与原始等待时间验收，所有输入仅发往内存控制器。"""
    from maa import Library
    from maa.tasker import Tasker
    from tools.device import wait_for_task
    from tools.measure.work_quota import RECEIVED
    from tools.replay_preset import resolve_option

    entry, = [task for task in pi["task"] if task["entry"] == "WorkAuto"]
    require(entry["option"] == ["派遣数量"] and not entry.get("pipeline_override"), "打工入口改变")
    options, patches = {}, []
    for key in ("派遣数量", "计算最优打工方案"):
        options[key], overrides = resolve_option(key, pi["option"][key], {}, [])
        patches.extend(overrides)
    require(client.connect() and client.connected, "打工 Agent 连接失败")
    names = set(client.custom_action_list + client.custom_recognition_list)
    require({"Work.View", "Work.Route", "Flow.WaitStable"} <= names, "打工或稳态注册缺失")
    require(not any((folder / name).exists() for name in ("DevDocs", "config", "userdata")),
            "压缩包混入了本地资料或配置")
    expected, pictures, projected = current_frames(LIVE.parent / "81-readonly-six.json")
    require(projected and pictures[2] == RECEIVED, "需含已开通月卡的在岗实录")
    ctrl = slides([read(pictures[0])])
    ctrl.set_screenshot_target_short_side(720)
    tasker = Tasker()
    require(ctrl.post_connection().wait().succeeded and tasker.bind(resource, ctrl)
            and tasker.controller.uuid == "maaxxl-offline", "内存控制器连接失败")

    def handover(paths, *, claim):
        frames = map(read, paths)
        ctrl.frame, ctrl.frames, ctrl.inputs = next(frames), frames, []
        job = tasker.post_task("WorkAuto", patches)
        status, _ = wait_for_task(tasker, job, 90)
        require(status == "succeeded", f"交接失败 {status}")
        trace = [n.name for n in job.get().nodes]
        chain = ["WorkQuotaPage", "WorkQuotaBack", "WorkAutoOpen", "WorkAutoInspect"]
        if claim:
            chain.extend(["WorkAutoClaim", "QuestCloseReward", "WorkAutoAfterReceipt"])
        chain.extend(["WorkDispatch", "DispatchFinish", "NavReturn"])
        require([n for n in trace if n in chain] == chain and trace[-1] == "AtHomepage_Template",
                f"交接顺序错误 {trace}")
        require(not {"DispatchPickOpen", "DispatchForm", "WorkAutoMatch", "DispatchSubmit"}.intersection(trace)
                and trace.count("DispatchOpenRow") == trace.count("DispatchLeaveTeam") == (8 if claim else 5)
                and len(ctrl.inputs) == len(paths) - 1, "交接时多出输入或缺失帧")
        require(claim or trace == expected, f"在岗录像投影与包内路径不符 {trace}")
        return {"nodes": trace, "inputs": len(ctrl.inputs)}

    active = handover(pictures, claim=False)
    # 从开通切到未开通，复用同一 Tasker。两种卡片均不得影响优先领取。
    basic = handover(basic_handover_frames(), claim=True)
    shortfall = replay_preview(tasker, ctrl, patches)
    first = replay_first_receipt(tasker, ctrl, patches)
    require(not any(p.is_file() for p in (folder / "userdata").rglob("*")), "打工不应保存账号数据")
    return {"mode": "offline-projected-work", "framework": Library.version(), "entry": entry["entry"],
            "adb": False, "succeeded": True, "options": options, "customs": sorted(names),
            "business_six": active, "basic_claim_two_three_left": basic, "shortfall": shortfall,
            "first_receipt": first, "userdata_files": 0}

"""五项在岗目标的双队回放。只在内存拼接列表，选人和绿字确认全用真实画面。"""
from __future__ import annotations

from tools.paths import EVIDENCE
from tools.probe_pipeline import read_frame

BASE = EVIDENCE / "dispatch-20261226"
EVIDENCE_DIR = EVIDENCE / "work-picker-20261229"


def two_jobs():
    def shot(index, folder=EVIDENCE_DIR):
        path, = folder.glob(f"{index:02d}-*.png")
        return read_frame(path)

    live = EVIDENCE_DIR / "76-work-half-frames"
    first = read_frame(live / "015-DispatchScan.png")
    waiting = shot(1, BASE)
    running = shot(25, BASE)[933:1011, 240:612]
    # 首行挖矿，末行园游会。中间三行初始就在岗，尾部保持完整以确认到底。
    for y in (226, 884):
        waiting[y:y+141] = first[y:y+141]
    for y in (391, 555, 720):
        waiting[y+49:y+127, 240:612] = running
    after_tour = waiting.copy()
    after_tour[933:1011, 240:612] = running
    done = after_tour.copy()
    done[275:353, 240:612] = running
    home = shot(18, BASE)
    home[68:104, 118:263] = 0
    yield home
    yield from (waiting, waiting, waiting, shot(29), waiting)
    yield read_frame(EVIDENCE / "guild-20261229/51-tour-empty.png")
    # 首次滚动没有产生新行。不得重复计人，也不能由此推断账号持有未见伙伴。
    yield shot(1)
    for i in range(1, 8):
        yield shot(i)
    yield after_tour
    yield shot(29)
    # 治疗需五位，其中实际仅四位有黄色加成，仍需使用第五位通过条件。
    for i in (30, 38, 39, 40, 41, 42, 43):
        yield shot(i)
    yield done
    yield home


def verify(nodes: list[str]):
    from tools.replay.reports import work_visits

    work_visits(nodes)
    expected = {"DispatchPickMore": 1, "DispatchPickConfirm": 2, "DispatchPickMember": 10,
                "DispatchLeaveTeam": 1, "DispatchSubmit": 2, "DispatchForm": 0, "DispatchOpenRow": 3,
                "DispatchDown": 1, "DispatchUp": 1, "WorkAutoOpen": 1, "NavReturn": 1,
                "WorkAutoMatch": 0, "WorkAutoConfirm": 0}
    for key, count in expected.items():
        if nodes.count(key) != count:
            raise AssertionError((key, count, nodes))
    if nodes[-1] != "AtHomepage_Template" or any(k.startswith("Flow") for k in nodes):
        raise AssertionError(nodes)


def run_two(tasker, ctrl, mxu: dict) -> dict:
    """只接受离线控制器，使用真实 MXU 的固定五项 PI 覆盖。"""
    from tools.device import wait_for_task
    from tools.measure.startup import LoginSlides
    from tools.replay.policy import require

    require(isinstance(ctrl, LoginSlides) and tasker.controller.uuid == "maaxxl-offline",
            "双队场景只用于离线控制器")
    choice, = (v for v in mxu["variants"] if v["entry"] == "WorkAuto"
               and v["name"] == "派遣数量" and v["value"] == "在岗 5 项")
    pictures = list(two_jobs())
    ctrl.inputs.clear()
    ctrl.frame, ctrl.frames = pictures[0], iter(pictures[1:])
    job = tasker.post_task("WorkAuto", choice["patches"])
    status, _ = wait_for_task(tasker, job, 120)
    require(status == "succeeded", f"双队场景未完成 {status}")
    nodes = [x.name for x in job.get().nodes]
    verify(nodes)
    require(len(ctrl.inputs) == len(pictures) - 1 and next(ctrl.frames, None) is None, "打工输入次数异常")
    return {"entry": "WorkAuto", "option": ["派遣数量", "在岗 5 项"],
            "nodes": nodes, "inputs": len(ctrl.inputs), "mode": "offline-two-teams"}

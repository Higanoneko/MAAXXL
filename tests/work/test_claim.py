"""打工领取的纯 Pipeline 和带输入记录的离线回放，不发现 ADB 设备。"""

import pytest
import json
import jsonc
from pathlib import Path
import subprocess
import sys

from tests import ROOT
from tools.measure.work_claim import AUTO_PANEL, BASE, REFRESH, empty_samples, measured_nodes, measure, read, samples, verify_icons


NODES = json.loads((BASE / "pipeline/daily/daily_work.json").read_text(encoding="utf-8"))
AUTO = json.loads((BASE / "pipeline/daily/work_auto.json").read_text(encoding="utf-8"))
TODAY = ROOT / "DevDocs/evidence/daily-20261227"


def test_work_claim_only_clicks_pin_and_right_button():
    assert {"WorkPageReady", "WorkHomePin"} <= NODES.keys()
    assert not any({"action", "next"} & node.keys() for node in NODES.values())
    assert not {"WorkClaimRewards", "WorkInspect", "WorkOpen", "WorkClaim"}.intersection(NODES)
    assert AUTO["WorkAutoOpen"]["recognition"]["param"] == {
        "all_of": ["AtHomepage_Template", "WorkHomePin"], "box_index": 1,
    }
    assert AUTO["WorkAutoClaim"]["recognition"]["param"] == {
        "all_of": ["WorkPageReady", "WorkGoldLeft", "WorkGoldRight", "WorkGoldFill"], "box_index": 3,
    }
    for key in ("WorkAutoOpen", "WorkAutoClaim"):
        node = AUTO[key]
        assert node["action"] == {"type": "Click", "param": {"target_method": "Center"}}
        assert node["max_hit"] == 1 and node["recognition"]["type"] == "And"
    assert all(not node.get("inverse") and "on_error" not in node for node in NODES.values())
    assert not {"next", "action"} & NODES["WorkPageReady"].keys()
    assert AUTO["WorkAutoClaim"]["next"] == ["QuestCloseReward"]
    assert AUTO["WorkAutoClaim"]["anchor"] == {"QuestAfterClaim": "WorkAutoAfterReceipt"}
    assert not {"action", "next"} & NODES["WorkClaimDone"].keys()


@pytest.mark.evidence
def test_work_pixels_and_team_counterexamples():
    verify_icons()
    nodes = measured_nodes()
    readings = {int(p.name[:2]): measure(read(p), nodes) for p in samples()}
    for number in (86, 87, 88):
        assert readings[number]["WorkGoldFill"] == 5943
        assert readings[number]["WorkGrayFill"] == 0
    for number in (90, 92, 94):
        assert readings[number]["WorkGrayFill"] == 5884
        assert readings[number]["WorkGoldFill"] == 0
    for number in (91, 93):
        row = readings[number]
        # 编队页的底部按钮和返回图标都能匹配。两处被遮暗的页头锚点必须否决。
        assert min(row["WorkGrayLeft"], row["WorkGrayRight"], row["NavBack"]) > 0.99
        assert row["WorkTitlePin"] == row["WorkResetClock"] == 0
    assert (readings[89]["RewardStripeTop"], readings[89]["RewardStripeBottom"]) == (3520, 3532)
    assert readings[90]["WorkAutoFill"] == 6172 and readings[90]["WorkAutoGrayFill"] == 0
    assert readings[91]["WorkAutoFill"] == 0
    idle = measure(read(TODAY / "78-work-check.png"), nodes)
    assert min(idle["WorkAutoGrayLeft"], idle["WorkAutoGrayRight"]) > .99
    assert idle["WorkAutoGrayFill"] == 6075 and idle["WorkAutoFill"] == 0
    panel = measure(read(AUTO_PANEL), nodes)
    assert panel["WorkAutoSubmitColor"] == 6624
    assert min(panel[n] for n in ("WorkAutoDimPin", "WorkAutoHeader", "WorkAutoSelected",
                                   "WorkAutoCancelEdge", "WorkAutoSubmitLeft", "WorkAutoSubmitRight")) > .99
    assert measure(read(REFRESH / "18-work-result.png"), nodes)["WorkAutoRunning"] == 3356


def test_auto_work_does_not_replace_claim_or_open_any_member_slot():
    from utils.transition import REENTER

    pi = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
    task = next(t for t in pi["task"] if t["entry"] == "WorkAuto")
    assert task["default_check"] is False and task["name"] == "自动打工"
    assert task["option"] == ["派遣数量"]
    switch = pi["option"]["计算最优打工方案"]
    assert switch["type"] == "switch" and switch["default_case"] == "Yes"
    assert AUTO["WorkAutoInspect"]["next"] == ["WorkRefreshGem", "WorkAutoClaim", "WorkBoardCleared", "WorkDispatch"]
    assert AUTO["WorkAutoAfterReceipt"]["next"] == ["WorkRefreshGem", "WorkBoardCleared", "WorkDispatch"]
    assert AUTO["WorkAutoSent"]["next"] == ["WorkRefreshGem", "DispatchScan"]
    for case in switch["cases"]:
        patch = case["pipeline_override"]
        assert patch["WorkAuto"]["attach"]["quick"] is (case["name"] == "No")
        assert "WorkDispatch" not in patch
        for click in ("WorkAutoMatch", "WorkAutoConfirm"):
            assert AUTO[click]["enabled"] is False
            assert patch[click]["enabled"] is False
    for key, node in AUTO.items():
        if node.get("action"):
            assert node["max_hit"] == 1 and node["action"]["type"] == "Click"
            assert node["recognition"]["type"] == "And" and not node.get("inverse")
            assert key not in REENTER or key == "WorkAutoOpen"
    assert AUTO["WorkAutoMatch"]["recognition"]["param"]["all_of"][0] == "WorkClaimDone"
    assert AUTO["WorkAutoMatch"]["next"] == ["WorkAutoConfirm", "WorkRefreshGem"]
    for node, guard in (("WorkAutoMatch", "DispatchQuickList"), ("WorkAutoConfirm", "DispatchQuickPanel")):
        assert AUTO[node]["recognition"]["param"]["all_of"][-1] == guard
        assert AUTO[guard]["recognition"] == {"type": "Custom", "param": {"custom_recognition": "Work.View"}}
    assert AUTO["WorkAutoConfirm"]["next"] == ["WorkRefreshGem", "WorkAutoSent"]
    assert "WorkAutoConfirm" not in AUTO["WorkAuto"]["next"]
    assert "WorkAutoSelected" in AUTO["WorkAutoConfirm"]["recognition"]["param"]["all_of"]


@pytest.mark.evidence
def test_work_offline_replay():
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", __name__],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=75,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from tools.measure.startup import bind
    from probe_pipeline import DEFAULT_RESOURCE, attach_readouts, load_bundle, probe, read_frame
    from tools.measure.work_claim import READOUTS

    expected = {
        "WorkAutoOpen": {85, 95}, "WorkPageReady": {86, 87, 88, 90, 92, 94},
        "WorkAutoClaim": {86, 87, 88}, "WorkClaimDone": {90, 92, 94}, "QuestCloseReward": {89},
        "NavWorkTeam": {91, 93},
        "NavReturn": {86, 87, 88, 90, 91, 92, 93, 94},
    }
    hits = {key: set() for key in expected}
    for row in probe(list(expected), samples()):
        if row["hit"]:
            hits[row["node"]].add(int(Path(row["image"]).name[:2]))
    assert hits == expected, hits
    empty, other = empty_samples()
    observed = {Path(r["image"]) for r in probe(["WorkBoardCleared"], [*empty, *other]) if r["hit"]}
    assert observed == set(empty)
    frame = {int(path.name[:2]): read_frame(path) for path in samples()}
    frame[96] = read_frame(empty[0])
    resource = load_bundle(DEFAULT_RESOURCE)
    attach_readouts(resource, READOUTS)
    controller, tasker = bind(resource, [frame[85]])
    # 静态录屏每次点击才换帧。保留全部后继识别和错误页断言，省去逐次等待同一张图冻结。
    waits = {k: {"timeout": 500, "rate_limit": 40, "post_wait_freezes": 0}
             for k in [*NODES, *AUTO, "QuestCloseReward", "CheckHomepage_Template"]}
    for key in ("AtHomepage_Template", "NavReturn"):
        waits[key] = {"post_wait_freezes": 0}
    pi = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
    official = next(c["pipeline_override"] for c in pi["option"]["全打工一键派遣"]["cases"] if c["name"] == "Yes")
    all_jobs = pi["option"]["派遣数量"]["cases"][-1]["pipeline_override"]
    for key, patch in {**all_jobs, **official}.items():
        waits.setdefault(key, {}).update(patch)

    # 单测领取动作与防重复保护，灰色按钮确认后截断到收尾。真实派遣全链由 test_work_dispatch 覆盖。
    waits["WorkDispatch"] = {"timeout": 500, "rate_limit": 40, "action": {"type": "DoNothing"},
                             "next": ["DispatchFinish"], "post_wait_freezes": 0}

    def run(ids, points, *, success=True, entry="WorkAutoInspect"):
        controller.inputs.clear()
        controller.frame = frame[ids[0]]
        controller.frames = iter(frame[i] for i in ids[1:])
        result = tasker.post_task(entry, waits).wait().get()
        names = [n.name for n in result.nodes]
        assert result.status.succeeded == success, (ids, names, controller.inputs)
        assert len(controller.inputs) == len(points), (ids, names, controller.inputs)
        for (action, x, y), (expected_x, expected_y) in zip(controller.inputs, points):
            assert action == "click" and abs(x - expected_x) <= 6 and abs(y - expected_y) <= 4, (ids, x, y)
        if success:
            assert names[-1] == "AtHomepage_Template"
        return names

    pin, right, close, back = (659, 469), (452, 1211), (362, 901), (33, 1212)
    names = run([85, 96, 95], [pin, back], entry="WorkAuto")
    assert "WorkBoardCleared" in names and not {"WorkAutoMatch", "WorkAutoConfirm", "WorkDispatch"} & set(names)
    names = run([85, 86, 89, 90, 95], [pin, right, close, back], entry="WorkAuto")
    assert names.count("WorkAutoClaim") == names.count("QuestCloseReward") == names.count("WorkDispatch") == 1
    run([88, 89, 90, 95], [right, close, back])
    cleared = run([88, 89, 96, 95], [right, close, back])
    assert "WorkBoardCleared" in cleared and "WorkDispatch" not in cleared
    run([88, 90], [right], success=False)
    run([95, 94, 95], [pin, back], entry="WorkAuto")
    run([90, 95], [back])
    run([86, 95], [back], entry="CheckHomepage_Template")
    run([86], [right], success=False)
    run([86, 89, 89], [right, close], success=False)
    run([86, 89, 91], [right, close], success=False)
    for team in (91, 93):
        run([team], [], success=False)
        # 只允许公共返回退出已识别的编队页，领取节点绝不能把它当列表。
        names = run([team, 94, 95], [back, back], entry="CheckHomepage_Template")
        assert names.count("NavReturn") == 2 and "WorkAutoClaim" not in names
        # 即使弹层右侧亮起，暗罩下的页头不能授权点击。
        frame[100] = frame[team].copy()
        frame[100][1178:1245, 363:543] = frame[86][1178:1245, 363:543]
        run([100], [], success=False)
    for area in (slice(363, 410), slice(490, 543), slice(410, 490)):
        frame[100] = frame[86].copy()
        frame[100][1178:1245, area] = 0
        run([100], [], success=False)

    # 领取、空闲按钮与一键打工均用真图。拼接路径只给内存控制器，提交后不允许重按。
    frame[78] = read_frame(TODAY / "78-work-check.png")
    frame[30] = read_frame(TODAY.parent / "dispatch-20261226/30-two-running.png")
    left = (267, 1211)
    # 单测官方面板的像素保护。数量和实派回执由 test_work_dispatch 的完整入口验证。
    for node in ("WorkAutoMatch", "WorkAutoConfirm"):
        params = AUTO[node]["recognition"]["param"]
        waits[node].update(recognition={"type": "And", "param": {**params, "all_of": params["all_of"][:-1]}})
    waits["WorkAuto"].update(next=["WorkAutoInspect", "WorkAutoOpen"])
    waits["WorkDispatch"].update(next=["WorkAutoIdle", "WorkAutoMatch"])
    waits["WorkAutoIdle"].update(next=["CheckHomepage_Template"])
    waits["WorkAutoSent"].update(next=["CheckHomepage_Template"],
                                 recognition={"type": "And", "param": {"all_of": ["WorkAutoIdle", "WorkAutoRunning"]}})
    auto = "WorkAuto"
    run([85, 78, 95], [pin, back], entry=auto)
    run([78, 95], [back], entry=auto)
    run([86, 89, 78, 95], [right, close, back], entry=auto)
    for i, path in ((13, "13-work-check"), (15, "15-work-in-game"), (16, "16-work-selected"), (18, "18-work-result")):
        frame[i] = read_frame(REFRESH / f"{path}.png")
    submit = (459, 1035)
    names = run([85, 86, 89, 90, 15, 78, 95], [pin, right, close, left, submit, back], entry=auto)
    assert names.count("WorkAutoMatch") == 1 and names.index("WorkAutoClaim") < names.index("WorkAutoMatch")
    assert names.count("WorkAutoConfirm") == names.count("WorkAutoSent") == 1
    run([30, 16, 78, 95], [left, submit, back], entry=auto)
    run([13, 15, 18, 95], [left, submit, back], entry=auto)
    run([13, 15, 15], [left, submit], entry=auto, success=False)
    run([13, 18], [left], entry=auto, success=False)
    run([15], [], entry=auto, success=False)
    for x, y, w, h in ((8, 38, 64, 85), (134, 127, 80, 76), (104, 277, 62, 696),
                       (172, 999, 49, 73), (370, 996, 62, 76), (490, 996, 62, 76)):
        frame[100] = frame[15].copy()
        frame[100][y:y + h, x:x + w] = 0
        run([13, 100], [left], entry=auto, success=False)
    frame[100] = frame[18].copy()
    frame[100][279:316, 497:606] = 0
    run([13, 15, 100], [left, submit], entry=auto, success=False)
    run([86], [right], entry=auto, success=False)
    run([90], [left], entry=auto, success=False)
    for team in (91, 93):
        run([team], [], entry=auto, success=False)
        run([90, team], [left], entry=auto, success=False)
    for area in (slice(177, 224), slice(300, 357), slice(224, 300)):
        frame[100] = frame[90].copy()
        frame[100][1178:1245, area] = 0
        run([100], [], entry=auto, success=False)


if __name__ == "__main__":
    replay()

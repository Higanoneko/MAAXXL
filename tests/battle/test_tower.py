"""集结之塔位于试炼以外。两队复核，不改阵容，按楼层计一次。"""

import pytest
import json
import subprocess
import sys

import jsonc
import numpy as np
from PIL import Image

from tests import ROOT
from tools.measure.battle_challenge import slot_count


EVIDENCE = ROOT / "DevDocs/evidence"
TOWER = EVIDENCE / "tower-20261227"
BASE = ROOT / "assets/resource/base/pipeline/battle"
FLOW = json.loads((BASE / "tower_climb.json").read_text(encoding="utf-8"))
SLOTS = json.loads((BASE / "trial.json").read_text(encoding="utf-8"))
PI = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))


def test_rechecks_each_party_without_a_floor_cap():
    task = next(t for t in PI["task"] if t["entry"] == "TowerTeams")
    assert not task["default_check"] and not task.get("option")
    assert [p["name"] for p in PI["preset"] for t in p["task"] if t["name"] == task["name"]] == ["推图"]
    assert "集结之塔场次" not in PI["option"]
    assert FLOW["TowerReady"]["next"] == ["TowerClimbStart"]
    assert all("max_hit" not in FLOW[key] for key in ("TowerClimbStart", "TowerAdvance", "TowerCheckFirst", "TowerCheckSecond"))
    assert FLOW["TowerAdvance"]["next"] == FLOW["TowerTeams"]["next"]
    assert FLOW["TowerResult"]["next"] == ["BattleZeroStars", "BattleOneStar", "BattleTwoStars", "TowerThreeStars"]
    for node in ("TowerCheckFirst", "TowerCheckSecond", "TowerReady", "TowerClimbStart"):
        assert "TowerFull" in FLOW[node]["recognition"]["param"]["all_of"]


@pytest.mark.evidence
def test_full_party_slot_ranges_on_two_floors_and_both_teams():
    for source in (TOWER / "03-one-team1.png", TOWER / "04-one-team2.png",
                   EVIDENCE / "refresh-20261227/85-tower-ready.png",
                   EVIDENCE / "refresh-20261227/86-tower-team-two.png"):
        with Image.open(source) as im:
            frame = np.asarray(im.convert("RGB"))
        counts = [slot_count(frame, SLOTS[f"BattleTrialSlot{i}"]["recognition"]["param"]) for i in range(1, 6)]
        assert min(counts) >= 134


@pytest.mark.evidence
def test_memory_tower_replay():
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", __name__],
                            cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=100)
    assert not result.returncode, result.stdout[-1700:] + result.stderr[-1400:]


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from device import DEFAULT_RESOURCE, Tasker, load_bundle, register_agent_customs
    from tools.node_reports import battle_summary
    from tools.measure.startup import bind
    from probe_pipeline import read_frame

    Tasker.set_stdout_level(0)
    Tasker.set_log_dir(str(ROOT / "debug/tower-replay"))
    resource = load_bundle(DEFAULT_RESOURCE)
    register_agent_customs(resource)
    from tests.native_agent import shorten_static_waits
    shorten_static_waits(resource)
    first = read_frame(TOWER / "03-one-team1.png")
    second = read_frame(TOWER / "04-one-team2.png")
    won = read_frame(TOWER / "11-one-result.png")
    home = read_frame(next((TOWER / "00-challenge-frames").glob("*-BattleChallengeFromHome.png")))
    controller, tasker = bind(resource, [first])

    def run(sequence, count, success=True):
        controller.inputs.clear()
        controller.frame = sequence[0]
        controller.frames = iter(sequence[1:])
        settings = {k: {"timeout": 480, "post_wait_freezes": 0, "rate_limit": 30} for k in FLOW}
        settings["FlowRetryFirst"] = {"enabled": False}
        if not count:  # 仅在离线复核两队时截断出击。
            settings["TowerReady"]["next"] = []
        result = tasker.post_task("TowerTeams", settings).wait().get()
        names = [node.name for node in result.nodes]
        assert result.status.succeeded == success, (names, controller.inputs)
        report = battle_summary("TowerTeams", result.nodes)
        return names, list(controller.inputs), report

    # 从第二队启动，也必须先回到第一队再复核。
    names, clicks, report = run([second, first, second, first], 0)
    assert names[-1] == "TowerReady" and not report["start_clicks"]
    # 箭头在水平方向有轻微动画。13、14 两次实机左向落点是 32 和 26。
    assert len(clicks) == 3
    for (kind, x, y), expected_x in zip(clicks, (26, 683, 26), strict=True):
        assert kind == "click" and abs(x - expected_x) <= 7 and abs(y - 1027) <= 3, clicks
    for i in range(1, 6):
        x, y, w, h = SLOTS[f"BattleTrialSlot{i}"]["recognition"]["param"]["roi"]
        for index, frame in enumerate((first, second)):
            blank = frame.copy()
            blank[y:y+h, x:x+w] = 0
            names, clicks, report = run([first]*index + [blank], 5)
            assert names[-1] == ("TowerIncompleteFirst", "TowerIncompleteSecond")[index]
            assert len(clicks) == index and not report["start_clicks"]
    wrong = first.copy()
    wrong[1196:1226, 376:434] = 0
    for foreign in (wrong, read_frame(EVIDENCE / "assistant-20261226/39-trial-prep.png")):
        assert run([foreign], 1, success=False)[1] == []
    last = won.copy()
    last[1187:1235, 376:531] = 0  # 只有一组实拍，模拟没有下一关。
    for n in (1, 2, 4):
        names, clicks, report = run([first, second, first, won] * (n-1) + [first, second, first, last, home], n)
        assert names[-1] == "AtHomepage_Template" and len(clicks) == n * 4
        assert report["start_clicks"] == report["three_star_results"] == n
        assert names.count("TowerAdvance") == n - 1
    for stars, file in ((0, "08-forest-zero"), (2, "33-forest-88-result")):
        stop = read_frame(EVIDENCE / f"challenge-20261227/{file}.png")
        _, clicks, report = run([first, second, first, stop], 2)
        assert report["last_stars"] == stars and len(clicks) == 3
    # 切到第二队但画面不动。不得沿用上一队的检查结果。
    assert len(run([first], 2, success=False)[1]) == 1


if __name__ == "__main__":
    replay()

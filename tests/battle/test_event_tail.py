"""活动选关回归。只回放关卡列表和体力不足收尾，不给任何设备发送输入。"""

from __future__ import annotations

import pytest
import json
from pathlib import Path
import subprocess
import sys

from tools.measure.event_list import DAILY, LAST_STAGE, NAV, TAIL, pair
from tools.paths import EVIDENCE, ROOT


def test_event_list_requires_challenges_before_a_click():
    nodes = {**json.loads(DAILY.read_text(encoding="utf8")), **json.loads(NAV.read_text(encoding="utf8"))}
    select = nodes["IntoLatestEventBattleLevel"]
    assert nodes["IntoEventBattlePage_Daily"]["next"] == ["IntoLatestEventBattleLevel", "SwipeToFind"]
    assert select["recognition"]["param"]["all_of"] == [
        "BattleDailyLevelIcon", "BattleEventLevelPage", "BattleEventSkull"]
    assert select["recognition"]["param"]["box_index"] == 0
    assert nodes["BattleEventSkull"]["recognition"]["param"]["index"] == 1
    assert nodes["BattleDailyLevelIcon"]["recognition"]["param"]["index"] == -1
    scroll = nodes["SwipeToFind"]
    assert scroll["max_hit"] == 1 and scroll["next"] == ["IntoLatestEventBattleLevel"]
    action = scroll["action"]["param"]
    assert action["end"][0][1] - action["begin"][1] == 320
    assert action["duration"] == 900 and action["end_hold"] == 250


@pytest.mark.evidence
def test_native_event_tail():
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", __name__], cwd=ROOT,
                            capture_output=True, encoding="utf8", errors="replace", timeout=100)
    assert result.returncode == 0, result.stdout[-1500:] + result.stderr[-1000:]


def verify(folder: Path | None = None) -> None:
    from tools.probe_pipeline import (DEFAULT_RESOURCE, LoggingLevelEnum, OfflineController, Tasker,
                                      _run_reco, load_bundle, read_frame)

    class ListReplay(OfflineController):
        def get_features(self):
            return 0

        def advance(self, *args):
            self.actions.append(args)
            self.frame = next(self.frames, self.frame)
            return True

        click = swipe = advance

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(folder or DEFAULT_RESOURCE)
    tasker = Tasker()
    ctrl = ListReplay()
    trace = json.loads((TAIL.parent / "02-tail.json").read_text(encoding="utf8"))
    assert trace["status"] == "succeeded" and trace["battle"]["start_clicks"] == 0 and not trace.get("sweep")
    before = TAIL / "010-SwipeToFind.png"
    measured = pair(before, LAST_STAGE)
    assert measured["target_shift"] == 320 and measured["measured_shift"] == 324
    assert len(measured["start"]["challenge"]) == 4 and len(measured["stop"]["challenge"]) == 2
    assert measured["stop"]["candidate"] == [427, 529]
    ctrl.frame = read_frame(TAIL / "009-IntoEventBattlePage_Daily.png")
    ctrl.actions = []
    ctrl.frames = iter(read_frame(path) for path in [
        before, LAST_STAGE, TAIL / "012-EnergyNotEnough_Daily_Event_Battle.png",
        TAIL / "015-AtHomepage_Template.png"])
    assert ctrl.post_connection().wait().succeeded and tasker.bind(resource, ctrl)
    result = tasker.post_task("IntoEventBattlePage_Daily").wait().get()
    names = [node.name for node in result.nodes]
    assert result.status.succeeded and names == trace["nodes"][8:], (names, ctrl.actions)
    assert len(ctrl.actions) == 4 and ctrl.actions[1:3] == [(486, 403, 486, 723, 900), (427, 529)], ctrl.actions

    # 只探测识别器。含上一关三星、但已看不到末尾挑战标记的旧帧必须拒绝。
    node = resource.get_node_data("IntoLatestEventBattleLevel")["recognition"]

    def accepts(image):
        detail = _run_reco(tasker, node["type"], node["param"], image)
        assert detail is not None
        return detail.hit

    assert accepts(read_frame(LAST_STAGE)) and not accepts(read_frame(before))
    occluded = read_frame(LAST_STAGE)
    occluded[960:1060, 120:260] = 0
    assert not accepts(occluded)
    old = sorted((EVIDENCE / "routines-20261228").glob("66-??-max-frames/*-IntoLatestEventBattleLevel.png"))
    assert len(old) == 5
    for path in old:
        assert not accepts(read_frame(path)), path
    print(json.dumps({"status": "succeeded", "actions": ctrl.actions, "old_frames_rejected": len(old),
                      "measured_shift": measured["measured_shift"], "nodes": names}))


if __name__ == "__main__":
    verify(Path(sys.argv[1]) if len(sys.argv) > 1 else None)

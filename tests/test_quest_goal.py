"""日常只领已解锁奖励。对 75、100、105 活跃和重复执行进行原生回放。"""
import subprocess
import sys
from pathlib import Path

import jsonc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))
PI = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf8"))
TASK, = (t for t in PI["task"] if t["entry"] == "QuestRewards")


def test_no_extra_activity_or_spending_route():
    from custom import registered_names
    assert not TASK.get("pipeline_override") and not TASK.get("option")
    assert not any("Goal" in name for name in registered_names())
    assert "日活补足方式" not in PI["option"] and "QuestAudit" not in {t["entry"] for t in PI["task"]}
    assert all(not t.get("option") for p in PI["preset"] for t in p["task"] if t["name"] == TASK["name"])
    nodes = {k: v for f in (ROOT / "assets/resource/base/pipeline").rglob("*.json")
             for k, v in jsonc.loads(f.read_text(encoding="utf8")).items() if not k.startswith("$")}
    assert all(not k.startswith("QuestGoal") for k in nodes)
    for suffix in ("Claimed", "Locked"):
        assert nodes["QuestDailyFinal"+suffix]["next"] == ["[Anchor]QuestStayOnTabs", "CheckHomepage_Template"]


def test_native_daily_claim_and_stop():
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", "tests.test_quest_goal"],
                            cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=180)
    assert not result.returncode, result.stdout + result.stderr

def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from device import DEFAULT_RESOURCE, Tasker, load_bundle, register_agent_customs, session_summary
    from tools.measure.quest_goal import REFRESH, frame
    from tools.measure.startup import LoginSlides, bind
    from probe_pipeline import read_frame

    def swipe(self, x1, y1, x2, y2, duration):
        self.inputs.append(["swipe", x1, y1, x2, y2])
        self.frame = next(self.frames, self.frame)
        return True

    LoginSlides.swipe = swipe
    Tasker.set_stdout_level(0)
    Tasker.set_log_dir(str(ROOT / "debug/goal-replay"))
    resource = load_bundle(DEFAULT_RESOURCE)
    register_agent_customs(resource)
    home = frame("22-quest-after-work", 2)
    locked = read_frame(REFRESH / "02-morning-frames/10-QuestDaily/014-QuestDailyFinalLocked.png")
    complete = frame("22-quest-after-work", 14)
    controller, tasker = bind(resource, [home])
    # 每个动作后只前进一张图。QuestOpenRegular -> 领奖 -> 弹窗 -> 100 档 -> 主页。
    finish = [frame("22-quest-after-work", i) for i in (5, 6, 8, 10, 12, 17)]
    block = {key for path in DEFAULT_RESOURCE.joinpath("pipeline").rglob("*.json")
             for key in jsonc.loads(path.read_text("utf8"))
             if key.startswith(("Quest", "Session", "WorkAuto", "Dispatch", "Nav", "CheckHomepage_Template"))}

    def run(pictures):
        controller.inputs.clear()
        controller.frame = pictures[0]
        controller.frames = iter(pictures[1:])
        changes = {n: {"timeout": 3600, "rate_limit": 40, "post_wait_freezes": 0,
                       "pre_wait_freezes": 0, "post_delay": 0} for n in block}
        changes["FlowRetryFirst"] = {"enabled": False}
        result = tasker.post_task("QuestDaily", changes).wait().get()
        names = [node.name for node in result.nodes]
        trace = (names, controller.inputs)
        assert result.status.succeeded and names[-1] == "AtHomepage_Template", trace
        assert len(controller.inputs) == len(pictures)-1, trace
        assert not set(names) & {"SessionDailyExchange", "SessionDailyVoucher", "SessionXP",
                                 "WorkAutoMatch", "WorkAutoConfirm", "StoryPotionConfirm"}, trace
        assert not any(n.startswith(("Session", "Dispatch", "Work", "QuestGoal")) for n in names), trace
        assert session_summary("QuestDaily", result.nodes) is None
        return names

    for pictures in ([home, complete, home], [home, *finish], [home, complete, home], [home, locked, home]):
        names = run(pictures)
        assert names.count("QuestOpenRegular") == 1
        assert "TaskStartHome" in names
        assert "QuestDailyFinalLocked" in names or "QuestDailyFinalClaimed" in names


if __name__ == "__main__":
    replay()

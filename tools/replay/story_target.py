"""读取 UI 的主线指定关配置，在新建的 MaaFramework 资源上回放实拍帧。"""
from __future__ import annotations

import json
import sys

import jsonc

from tools.paths import ROOT
sys.path.insert(0, str(ROOT / "agent"))
from tools.pi_input import input_patch

PI = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf8"))
OPTIONS = PI["option"]


def target_patch(chapter, stage, *, hard=False, preview=True, runs=None, manual=False):
    """只允许按 PI 输入规则产生覆盖，观察模式总在准备页截断。"""
    patches = {}
    for key, option in (("主线难度", "困难" if hard else "普通"),
                        ("主线选关", "指定章节和关卡"),
                        ("日常通关方式", "逐场战斗" if manual else "速通")):
        selected, = [c for c in OPTIONS[key]["cases"] if c["name"] == option]
        patches.update(selected["pipeline_override"])
    patches.update(input_patch(OPTIONS["指定主线关卡"], {"chapter": str(chapter), "stage": str(stage)}))
    if runs is not None:
        patches.update(input_patch(OPTIONS["手填刷取场数"], {"runs": str(runs)}))
    if preview:
        for mode in ("Normal", "Hard"):
            for suffix in ("Start", "SweepOpen"):
                patches["Story" + mode + suffix] = {"enabled": False}
            patches["Story" + mode + "Ready"] = {"next": []}
    return patches


def replay():
    from tools.device import DEFAULT_RESOURCE, Tasker, load_bundle, register_agent_customs
    from tools.measure.startup import LoginSlides, bind
    from tools.measure.story_target import NEW, shot, read

    def swipe(self, x1, y1, x2, y2, duration):
        self.inputs.append(["swipe", x1, y1, x2, y2])
        self.frame = next(self.frames, self.frame)
        return True

    LoginSlides.swipe = swipe
    Tasker.set_stdout_level(0)
    Tasker.set_log_dir(str(ROOT / "debug/story-target-replay"))
    resource = load_bundle(DEFAULT_RESOURCE)
    register_agent_customs(resource)
    home, menu, normal, hard = read(0), read(8), read(9), read(10)
    controller, tasker = bind(resource, [home])
    gates = [k for file in (DEFAULT_RESOURCE / "pipeline/battle").glob("story_*.json")
             for k in jsonc.loads(file.read_text(encoding="utf8")) if not k.startswith("$")]

    def run(chapter, stage, frames, *, success=True, **params):
        controller.inputs.clear()
        controller.frame = home
        controller.frames = iter([menu, *frames])
        changes = {k: {"timeout": 1550, "rate_limit": 70, "post_wait_freezes": 0} for k in gates}
        changes["FlowRetryFirst"] = {"enabled": False}
        for k, value in target_patch(chapter, stage, **params).items():
            changes.setdefault(k, {}).update(value)
        task = tasker.post_task("StoryFarm", changes).wait().get()
        names = [n.name for n in task.nodes]
        print(json.dumps({"target": [chapter, stage], "hard": params.get("hard", False),
                          "succeeded": task.status.succeeded, "nodes": names, "inputs": controller.inputs}), flush=True)
        assert bool(task.status.succeeded) == success, names
        assert "TaskStartHome" in names and not {"StoryNormalChapter", "StoryHardChapter"}.intersection(names)
        if params.get("preview", True):
            assert not any(k.endswith(("SweepOpen", "Start")) for k in names)
        return names, list(controller.inputs)

    chapters = [shot(NEW / "Chapters" / f"{i:02d}.png") for i in range(5)]
    stages = [shot(NEW / "Stages" / f"{i:02d}.png") for i in range(6)]
    names, inputs = run(1, 3, [hard, *chapters, stages[0], shot(NEW / "06-prepare13.png")])
    assert names[-1] == "StoryNormalReady" and names.count("StoryTargetChapterLower") == 4
    assert inputs[-1][0] == "click" and 428 <= inputs[-1][-1] <= 566
    names, inputs = run(1, 18, [chapters[-1], *stages, shot(NEW / "09-boss18.png")])
    assert names[-1] == "StoryNormalReady" and names.count("StoryTargetStageHigher") == 5
    names, _ = run(11, 4, [normal, hard, read(11), read(12)], hard=True)
    assert names[-1] == "StoryHardReady"
    # 剧情、错误准备页、无法翻出的章节。
    for pair, frames, count in (
        ((1, 2), [chapters[-1], stages[0]], 3),
        ((11, 4), [normal, read(16), shot(NEW / "06-prepare13.png")], 4),
        ((12, 3), [normal, normal], 3),
    ):
        names, inputs = run(*pair, frames, success=False)
        assert len(inputs) == count, inputs
    # 第一场手动战斗后如果画面跳错关，不得再点出击。
    names, inputs = run(11, 4, [normal, read(16), read(17), read("n14"), shot(NEW / "06-prepare13.png")],
                        success=False, preview=False, manual=True, runs=2)
    assert names.count("StoryNormalStart") == 1 and len(inputs) == 6


if __name__ == "__main__":
    replay()

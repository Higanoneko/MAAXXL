"""活动、剧情与收费边界。实机帧和人为遮挡分开记录，控制器仅在内存中翻页。"""

from __future__ import annotations

import pytest
import subprocess
import sys

from tests import ROOT
from tools.pipeline_nodes import load_pipeline


EVIDENCE = ROOT / "DevDocs/evidence"
EVENT = EVIDENCE / "event-i18n-20261227"
NAV = EVIDENCE / "navigation-20261226"


def test_story_progress_resets_only_for_different_content_or_battle():
    import numpy as np
    from battle.prompt import PromptHistory

    history = PromptHistory()
    one = np.eye(10, dtype=np.uint8) * 255
    other = np.fliplr(one).copy()
    for branch, milestone, sample in [("StoryMainPrompt", 0, one), ("StoryMainPrompt", 0, other),
                                      ("StoryMainPrompt", 2, other), ("StoryBattlePrompt", 3, other)]:
        assert [history.allow(sample, branch, milestone) for _ in range(4)] == [True, True, True, False]
    # 同一任务连续有不同剧情时没有固定总次数。
    for _ in range(10):
        assert history.allow(one, "StoryMainPrompt", 4)
        assert history.allow(other, "StoryMainPrompt", 4)


@pytest.mark.evidence
def test_measured_story_text_is_separable():
    from tools.measure.story_skip import results
    pairs = list(results())
    assert len(pairs) == 21
    assert all((p["similarity"] >= 0.92) == p["same_text"] for p in pairs)


@pytest.mark.evidence
def test_adventure_native():
    result = subprocess.run(
        [sys.executable, "-m", __name__], cwd=ROOT, capture_output=True, timeout=180,
        encoding="utf-8", errors="replace",
    )
    assert result.returncode == 0, (result.stdout + result.stderr)[-1800:]


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from tools.measure.startup import DEFAULT_RESOURCE, LoggingLevelEnum, Tasker, bind, load_bundle
    from probe_pipeline import read_frame

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    from device import register_agent_customs
    register_agent_customs(resource)
    from tests.native_agent import shorten_static_waits
    shorten_static_waits(resource)
    single = read_frame(NAV / "22-event.png")
    ctrl, tasker = bind(resource, [single])
    defaults = {
        name: {"timeout": 90, "rate_limit": 10, "post_wait_freezes": 0}
        for name in load_pipeline(DEFAULT_RESOURCE / "pipeline/battle")
    }

    # 反例保持短超时，不用完整业务时限又等待两轮。剧情循环直接转入真实失败节点。
    defaults["FlowRetryFirst"] = {"enabled": False}

    def run(entry, frames, *, success=True, stop=False, override=None):
        ctrl.inputs.clear()
        ctrl.frame, *rest = frames
        ctrl.frames = iter(rest)
        spec = {k: v.copy() for k, v in defaults.items()}
        spec.setdefault(entry, {}).update(timeout=120, rate_limit=10)
        if stop:
            spec[entry]["next"] = []
        for name, extra in (override or {}).items():
            spec.setdefault(name, {}).update(extra)
        job = tasker.post_task(entry, spec).wait()
        names = [node.name for node in job.get().nodes]
        inputs = [tuple(event[1:]) for event in ctrl.inputs]
        assert success == job.succeeded, (entry, names, inputs)
        return names, inputs

    def isolated(entry, frame, expected):
        _, inputs = run(entry, [frame], success=bool(expected), stop=True)
        assert inputs == ([] if expected is None else [expected]), (entry, inputs, expected)

    # 当天只有一张活动卡。原图下方插入同一卡的略暗副本，模拟第二期，绝不作为实拍依据。
    two = single.copy()
    offset = 395
    two[176 + offset:442 + offset, 80:645] = (single[176:442, 80:645] * .94).astype("uint8")
    none = single.copy()
    none[165:1135, 80:230] = 0
    no_header = two.copy()
    no_header[30:138, 0:96] = 0
    for entry in ("IntoLatestEvent", "IntoLatestEvent_Daily", "QuestEventCard"):
        for frame, expected in ((single, (383, 308)), (two, (383, 308 + offset)),
                                (none, None), (no_header, None)):
            isolated(entry, frame, expected)

    # 保留按钮装饰但遮住文字必须失败。只平移文字时点击必须跟着字走。
    lobby = read_frame(NAV / "23-event-stage.png")
    no_text = lobby.copy()
    no_text[811:856, 493:588] = 0
    shifted = no_text.copy()
    shifted[681:726, 153:248] = lobby[811:856, 493:588]
    for entry in ("IntoEventBattlePage", "IntoEventBattlePage_Daily"):
        isolated(entry, no_text, None)
        for frame, x, y in [(lobby, 539, 834), (shifted, 199, 704)]:
            _, inputs = run(entry, [frame], stop=True)
            assert len(inputs) == 1 and abs(inputs[0][0] - x) <= 8 and abs(inputs[0][1] - y) <= 5, inputs

    home = read_frame(NAV / "15-post-battle-home.png")
    zero = read_frame(EVENT / "59-cn-zero.png")
    ten = read_frame(NAV / "26-event-prepare.png")
    red = read_frame(EVIDENCE / "daily-20261227/90-event-low.png")
    main = read_frame(NAV / "11-prepare.png")
    won = read_frame(NAV / "27-event-result.png")
    two_stars = read_frame(EVIDENCE / "challenge-20261227/33-forest-88-result.png")
    dialogue = read_frame(EVENT / "07-cn-dialogue.png")
    question = read_frame(EVENT / "08-cn-skip.png")
    for frame, tag in ((zero, "AdventureEventZero"), (red, "AdventureEventLow")):
        names, inputs = run("CheckIsBattle_Auto_Event_Story", [frame, home])
        assert tag in names and inputs == [(687, 1214)] and names[-1] == "AtHomepage_Template", (names, inputs)
    hidden = ten.copy()
    hidden[1200:1224, 497:525] = 0
    for frame in (zero, red, main, hidden):
        isolated("StartBattle_Auto_Event_Story", frame, None)
    for bad in (dialogue, lobby, zero, home, red):
        isolated("SkipStoryConfirm", bad, None)
    no_question = question.copy()
    no_question[436:546, 160:560] = 0
    isolated("SkipEventStoryConfirm", no_question, None)

    # 实机 CLEAR 刚出现时星槽尚暗，结果页虽有底框，也不能据此触发下一关。
    early = read_frame(EVENT / "75-cn-dose-return-battle-frames/002-CheckBattleFinish_Auto_Event_Story.png")
    isolated("BattleEventThreeStars", early, None)
    _, inputs = run("NextLevel_Auto_Event_Story", [early], success=False, stop=True,
                    override={"NextLevel_Auto_Event_Story": {"max_hit": 1}})
    assert not inputs

    won = won.copy()
    won[1187:1235, 376:531] = 0  # 此处只回放一场，模拟没有下一关。
    for mode, start in (("Main", main), ("Event", ten)):
        launch = "StartBattle_Auto_" + mode + "_Story"
        # 合成时序：出击后有剧情。只允许回本场结算，不能以剧情结束代替三星。
        for result, ending in ((won, "AtHomepage_Template"), (two_stars, "BattleTwoStars")):
            names, inputs = run(launch, [start, dialogue, question, result, home])
            assert names[1:5] == ["StoryBattleSkip", "StoryBattlePrompt", "StoryBattleSkipConfirm",
                                   "CheckBattleFinish_Auto_" + mode + "_Story"], (names, inputs)
            assert names[-1] == ending and len(inputs) == (4 if result is won else 3), (names, inputs)
        names, inputs = run(launch, [start, dialogue, question, start], success=False)
        assert len(inputs) == 3 and names.count(launch) == 1, (names, inputs)

    # 重复回到相同剧情时，首次加两轮确认后不再点第四次，不得越过结算重开战斗。
    for entry, prompt, confirm, initial in (
        ("SkipStory", "StoryMainPrompt", "SkipStoryConfirm", []),
        ("SkipEventStory", "StoryEventPrompt", "SkipEventStoryConfirm", []),
        ("StartBattle_Auto_Main_Story", "StoryBattlePrompt", "StoryBattleSkipConfirm", [main]),
        ("StartBattle_Auto_Event_Story", "StoryBattlePrompt", "StoryBattleSkipConfirm", [ten]),
    ):
        names, inputs = run(entry, initial + [dialogue, question] * 4 + [two_stars], success=False)
        assert names.count(prompt) == 4 and names.count(confirm) == 3, (names, inputs)
        assert names[-1] == "FlowTransitionFailed" and len(inputs) == 7 + len(initial), (names, inputs)
    other = read_frame(EVENT / "18-cn-main-skip.png")
    names, inputs = run("SkipStory", [dialogue, question, dialogue, other] * 3 + [two_stars])
    assert names.count("SkipStoryConfirm") == 6 and names[-1] == "BattleTwoStars", (names, inputs)
    assert len(inputs) == 12 and "FlowTransitionFailed" not in names


if __name__ == "__main__":
    replay()

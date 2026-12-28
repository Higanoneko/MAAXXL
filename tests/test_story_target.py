"""指定主线只认可同一张卡的三星、编号和二次准备页复核。"""

import subprocess
import sys
from pathlib import Path

import pytest

from battle.story import Label, Search, parse_title, row_for_label, stages
from tools.measure.story_target import NEW, rebuild, shot
from tools.replay.story_target import target_patch

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("chapter,stage", [(0, 3), (-1, 1), (100, 1), (1, 0), (1, 1000),
                                            ("1", True), ("01", "02"), ("3.5", 2), (1, "1 2")])
def test_invalid_numbers_never_compile(chapter, stage):
    with pytest.raises(ValueError):
        target_patch(chapter, stage)


def test_chapter_and_stage_are_integers_and_always_verified():
    p = target_patch("11", "36", preview=False, runs=12, hard=True)
    assert p["StoryTargetChapterScan"]["attach"] == {"chapter": 11, "stage": 36}
    assert p["FarmReserve"]["max_hit"] == 12 and p["StoryFarm"]["attach"]["hard"]
    for mode in ("Normal", "Hard"):
        assert p["StoryFarm" + mode]["next"][0] == "StoryTargetChapterScan"
        assert "Story"+mode+"Find" not in p["StoryFarm"+mode]["next"]
        assert "[JumpBack]BackToHomepage_Template" not in p["StoryFarm"+mode]["next"]
        assert "StoryTargetVerify" in p["Story"+mode+"Prepared"]["recognition"]["param"]["all_of"]
    for title in ("困难11-36", "困難 １１－３６", "Hard 11 - 36", "ハード 11–36", "어려움 11-36"):
        assert parse_title(title) == (11, 36)
    for bad in ("11", "111-36", "11-3600", "11-36 / 11-37", "11 36"):
        assert parse_title(bad) is None


def test_chapters_rows_and_boundaries():
    rebuild(False)
    first = shot(NEW / "Stages/00.png")
    assert [r.stage for r in stages(first) if row_for_label(first, r, False)] == [3]
    # 1-19 和 1-21 之间是 H 剧情卡，没有 1-20 数字。
    upper = shot(NEW / "Stages/06.png")
    assert [r.stage for r in stages(upper)] == [21, 19, 18]
    assert Search(1, 20, False).decide("Stage", stages(upper)) == "StoryTargetMissing"
    second = shot(NEW / "Stages/01.png")
    third = shot(NEW / "Stages/02.png")
    plan = Search(1, 7, False)
    assert plan.decide("Stage", stages(second)) == "StoryTargetStageHigher"
    assert plan.decide("Stage", stages(third)) == "StoryTargetStageLocate"
    assert row_for_label(third, plan.target, False)
    from battle.story import chapters, same_page
    before = chapters(shot(NEW / "11-normal-13-frames/012-StoryTargetChapterScan.png"))
    after = chapters(shot(NEW / "11-normal-13.png"))
    assert before != after and same_page(before, after)
    moving = stages(shot(NEW / "12-normal-13-frames/021-StoryTargetStageScan.png"))
    settled = stages(shot(NEW / "12-normal-13.png"))
    assert [l.stage for l in moving] == [l.stage for l in settled] and not same_page(moving, settled)
    first_six = stages(shot(NEW / "15-normal-118-frames/029-StoryTargetStageScan.png"))
    shifted = stages(shot(NEW / "15-normal-118.png"))
    assert same_page(first_six, shifted) and shifted[0].stage == 16
    assert not same_page(before, after[:-1]) and not same_page(before, tuple(reversed(after)))
    assert not same_page(before, chapters(shot(NEW / "Chapters/02.png")))
    assert plan.decide("Stage", stages(second)) == "StoryTargetMissing"
    a = Label(2, 4, (300, 400, 10, 4))
    b = Label(2, 3, (300, 630, 10, 4))
    with pytest.raises(ValueError, match="不一致"):
        plan.decide("Stage", (a, b))
    with pytest.raises(ValueError, match="冲突"):
        Search(2, 4, True).decide("Stage", (b, a))


def test_story_exact_replay():
    proc = subprocess.run([sys.executable, "-X", "utf8", "-m", "tools.replay.story_target"], cwd=ROOT,
                          capture_output=True, encoding="utf8", errors="replace", timeout=195)
    assert not proc.returncode, proc.stdout + proc.stderr

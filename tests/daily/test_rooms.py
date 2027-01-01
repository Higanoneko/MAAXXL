"""三舱实拍量取和含 Agent 注册的离线入口回放。"""

import pytest
import subprocess
import sys

from rooms.plan import same_roster_card
from rooms.vision import bar_state, cards, ribbon_stats, roster_key, selection
from tools.measure.rooms import EVIDENCE, ROOT, board_marks, read

pytestmark = pytest.mark.evidence


def shot(n):
    if isinstance(n, int):
        return read(next(EVIDENCE.glob(f"{n:02d}-*.png")))
    return read(EVIDENCE / (n + ".png"))


def test_all_non_v_colors_and_busy_marker():
    eligible = set()
    for no in (10, 11, 13, 14, 15, 16):
        image = shot(no)
        visible = cards(image)
        eligible.update(c.level for c in visible if c.eligible)
        assert not any((c.busy or c.level == 5) and c.eligible for c in visible)
        selected = [c for c in visible if selection(image, c)]
        if no in (11, 14):
            assert len(selected) == 1 and selected[0].busy
            assert selected[0].level == (3 if no == 11 else 0)
        else:
            assert not selected
    assert eligible == set(range(5))
    assert any(c.level == 5 for c in cards(shot(16)))
    assert ribbon_stats(shot(15), 113, 666)[2] < 420 < ribbon_stats(shot(11), 340, 590)[2]
    assert any(c.x == 113 and c.y == 666 and c.eligible for c in cards(shot(15)))


def test_empty_corners_and_slide_are_distinct():
    before = shot(63)
    assert tuple(bar_state(before, i) for i in (1, 2, 3)) == ("active", "max", "active")
    for no, room in [(38, "Third"), (39, "First"), (11, "First"), (66, "Second")]:
        marks = board_marks(shot(no))
        assert marks[f"Session{room}Plus"] >= .85
        assert all(marks[f"Session{room}Corner{side}"] >= 30 for side in "LR")
    slide = board_marks(shot("63-daily-roster/013-SessionPlanList"))
    assert slide["SessionThirdFilm"] < .95 < board_marks(before)["SessionThirdFilm"]
    assert slide["SessionThirdPlus"] >= .85
    assert max(slide[f"SessionThirdCorner{side}"] for side in "LR") < 30


def test_visible_roster_excludes_repeated_cards():
    def candidates(n):
        image = shot(n)
        return roster_key(image, (c for c in cards(image, roster=True) if c.eligible))
    first, second = candidates(56), candidates(58)
    assert len(first) == 4
    assert sum(any(same_roster_card(c, seen) for seen in first) for c in second) == 2


def test_rooms_replay():
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", "tools.replay.rooms"],
        cwd=ROOT, capture_output=True, encoding="utf8", errors="replace", timeout=360,
    )
    assert result.returncode == 0, result.stdout + result.stderr

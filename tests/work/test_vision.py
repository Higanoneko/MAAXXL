"""打工列表与编队详情的原始截图回归。只调用纯识别，不连接设备。"""

from collections import Counter

import cv2
import numpy as np
import pytest

from tools.measure.work_dispatch import CLAIMS, DISPATCH, read, verify_icons
from utils.paths import IMAGE_DIR
from work.vision import (
    ART_GOODS, GOODS, bonus_areas, crop_reward, has_trailing_partial, matches_reward,
    read_rows, read_team, row_edges,
)

pytestmark = pytest.mark.evidence


def frame(stem):
    directory = CLAIMS if "-work-" in stem else DISPATCH
    return read(directory / f"{stem}.png")


def test_templates_are_exact_crops():
    verify_icons()


def test_priority_template_mapping_on_synthetic_patches():
    # 九种物品名称和缩放接线。真实打工页的正样本另测。
    from work.offers import PRIORITY
    assert set(GOODS) | set(ART_GOODS) == set(PRIORITY)
    board = frame("01-board")
    team = frame("03-sticker-formed")
    for name, stem in GOODS.items():
        icon = read(IMAGE_DIR / "goods" / f"{stem}.png")
        board[261:313, 143:195] = icon
        team[1077:1123, 223:269] = cv2.resize(icon, (46, 46))
        assert read_rows(board)[0].reward == read_team(team).reward == name
        assert matches_reward(crop_reward(board, 226), team)


@pytest.mark.parametrize(("board_size", "team_size"), [(72, 62), (72, 64), (73, 66)])
def test_recruit_flyer_in_memory_only(board_size, team_size):
    from tools.measure.work_dispatch import simulated_flyer

    board, team = simulated_flyer(board_size, team_size)
    assert read_rows(board)[0].reward == "征才广告"
    assert read_team(team).reward == "征才广告"
    assert matches_reward(crop_reward(board, 226), team)


def test_condition_views_tolerate_animation_but_not_another_condition():
    from tools.measure.work_dispatch import compare_conditions
    from work.vision import condition_patch
    observations = list(compare_conditions())
    assert len(observations) == 21
    assert all((row["similarity"] >= 0.98) == row["same"] for row in observations)
    assert all(row["changes"] > 0 for row in observations if row["same"])
    masked = frame("03-sticker-formed")
    masked[920:975, 225:415] = 39
    assert condition_patch(masked) is None


def test_only_complete_rows_in_list():
    rows = read_rows(frame("86-work-entry"))
    assert [row.top for row in rows] == [226, 391, 555, 720, 884]
    assert all(row.status == "completed" for row in rows)
    assert [row.reward for row in rows] == ["培欲房卡", None, None, None, None]
    assert len(Counter(row.fingerprint for row in rows)) == 3
    assert [row.occurrence for row in rows] == [0, 0, 0, 1, 2]


def test_trailing_row_keeps_scroll_stall_from_being_mistaken_for_bottom():
    image = frame("86-work-entry")
    rows = read_rows(image)
    assert row_edges(image)[-3:] == (884, 1024, 1048)
    assert has_trailing_partial(image, rows)
    assert has_trailing_partial(image, ())
    assert has_trailing_partial(None, rows)
    for stem in ("01-board", "11-bottom", "24-dispatched", "25-running", "30-two-running",
                 "87-work-scroll", "88-work-bottom"):
        image = frame(stem)
        rows = read_rows(image)
        assert len(rows) == 5 and not has_trailing_partial(image, rows), stem
        assert has_trailing_partial(image, rows[:-1]), stem


def test_scrolled_rows_do_not_use_screen_coordinates_or_collapse_duplicates():
    reference = read_rows(frame("87-work-scroll"))
    assert [r.top for r in reference] == [329, 493, 658, 822, 986]
    assert len({r.fingerprint for r in reference}) == 3
    assert [r.occurrence for r in reference] == [0, 1, 2, 0, 0]
    assert [r.reward for r in reference] == ["困难模式入场券"] * 3 + [None, "好宝宝贴纸"]
    for stem in ("88-work-bottom", "90-work-after", "92-work-team-back", "94-work-team-back",
                 "01-board", "04-back", "07-board", "10-board", "11-bottom"):
        rows = read_rows(frame(stem))
        assert all(r.status == "available" for r in rows)
        assert [(r.fingerprint, r.occurrence) for r in rows] == [
            (r.fingerprint, r.occurrence) for r in reference
        ], stem
    assert read_rows(frame("01-board"))[-1].click == (552, 955)


def test_status_and_timers_do_not_change_identity():
    board = frame("01-board")
    rows = read_rows(board)
    board[934:980, 490:612] = 0
    board[979:1010, 285:477] = 0
    board[891:915, 107:165] = 0
    altered = read_rows(board)
    assert altered[-1].fingerprint == rows[-1].fingerprint
    assert altered[-1].status == "unknown"
    assert altered[:-1] == rows[:-1]


def test_running_after_dispatch_keeps_content_identity():
    before = read_rows(frame("23-board"))
    assert len(before) == 5 and before[-1].status == "available"
    for stem in ("24-dispatched", "25-running"):
        current = read_rows(frame(stem))
        assert current[:-1] == before[:-1]
        assert current[-1].status == "running"
        assert current[-1].reward == "好宝宝贴纸"
        assert current[-1].fingerprint == before[-1].fingerprint
    damaged = frame("25-running")
    damaged[976:1015, 247:284] = 0
    assert read_rows(damaged)[-1].status == "unknown"


def test_reward_matching_is_independent_of_priority_and_frame_lifetime():
    board = frame("01-board")
    icons = [crop_reward(board, row.top) for row in read_rows(board)]
    with pytest.raises(ValueError):
        crop_reward(board, 200)
    board.fill(0)
    for group, stems in (
        ({0, 1, 2}, ("05-ticket", "06-ticket-formed")),
        ({3}, ("08-food", "09-food-formed")),
        ({4}, ("02-sticker", "03-sticker-formed")),
    ):
        for stem in stems:
            image = frame(stem)
            assert {i for i, icon in enumerate(icons) if matches_reward(icon, image)} == group
    assert not matches_reward(icons[-1], frame("01-board"))
    assert not matches_reward(icons[-1][:10], frame("02-sticker"))
    copy = frame("02-sticker")
    copy[1074:1139, 205:281] = 0
    assert not matches_reward(icons[-1], copy)


@pytest.mark.parametrize("stem,four,formed,base,extra,reward", [
    ("91-work-team", True, False, None, None, "困难模式入场券"),
    ("93-work-team", False, False, None, None, "好宝宝贴纸"),
    ("02-sticker", False, False, None, None, "好宝宝贴纸"),
    ("03-sticker-formed", False, True, 5, 2, "好宝宝贴纸"),
    ("05-ticket", True, False, None, None, "困难模式入场券"),
    ("06-ticket-formed", True, True, 5, 5, "困难模式入场券"),
    ("08-food", True, False, None, None, None),
    ("09-food-formed", True, True, 5, 5, None),
    ("21-ticket-two", False, False, None, None, "困难模式入场券"),
    ("22-ticket-wood-formed", False, True, 5, 1, "困难模式入场券"),
])
def test_team_and_priority_reward(stem, four, formed, base, extra, reward):
    image = frame(stem)
    assert not read_rows(image)
    team = read_team(image)
    assert (team.four_star, team.formed, team.base, team.extra, team.reward) == (four, formed, base, extra, reward)
    assert team.members == (5 if formed else 0)
    assert team.eligible == formed


def test_team_entry_animation_cannot_lock_a_displaced_condition():
    from tools.measure.work_dispatch import LIVE, ROUTINES, panel_alignment, read
    from work.vision import condition_key, condition_patch
    rows = list(panel_alignment())
    bad, = [row for row in rows if not row["accepted"]]
    assert bad["image"].endswith("/090-DispatchEmpty.png") and bad["offsets"] == [-4, -5, -5]
    assert len(rows) == 48 and all(row["min_score"] >= 0.98 for row in rows)
    assert all(row["offsets"] == [0, 0, 0] for row in rows if row["accepted"])
    shifted = read(LIVE / "090-DispatchEmpty.png")
    ready = read(ROUTINES / "28-work-preview.png")
    assert condition_key(shifted) == condition_key(ready) == "support"
    assert read_team(shifted) is None and condition_patch(shifted) is None
    assert read_team(ready).need.kind == "support" and read_team(ready).members == 0
    assert condition_patch(ready) is not None
    assert condition_key(read(LIVE / "076-DispatchEmpty.png")) == "disrupt"
    t = read_team(read(LIVE / "078-DispatchFilled.png"))
    assert (t.need.kind, t.members, t.base, t.extra, t.reward) == ("disrupt", 5, 3, 1, None)


def test_mixed_or_ambiguous_team_is_not_confirmed():
    image = frame("03-sticker-formed")
    image[920:975, 225:415] = 0
    assert read_team(image).four_star is None
    image[605:632, 87:114] = 0
    team = read_team(image)
    assert team.formed is None and team.base is None and team.extra is None
    image = frame("02-sticker")
    image[705:741, 121:157] = 0
    assert read_team(image).formed is None


def test_only_rgb_components_in_the_correct_slot_count():
    image = frame("03-sticker-formed")
    assert bonus_areas(image, extra=False) == (98, 99, 98, 97, 99)
    assert bonus_areas(image, extra=True) == (97, 0, 0, 0, 99)
    # 不连通的离散噪声合计大于一个加成的面积。
    image[775:803:2, 217:236:2] = (139, 221, 0)
    assert read_team(image).extra == 2
    image[781:787, 222:230] = (139, 221, 0)
    assert read_team(image).extra is None
    image[775:803, 87:106] = (0, 195, 255)
    assert read_team(image).base is None


def test_non_work_and_malformed_frames_are_rejected():
    for image in (frame("85-work-preview"), frame("89-work-claim"), frame("95-work-home"),
                  frame("15-trial"), np.zeros((720, 1280, 3), np.uint8), None):
        assert read_rows(image) == ()
        assert read_team(image) is None
    image = frame("01-board")
    image[145:205, 240:299] = 0
    assert not read_rows(image)
    assert read_team(frame("01-board")) is None

"""实拍进度条、分数与任务标题、跨屏重叠和只读门禁。"""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import cv2
import jsonc
import numpy as np
import pytest

from quests.audit import Page, Progress, Survey, match_title, titles
from quests.vision import Bar, bars, fraction_box, korean_title_box, parse_fraction, read_page
from tools.device import quest_summary

ROOT = Path(__file__).resolve().parents[1]
CAPTURES = ROOT / "DevDocs/evidence/story-daily-20261227"
PIPELINE = ROOT / "assets/resource/base/pipeline/rewards/audit.json"


def image(n):
    path, = CAPTURES.glob(f"{n:02d}-*.png")
    return cv2.imdecode(np.fromfile(path, np.uint8), 1)


def page(keys, start=456, locale="zh_CN"):
    return Page(tuple(Progress(key, 0, 1, "pending", locale) for key in keys),
                tuple(start + i * 171 for i in range(len(keys))))


def test_all_mission_titles_have_unambiguous_ids():
    for key, labels in titles().items():
        period = "Daily" if key < 11000 else "Weekly"
        for lang, title in labels.items():
            hit = match_title(period, title, lang == "ko_KR")
            assert hit and hit[0] == key, title
    assert match_title("Daily", "進行召唤1次", False) == (10008, "zh_TW")
    for bad in ("", "0/1", "通过任意关卡1次", "领取奖励", "任意伙伴", "通過任意主困關卡1次"):
        assert match_title("Daily", bad, False) is None


def test_color_counts_and_fraction_boxes_are_based_on_real_frames():
    first, weekly = image(1), image(29)
    assert [b.y for b in bars(first)] == [456, 628, 799, 970]
    assert bars(weekly)[0] == Bar(456, 47, 0, 430)
    assert fraction_box(first, 456) == (533, 417, 70, 34)
    assert fraction_box(first, 799) == (563, 760, 40, 34)
    assert bars(first)[0].status(60, 60) == "claimable"
    assert bars(weekly)[0].status(3, 30) == "pending"
    assert bars(weekly)[0].status(30, 30) is None
    assert bars(weekly)[0].status(4, 30) is None
    assert bars(weekly)[2].status(5, 5) == "claimed"
    korean = image(47)
    assert korean_title_box(korean, 943, fraction_box(korean, 943)) == (111, 904, 113, 34)
    assert match_title("Daily", "접속1회달성", True) == (10001, "ko_KR")
    assert match_title("Daily", "접속1회달성帝帝帝하家이", True) is None
    assert not bars(first[:700])
    assert not bars(np.zeros_like(first))


@pytest.mark.parametrize("raw", ["01/1", "1/0", "0", "1/1 +", "-1/5", "0/01", "1,0/2", "1//1"])
def test_invalid_fractions(raw):
    assert parse_fraction(raw) is None


def test_title_number_and_color_must_all_agree():
    frame = image(29)
    tokens = ["3/30", "通过任意主线关卡30次", "0/30", "通过任意困难关卡30次",
              "5/5", "登入5次", "5/5", "完成公会签到5次"]

    def run(words):
        feed = iter(words)
        return read_page(frame, "Weekly", lambda *_: next(feed, ""))

    valid = run(tokens)
    assert [r.key for r in valid.rows] == [11004, 11005, 11001, 11002]
    assert parse_fraction("０ ／ ３０") == (0, 30)
    for first in ["2/20", "31/30", "3/3", "0/30", ""]:
        assert run([first, *tokens[1:]]) is None
    assert run(["3/30", "???", *tokens[2:]]) is None
    assert Bar(456, 466, 11, 0).status(1, 1) is None


def test_progress_requires_verified_top_unique_overlap_and_stable_bottom():
    top = page([10001, 10002, 10003, 10004])
    mid = page([10003, 10004, 10005], 592)
    bottom = page([10003, 10004, 10005], 556)
    s = Survey()
    assert [s.scan(p) for p in (mid, top, top, mid, bottom, bottom)] == [
        "Up", "Up", "Down", "Down", "Down", "Done"]
    assert [r.key for r in s.rows] == [10001, 10002, 10003, 10004, 10005]
    assert s.summary("Daily").startswith("每日任务共 5 项")
    with pytest.raises(ValueError):
        s.scan(top)


def test_bad_top_missing_rows_changed_lists_wrong_direction_and_reset_never_pass():
    p = page([10001, 10002, 10003, 10004])
    s = Survey()
    with pytest.raises(ValueError):
        s.summary("Daily")
    mid = page([10003, 10004, 10005], 540)
    assert s.scan(mid) == "Up"
    with pytest.raises(ValueError, match="顶部"):
        s.scan(mid)
    for bad in (p, page([10003, 10003]), page([10005, 10006]), page([10004, 10001]),
                replace(p, bars=(456, 627, 900, 970)), page([10001, 10002, 10003], 500),
                replace(mid, rows=(replace(mid.rows[0], current=1), *mid.rows[1:]))):
        s = Survey()
        s.scan(p)
        s.scan(p)
        with pytest.raises(ValueError):
            s.scan(bad)
        assert not s.finished
    with pytest.raises(ValueError, match="跨日"):
        Survey(day="1999-12-31").scan(p)


@pytest.mark.parametrize("locale,prefix", [
    ("zh_TW", "每週任務"), ("en_US", "Weekly"), ("ja_JP", "ウィークリー"), ("ko_KR", "주간")])
def test_summary_uses_game_language(locale, prefix):
    s = Survey(rows=page([11003, 11004, 11005], locale=locale).rows, finished=True)
    assert s.summary("Weekly").startswith(prefix)
    assert titles()[11005][locale] in s.summary("Weekly")


def test_audit_only_opens_tabs_and_scrolls_and_requires_done_to_publish():
    nodes = json.loads(PIPELINE.read_text(encoding="utf-8"))
    pi = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
    assert "QuestAudit" in nodes
    assert not any(t["entry"] == "QuestAudit" for t in pi["task"])
    for name, node in nodes.items():
        for target in node.get("next", []):
            assert target in nodes or target in {"[JumpBack]QuestOpenRegular", "[JumpBack]BackToHomepage_Template",
                                                 "CheckHomepage_Template"}
        if node.get("action", {}).get("type") == "Click":
            assert name.endswith("Switch")
            assert node["action"]["param"]["target"] in ([120, 1132], [360, 1132])
        if name.endswith("Scan"):
            assert node["attach"]["routes"] == node["next"]
    data = {"period": "Daily", "list": [{"id": 10001}]}
    reco = SimpleNamespace(hit=True, algorithm="Custom", best_result=SimpleNamespace(detail=json.dumps(data)))
    scan = SimpleNamespace(name="QuestAuditDailyScan", completed=True, recognition=reco)
    done = SimpleNamespace(name="QuestAuditDailyDone", completed=True, recognition=SimpleNamespace(hit=True))
    assert quest_summary([scan]) == {}
    assert quest_summary([done, scan]) == {}
    assert quest_summary([scan, done]) == {"Daily": data["list"]}


def test_same_25_missions_across_live_languages_and_restore():
    # 冻结领取前状态。3/30 的普通主线与 0/30 的困难不能合并。
    reports = []
    for n, locale in zip((38, 41, 43, 45, 48), ("zh_CN", "zh_TW", "en_US", "ja_JP", "ko_KR")):
        path, = CAPTURES.glob(f"{n}-*.json")
        run = json.loads(path.read_text(encoding="utf-8-sig"))
        assert run["status"] == "succeeded" and run["nodes"][-1] == "AtHomepage_Template"
        assert not any("Claim" in name or "Reward" in name for name in run["nodes"])
        daily, weekly = (run["quests"][key] for key in ("Daily", "Weekly"))
        assert len(daily) == 14 and len(weekly) == 11
        assert sum(row["status"] == "claimable" for row in daily) == 2
        assert sum(row["status"] == "claimed" for row in weekly) == 9
        assert all(row["name"] == titles()[row["id"]][locale] for row in daily + weekly)
        reports.append([(r["id"], r["current"], r["goal"], r["status"]) for r in daily + weekly])
    assert all(r == reports[0] for r in reports)
    assert (11004, 3, 30, "pending") in reports[0]
    assert (11005, 0, 30, "pending") in reports[0]
    assert (CAPTURES / "49-ko-cn/returned.png").is_file()

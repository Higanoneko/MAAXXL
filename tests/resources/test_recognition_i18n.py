"""识别词表是开发来源。只改副本，避免对设备或源码写入。"""

from __future__ import annotations

import csv
import json
from pathlib import Path
import shutil
import tempfile

import pytest

from tools.sync_recognition_i18n import (
    BASE, language_neutral, sync, validate_ocr, validate_overrides, validate_visual, visual_digest,
)
from utils.game_text import LANGUAGES, TABLE, read_rows, variants


def test_game_labels_round_trip_and_ship_with_resources():
    rows = sync()
    assert set(LANGUAGES) == {"zh_CN", "zh_TW", "en_US", "ja_JP", "ko_KR"}
    assert {row["kind"] for row in rows} == {"ocr", "template", "badge", "text"}
    labels = variants()
    assert labels["template", "GachaFreeBadge"] == ("rewards/gache_free.png",)
    assert "^抽牌$" in labels["ocr", "SessionDrawLabel"]
    assert "^加速培欲$" in labels["ocr", "SessionFastLabel"]
    assert labels["badge", "free"] == ("daily_market_free_item.png",)


@pytest.mark.parametrize("pattern", ["^领取$", "Free", "^OK$", "지급", "確認", ".*", ".+", "^.*$"])
def test_unregistered_words_and_catch_all_are_rejected(pattern):
    assert not language_neutral("NewButton", [pattern])
    ocr = {"type": "OCR", "param": {"expected": [pattern]}}
    for reco in (ocr, {"type": "And", "param": {"all_of": ["Page", ocr]}}):
        with pytest.raises(ValueError, match="未登记"):
            validate_ocr("NewButton", reco, {})


def test_recognition_sync_changes_only_selected_labels_and_keeps_order():
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        for folder in ("pipeline", "image", "i18n"):
            shutil.copytree(BASE / folder, base / folder)

        table = base / "test.csv"
        rows = list(read_rows(TABLE))
        # 测试哨兵不代表游戏的真实翻译，不参与生产运行。
        row = next(r for r in rows if r["key"] == "SessionDrawLabel")
        row["en_US"] = row["ja_JP"] = "^TEST_DRAW_ONLY$"
        next(r for r in rows if r["key"] == "BattleLevelNew")["ja_JP"] = "automation/event_index.png"
        with table.open("w", encoding="utf-8", newline="") as out:
            writer = csv.DictWriter(out, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        path = base / "pipeline/daily/session.json"
        before = json.loads(path.read_text(encoding="utf-8"))
        with pytest.raises(ValueError, match="未同步"):
            sync(base, table=table)
        sync(base, table=table, write=True)
        sync(base, table=table)
        before["SessionDrawLabelBase"]["recognition"]["param"]["expected"] = ["^抽牌$", "^TEST_DRAW_ONLY$"]
        assert before == json.loads(path.read_text(encoding="utf-8"))
        nav = json.loads((base / "pipeline/battle/navigation.json").read_text(encoding="utf-8"))
        assert nav["BattleLevelNew"]["recognition"]["param"]["template"][-1] == "automation/event_index.png"
        for node in ("SessionDailyPlay", "SessionXPPlay", "SessionAccelerate"):
            assert node in before
        # 同一进程重复检查相同路径，不能继续用上一次的内容。
        table.write_text(table.read_text(encoding="utf-8").replace("TEST_DRAW_ONLY", "SECOND_DRAW"),
                         encoding="utf-8")
        with pytest.raises(ValueError, match="未同步"):
            sync(base, table=table)


def test_unchanged_filename_cannot_hide_a_button_text_change(tmp_path):
    (tmp_path / "image").mkdir()
    (tmp_path / "i18n").mkdir()
    path = tmp_path / "image/button.png"
    shutil.copyfile(BASE / "image/navigation/home.png", path)
    (tmp_path / "i18n/visual.csv").write_text(
        "path,kind,sha256\nbutton.png,icon," + visual_digest(tmp_path, path.name) + "\n", encoding="utf-8")
    validate_visual(tmp_path, {path.name}, {})
    with pytest.raises(ValueError, match="含文字"):
        validate_visual(tmp_path, {path.name}, {("template", "Other"): (path.name,)})
    with pytest.raises(ValueError, match="未分类"):
        validate_visual(tmp_path, {"new.png"}, {})
    shutil.copyfile(BASE / "image/rewards/gache_free.png", path)
    with pytest.raises(ValueError, match="已变更"):
        validate_visual(tmp_path, {path.name}, {})


def test_inline_images_and_interface_overrides_require_review(tmp_path):
    found = set()
    part = {"type": "TemplateMatch", "param": {"template": ["new.png"]}}
    validate_ocr("Menu", {"type": "Or", "param": {"any_of": ["Header", part]}}, {}, visual=found)
    assert found == {"new.png"}
    found.clear()
    validate_ocr("Menu", {"type": "And", "param": {"all_of": [
        "Header", {"sub_name": "icon", "recognition": part},
    ]}}, {}, visual=found)
    assert found == {"new.png"}
    case = {"pipeline_override": {"Menu": {"recognition": part}}}
    (tmp_path / "interface.json").write_text(
        json.dumps({"option": {"Language": {"cases": [case]}}}), encoding="utf-8")
    with pytest.raises(ValueError, match="单独覆盖"):
        validate_overrides(tmp_path / "resource/base")


@pytest.mark.parametrize("invalid", ["missing_language", "duplicate"])
def test_catalog_requires_complete_and_unique_localization(tmp_path, invalid):
    from tools.sync_recognition_i18n import validate_catalog

    rows = list(read_rows(TABLE))
    sample = next(row for row in rows if row["key"] == "BattleEventTicket")
    if invalid == "duplicate":
        rows.append(sample.copy())
    else:
        sample["ko_KR"] = ""
    table = tmp_path / "bad.csv"
    with table.open("w", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(ValueError, match="重复登记|缺少语言"):
        validate_catalog(BASE, table)


@pytest.mark.evidence
def test_all_language_captures_replayed_in_real_framework():
    import subprocess
    import sys

    root = BASE.parents[2]
    replay = subprocess.run(
        [sys.executable, "-m", "tools.measure.game_languages"], cwd=root, capture_output=True,
        encoding="utf-8", errors="replace", timeout=180,
    )
    assert replay.returncode == 0, replay.stderr[-1700:]
    rows = [json.loads(line) for line in replay.stdout.splitlines() if line.startswith("{")]
    assert [row["locale"] for row in rows] == list(LANGUAGES)
    for row in rows:
        assert len(row["checks"]) >= 31 and all(row["checks"].values()), row
        assert row["checks"]["home_without_name"] and row["checks"]["work_without_name"]
        assert all(row["checks"][f"work_reject_without_{name}"]
                   for name in ("MainPage_Template", "NavDrink", "WorkHomePin"))


def test_market_korean_title_and_quantity_fail_closed():
    from types import SimpleNamespace

    import numpy as np

    from market import panel
    from market.payment import parse_quantity

    x, y, width, height = panel.TITLE_ROI
    frame = np.zeros((1280, 720, 3), dtype=np.uint8)
    frame[y:y + height, x:x + width] = 255

    class Reader:
        def __init__(self, default, korean):
            self.results = {"": default, "ko_kr": korean}
            self.models = []

        def run_recognition_direct(self, kind, param, image):
            assert kind == "OCR"
            assert param.roi == (0, 0, width, height)
            assert image.shape == (height, width, 3) and np.all(image == 255)
            self.models.append(param.model)
            return SimpleNamespace(hit=True, filtered_results=[
                SimpleNamespace(text=name) for name in self.results[param.model]
            ])

    item = "心得兑换券"
    unknown = Reader(["??"], ["소감교환권", "Gold"])
    assert panel.match_unique(panel.read_titles(unknown, frame), item) == "소감교환권"
    assert unknown.models == ["", "ko_kr"]
    other = Reader(["金酒铃"], ["소감교환권"])
    assert not panel.match_unique(panel.read_titles(other, frame), item)
    assert other.models == [""]
    assert not panel.match_unique(["소감교환권", "金酒铃"], item)
    for prefix in ("구매수량", "구매 수량 ", "구매  수량 "):
        assert parse_quantity([prefix + "1/1"]) == (1, 1)
        assert parse_quantity([prefix + "11"]) == (None, None)

def test_ci_evidence_index_is_exact_and_never_ignores_a_changed_screenshot(tmp_path, monkeypatch):
    from tools import sync_recognition_i18n as i18n

    monkeypatch.setattr(i18n, "EVIDENCE", tmp_path)
    monkeypatch.setattr(i18n, "FIXTURES", tmp_path)
    monkeypatch.delenv("MAAXXL_CI_EVIDENCE_INDEX", raising=False)
    sample = tmp_path / "receipt.png"
    rows = [{"evidence": "receipt.png|labels.csv"}]
    sample.write_bytes(b"sample")
    i18n.evidence_index(rows, write=True)
    i18n.evidence_index(rows)
    sample.rename(tmp_path / "saved.png")
    with monkeypatch.context() as clean:
        clean.setattr(i18n, "EVIDENCE", tmp_path / "no-private-captures")
        i18n.evidence_index(rows)
        with pytest.raises(ValueError, match="未找到证据"):
            i18n.evidence_index(rows, write=True)
    with pytest.raises(ValueError, match="未找到证据"):
        i18n.evidence_index(rows)
    monkeypatch.setenv("MAAXXL_CI_EVIDENCE_INDEX", "1")
    i18n.evidence_index(rows)
    with pytest.raises(ValueError, match="未找到证据"):
        i18n.evidence_index(rows, write=True)
    with pytest.raises(ValueError, match="索引与识别词表"):
        i18n.evidence_index([{"evidence": "other.png"}])
    sample.write_bytes(b"changed")
    with pytest.raises(ValueError, match="实拍已变更"):
        i18n.evidence_index(rows)

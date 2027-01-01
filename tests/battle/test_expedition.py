"""只读秘境证据。用原生 MaaFW 记录每次出击和下一关点击，不连接设备。"""

import pytest
import json
import subprocess
import sys

import jsonc

from tests import ROOT
from tools.measure.expedition import EVIDENCE, PIPELINE, measurements, read, verify_icons


NODES = json.loads(PIPELINE.read_text(encoding="utf-8"))
PI = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))


def image(i):
    return read(next(EVIDENCE.glob(f"{i:02d}-*.png")))


def test_expedition_uses_zero_cost_and_always_checks_chests():
    task = next(t for t in PI["task"] if t["entry"] == "BattleExpedition")
    assert not task["default_check"] and not task.get("option")
    assert [p["name"] for p in PI["preset"] for t in p["task"] if t["name"] == task["name"]] == ["推图"]
    assert "max_hit" not in NODES["ExpeditionStart"] and "max_hit" not in NODES["ExpeditionNext"]
    for name in ("ExpeditionNoTarget", *(f"ExpeditionChest{grade}Done" for grade in (20, 40, 60))):
        assert NODES[name]["next"] == ["ExpeditionAnyGlow", "ExpeditionSettled", "ExpeditionBoxes"]
    assert NODES["ExpeditionAnyGlow"]["next"] == ["ExpeditionBoxes"]
    assert NODES["ExpeditionExit"]["next"] == ["ExpeditionRewards"]
    assert NODES["ExpeditionStart"]["recognition"]["param"]["all_of"] == ["ExpeditionZero"]
    assert NODES["ExpeditionNext"]["recognition"]["param"]["all_of"] == ["BattleNextReady", "BattleRepeatReady"]


@pytest.mark.evidence
def test_card_measurements_follow_the_same_row():
    verify_icons()
    for n, y in [(1, 988), (4, 668)]:
        row = measurements(image(n), NODES)
        assert row["star_box"] == (495, y, 86, 30)
        assert row["ExpeditionNewStars"] > .98 and row["ExpeditionSameStars"] > .98
        assert min(row[f"ExpeditionGray{i}"] for i in (1, 2, 3)) >= 180
        assert row["ExpeditionEdge"] >= 150
    for n in (2, 5, 6, 8, 9, 10):
        row = measurements(image(n), NODES)
        assert row["ExpeditionNewStars"] < .94


@pytest.mark.evidence
def test_chest_requires_particles_in_the_same_slot_and_never_starts_a_fight():
    for n, grade in ((13, None), (15, 20), (17, None), *((n, 40) for n in range(20, 25))):
        row = measurements(image(n), NODES)
        for slot in (20, 40, 60):
            key = f"ExpeditionChest{slot}"
            assert (row[key+"Glow"] >= 22) == (slot == grade)
            if slot == grade:
                assert .87 < row[key+"Orange"] < .98
            assert NODES[key]["max_hit"] == 1
            assert NODES[key]["recognition"]["param"] == {
                "all_of": [key+"Glow", "ExpeditionPage", key+"Orange"], "box_index": 2,
            }
    assert "ExpeditionRewards" not in {t["entry"] for t in PI["task"]}
    assert "ExpeditionStart" not in str(NODES["ExpeditionRewards"])


def test_completion_cannot_be_inferred_from_chest_60():
    from battle.expedition import Expedition
    import pytest
    assert Expedition(total=60).cleared is None
    assert Expedition(total=63).cleared
    assert not Expedition(floor=20, stars=3, total=60).cleared
    assert not Expedition(floor=21, stars=0).cleared
    assert Expedition(floor=21, stars=1).cleared
    with pytest.raises(ValueError, match="不连续"):
        Expedition(floor=3, stars=3).advance("ExpeditionReady", 3)
    with pytest.raises(ValueError, match="不一致"):
        Expedition(floor=3).advance("ExpeditionThreeStars", 4)
    for locale in ["zh_cn", "zh_tw", "en_us", "ja_jp", "ko_kr"]:
        text = Expedition(floor=21, stars=3, total=63).summary(locale)
        assert "21" in text and "63/63" in text


@pytest.mark.evidence
def test_expedition_in_isolated_runtime():
    run = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", __name__], cwd=ROOT,
        capture_output=True, encoding="utf-8", errors="replace", timeout=240,
    )
    assert run.returncode == 0, run.stdout + run.stderr


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from tools.measure.startup import bind
    from probe_pipeline import DEFAULT_RESOURCE, load_bundle, read_frame

    frames = {i: image(i) for i in range(12)}
    evidence = EVIDENCE.parent
    frames.update({
        "go": read_frame(evidence / "discovery-20261226/19-go.png"),
        "zero": read_frame(evidence / "challenge-20261227/08-forest-zero.png"),
        "two": read_frame(evidence / "challenge-20261227/33-forest-88-result.png"),
        "other": read_frame(evidence / "challenge-20261227/40-forest-93-ready.png"),
        "positive_cost": read_frame(evidence / "navigation-20261226/11-prepare.png"),
        "material": read_frame(evidence / "assistant-20261226/30-gym-prepare.png"),
        "trial": read_frame(evidence / "assistant-20261226/39-trial-prep.png"),
    })
    from device import register_agent_customs
    from tools.node_reports import battle_summary
    bundle = load_bundle(DEFAULT_RESOURCE)
    register_agent_customs(bundle)
    from tests.native_agent import shorten_static_waits
    shorten_static_waits(bundle)
    controller, tasker = bind(bundle, [frames[11]])
    short = {key: {"timeout": 950, "rate_limit": 60, "post_wait_freezes": 0} for key in NODES}

    short["FlowRetryFirst"] = {"enabled": False}
    def check(seq, clicks, final, entry="BattleExpedition", preview=False, progress=None):
        controller.inputs.clear()
        controller.frame = frames[seq[0]]
        controller.frames = iter(frames[i] for i in seq[1:])
        opt = dict(short)
        if preview:
            opt["ExpeditionReady"] = {"next": []}
        task = tasker.post_task(entry, opt).wait()
        names = [n.name for n in task.get().nodes]
        trace = seq, controller.inputs, names
        if progress:
            report = battle_summary(entry, task.get().nodes)["expedition"]
            assert all(report[k] == value for k, value in progress.items()), (trace, report)
        assert task.succeeded == bool(final), trace
        if final:
            assert names[-1] == final, trace
        assert len(controller.inputs) == len(clicks), trace
        for (a, x, y), (tx, ty) in zip(controller.inputs, clicks, strict=True):
            assert a == "click" and abs(x - tx) <= 6 and abs(y - ty) <= 6, trace
        return names

    open_level, shifted, launch, advance, home = (360, 1003), (360, 683), (354, 1213), (456, 1204), (687, 1214)
    check([4, 8], [shifted], "ExpeditionReady", entry="ExpeditionInspect", preview=True)
    route = [(365, 1067), (583, 794), (358, 280), open_level]
    end = "AtHomepage_Template"
    for key, folder, number in (("full", "34-expedition-recheck", 6), ("21done", "31-expedition-extra", 5),
                                ("20done", "27-expedition-final", 12), ("20ready", "27-expedition-final", 9),
                                ("20list", "27-expedition-final", 6)):
        frames[key] = read_frame(next((EVIDENCE / f"{folder}-frames").glob(f"{number:03}-*.png")))
    frames[30] = image(30)
    check([11, "go", 0, "full", 11], [*route[:3], home], end,
          progress={"floor": 21, "total": 63, "cleared": True, "claimed": []})
    # 从其他准备页启动时，先回家，再打 20、21 层，回访检查星箱，最后再回家。
    frames["mid"] = read_frame(evidence / "routines-20261228/17-hard-114.png")
    names = check(["mid", 11, "go", 0, "20list", "20ready", "20done", 30, "21done",
                   11, "go", 0, "full", 11],
                  [home, *route[:3], (360, 480), launch, advance, launch, home, *route[:3], home],
                  end, progress={"floor": 21, "stars": 3, "total": 63, "cleared": True})
    assert names.count("NavGoHome") == 3 and names.count("ExpeditionStart") == 2
    names = check(["20ready", "20done", 30, "21done", 11, "go", 0, "full", 11],
                  [launch, advance, launch, home, *route[:3], home], end, entry="ExpeditionReady",
                  progress={"floor": 21, "stars": 3, "cleared": True, "total": 63})
    assert names.count("ExpeditionStart") == 2 and names.count("ExpeditionNext") == 1
    # 实拍低星结算，保留本关标题，回到秘境只检查奖励。
    frames[13] = image(13)
    for bad, stop, stars in [("zero", "ExpeditionZeroStars", 0), ("two", "ExpeditionTwoStars", 2)]:
        frames[bad][898:947, 71:434] = frames[9][898:947, 71:434]
        names = check([11, "go", 0, 1, 2, bad, 11, "go", 0, 13, 11],
                      [*route, launch, home, *route[:3], home], end,
                      progress={"floor": 3, "stars": stars, "cleared": False, "claimed": []})
        assert stop in names and "ExpeditionNext" not in names
    for bad in ["positive_cost", "other", "trial", "material", 5, 6]:
        check([bad], [], None, entry="ExpeditionReady")
        check([2, 9, bad], [launch, advance], None, entry="ExpeditionReady")
    for x, y, w, h in [(378, 1198, 55, 27), (29, 144, 50, 44), (88, 494, 42, 110)]:
        frames["partial"] = frames[2].copy()
        frames["partial"][y:y+h, x:x+w] = 0
        check(["partial"], [], None, entry="ExpeditionReady")
    for x, y, w, h in [(588, 943, 6, 120), (495, 988, 28, 30), (548, 985, 36, 35)]:
        frames["partial"] = frames[1].copy()
        frames["partial"][y:y+h, x:x+w] = 0
        check(["partial"], [], None, entry="ExpeditionInspect")
    # 仅留下完成和锁定的关卡。即使邻卡亮边仍在，也不能改点旁边的行。
    frames["closed"] = frames[4].copy()
    frames["closed"][610:755] = frames[4][450:595]
    settled = check(["closed", 11], [home], end, entry="ExpeditionInspect")
    assert "ExpeditionSettled" in settled and "ExpeditionBoxes" not in settled
    for i in [1, 2, 4]:
        check([i, 11], [home], end, entry="CheckHomepage_Template")
    for i in (13, 15, 16, 17, 20):
        frames[i] = image(i)
    for base, path, indexes in ((40, "25-reward-40", (3, 4, 7)), (60, "29-reward-60", (7, 8, 11))):
        for offset, num in enumerate(indexes):
            frames[base+offset] = read_frame(next((EVIDENCE / f"{path}-frames").glob(f"{num:03}-*.png")))
    names = check(["20ready", "20done", 30, "21done", 11, "go", 0, 60, 61, 62, 11],
                  [launch, advance, launch, home, *route[:3], (575, 1109), (362, 901), home],
                  end, entry="ExpeditionReady", progress={"floor": 21, "cleared": True, "claimed": [60]})
    assert "ExpeditionSummary" in names
    reward = "ExpeditionRewards"
    for grade, num, x in ((20, 15, 295), (40, 40, 435), (60, 60, 575)):
        names = check([11, "go", 0, num, num+1, num+2, 11], [*route[:3], (x, 1109), (362, 901), home],
                      end, entry=reward)
        assert names.count(f"ExpeditionChest{grade}Done") == 1
        assert names.count("ExpeditionBoxes") == 1 and "ExpeditionSettled" in names
        assert "ExpeditionEnterLevel" not in names and "ExpeditionStart" not in names
        check([num+2, 11], [home], end, entry=reward)
    # 把 20 星可领槽放进 60 星样本。先领取高档，低档留在原位，必须继续复核。
    for i in (60, 62):
        frames[f"both{i}"] = frames[i].copy()
        frames[f"both{i}"][1077:1128, 263:327] = frames[15][1077:1128, 263:327]
    both = check(["both60", 61, "both62", 16, 62, 11],
                 [(575, 1109), (362, 901), (295, 1109), (362, 901), home], end, entry=reward)
    assert both.count("ExpeditionBoxes") == 2 and both.count("ExpeditionAnyGlow") == 1
    check([13, 11], [home], end, entry=reward)
    check([15], [(295, 1109)], None, entry=reward)
    check([40, 41, 40], [(435, 1109), (362, 901)], None, entry=reward)
    frames["missing"] = frames[15].copy()
    frames["missing"][1090:1126, 274:316] = 0
    check(["missing"], [], None, entry=reward)


if __name__ == "__main__":
    replay()

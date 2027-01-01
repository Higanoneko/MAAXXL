"""月卡只领已激活的每日奖励。购买、打折续费和无效按钮均无提交路径。"""

import pytest
import json
import subprocess
import sys

import jsonc

from tests import ROOT
from tools.measure.monthly_pass import BASE, CROPS, EVIDENCE, IMAGES, PIPELINE, read, rebuild, samples

NODES = json.loads(PIPELINE.read_text(encoding="utf8"))


def test_pass_requires_active_daily_claim_and_receipt():
    pi = jsonc.loads((BASE.parents[1] / "interface.json").read_text(encoding="utf8"))
    assert not any(t["entry"] == "MonthPass" for t in pi["task"])
    task, = (t for t in pi["task"] if t["entry"] == "QuestRewards")
    assert task["group"] == ["quests"] and not task["default_check"]
    assert NODES["MonthPass"]["max_hit"] == 1
    for side in ("Upper", "Lower"):
        param = NODES[f"Pass{side}LabelKorean"]["recognition"]["param"]
        assert param["model"] == "ko_kr" and not param["only_rec"]
        assert param["expected"] == ["^수령$"]
    for p in pi["preset"]:
        assert [t["name"] for t in p["task"]].count(task["name"]) == int(p["name"] in ("日常", "日常Lite"))
    for kind in ("PassUpper", "PassLower"):
        assert NODES[kind+"Active"]["recognition"]["param"]["all_of"] == [
            "PassPage", kind+"Graphic", kind+"Info", kind+"Clock", kind+"Reward"]
        claim = NODES[kind+"Claim"]
        assert claim["recognition"]["param"] == {"all_of": [
            kind+"Active", kind+"Alert", kind+"Gold", kind+"Label"], "box_index": 2}
        assert claim["next"] == ["PassReceipt"] and claim["max_hit"] == 1
        assert claim["anchor"] == {"PassReturn": kind+"After"}
        assert NODES[kind+"Got"]["recognition"]["param"]["all_of"][-2:] == [kind+"Tick", kind+"Gray"]
    from tests.native_agent import inputs_after_waits
    assert set(inputs_after_waits(NODES, ("PassPage",))) == {
        "PassMallOpen", "PassTab", "PassUpperClaim", "PassLowerClaim", "PassReceipt"}


@pytest.mark.evidence
def test_pass_crops_and_states():
    rebuild(EVIDENCE, IMAGES / "pass", CROPS)
    rows = dict(samples(NODES, ["03-month", "34-upper-after", "35-pass-lower/007-PassBothDone"]))
    for index, r in enumerate(rows.values()):
        for n, k in enumerate(("PassUpper", "PassLower")):
            assert r[k+"Graphic"] >= .94 and r[k+"Clock"] >= .93
            assert (r[k+"Gold"] >= 4900) == (index <= n)
            assert (r[k+"Tick"] >= 238) == (index > n)
            assert (r[k+"Gray"] >= 4450) == (index > n)


@pytest.mark.evidence
def test_pass_replay():
    result = subprocess.run([sys.executable, "-m", __name__], cwd=ROOT, timeout=140,
                            capture_output=True, encoding="utf8", errors="replace")
    assert result.returncode == 0, result.stdout + result.stderr


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from tests.native_agent import bind_static_inspections
    from probe_pipeline import DEFAULT_RESOURCE, LoggingLevelEnum, Tasker, load_bundle
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    def frame(name):
        return read(EVIDENCE / (name + ".png"))

    home, shop, both, upper, receipt1, receipt2, done = map(frame, (
        "01-current", "02-store", "03-month", "34-upper-after", "33-pass-upper/006-PassReceipt",
        "35-pass-lower/004-PassReceipt", "35-pass-lower/007-PassBothDone"))
    ctrl, tasker = bind_static_inspections(load_bundle(DEFAULT_RESOURCE), [home], NODES)

    def run(frames, expected, success=True):
        ctrl.frame = frames[0]
        ctrl.frames = iter(frames[1:])
        ctrl.inputs.clear()
        patches = {k: {"timeout": 950, "rate_limit": 80} for k in NODES}
        # 领取后的半程样本仅验证月卡分支。
        if frames[0] is not home:
            patches["TaskStartHome"] = {"enabled": False}
        result = tasker.post_task("MonthPass", patches).wait().get()
        names = [n.name for n in result.nodes]
        trace = (ctrl.inputs, names)
        assert result.status.succeeded == success, trace
        assert len(ctrl.inputs) == len(expected), trace
        for (act, x, y), (cx, cy) in zip(ctrl.inputs, expected):
            assert act == "click" and abs(cx-x) <= 6 and abs(cy-y) <= 6, trace
        if success:
            assert names[-1] == "AtHomepage_Template", trace
        return names

    first, second, close, back = (512, 671), (512, 1026), (360, 901), (33, 1212)
    path = run([home, shop, both, receipt1, upper, receipt2, done, home],
               [(651, 285), (334, 1182), first, close, second, close, back])
    assert path.count("PassPage") == 1 and "PassContinueLower" in path and "PassBothDone" in path
    ssl = read(ROOT / "DevDocs/evidence/stability-20261230/19-quest-navigation-last.png")
    retry = (360, 746)
    run([home, ssl, shop, done, home], [(651, 285), retry, (334, 1182), back])
    run([shop, ssl, done, home], [(334, 1182), retry, back])
    run([shop, ssl, ssl, ssl], [(334, 1182), retry, retry], False)
    unknown = ssl.copy()
    unknown[505:689, 116:604] = 0
    run([shop, unknown], [(334, 1182)], False)
    # 不在领奖后重放提交。只为商店和页签入口安排恢复。
    run([both, ssl], [first], False)
    run([upper, receipt2, done, home], [second, close, back])
    run([done, home], [back])
    run([both, both], [first], False)
    run([both, receipt1, both], [first, close], False)
    for y, x, w, h in [(755, 92, 54, 49), (987, 571, 38, 34), (1006, 477, 72, 40), (990, 330, 68, 49)]:
        bad = upper.copy()
        bad[y:y+h, x:x+w] = 0
        # 任一条件缺失都不得点亮着的第二张卡。剩下的月卡页签仍有红标，须报告未完成。
        run([bad], [], False)
    inactive = done.copy()
    inactive[393:449, 95:242] = 0
    inactive[751:802, 95:242] = 0
    run([inactive, home], [back])


if __name__ == "__main__":
    replay()

"""双班从当次商务护照读取 10/12。固定人数与全打工不进商店。"""

from dataclasses import replace
import json
import subprocess
import sys
from time import monotonic

import jsonc
import pytest
from tests import ROOT

sys.path.insert(0, str(ROOT / "agent"))

from work.dispatch import Dispatch
from work.quota import pass_status, resolve_limit
from work.vision import WorkRow

PI = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf8"))
QUOTA = json.loads((ROOT / "assets/resource/base/pipeline/daily/work_quota.json").read_text(encoding="utf8"))
EVIDENCE = ROOT / "DevDocs/evidence/gacha-skip-20261229"


def test_half_uses_only_explicit_shop_status_and_fixed_targets_bypass_it():
    assert resolve_limit("half", False) == 5
    assert resolve_limit("half", True) == 6
    for n in range(1, 7):
        assert resolve_limit(n, True) == resolve_limit(n, False) == resolve_limit(n) == n


@pytest.mark.parametrize("status", [None, 0, 1, "10", "half", 12])
def test_missing_or_ambiguous_quota_stops(status):
    with pytest.raises(ValueError):
        resolve_limit("half", status)


def test_unconfirmed_is_not_ordinary_and_frame_pairs_are_required():
    from types import SimpleNamespace
    from custom.reco.dispatch import DispatchView

    assert pass_status(active=True, inactive=True) is None
    assert pass_status(active=False, inactive=False) is None
    session = SimpleNamespace(work_business=None, work_probe=None)
    context = SimpleNamespace()
    def read(page, active, inactive):
        states = {"WorkQuotaPage": page, "WorkQuotaActive": active, "WorkQuotaInactive": inactive}
        context.run_recognition = lambda key, _: SimpleNamespace(hit=states[key], box=[1, 2, 3, 4])
        return DispatchView.check(context, session, "WorkQuotaBack", None)
    assert read(True, True, False) is None
    assert read(True, False, True) is None
    assert read(True, False, True) == [1, 2, 3, 4]
    assert session.work_business is False
    assert read(False, False, False) is None
    assert read(True, False, False) is None
    assert read(True, True, True) is None
    assert session.work_business is None
    assert read(True, True, False) is None
    assert read(True, True, False) == [1, 2, 3, 4]
    assert session.work_business is True


def test_pass_gate_can_only_click_mall_tab_and_return():
    nodes = {n for n, v in QUOTA.items() if v.get("action", {}).get("type") == "Click"}
    assert nodes == {"WorkQuotaMall", "WorkQuotaTab", "WorkQuotaBack", "WorkQuotaUnclear"}
    assert QUOTA["WorkQuotaStart"]["enabled"] is True
    assert not QUOTA["WorkQuotaPage"].get("post_delay")
    assert not QUOTA["WorkQuotaPage"].get("post_wait_freezes")
    action = QUOTA["WorkQuotaPage"]["action"]["param"]
    assert action["custom_action"] == "Flow.WaitStable"
    wait = action["custom_action_param"]
    assert wait["target"] == [91, 752, 55, 54]
    assert wait["time"] == 2500 and wait["rate_limit"] <= 200 and wait["timeout"] >= 5000
    assert QUOTA["WorkQuotaPage"]["on_error"] == ["WorkQuotaUnclear", "WorkQuotaRecover"]
    for name in ("WorkQuotaStart", "WorkQuotaMall", "WorkQuotaTab"):
        assert QUOTA[name]["on_error"] == ["WorkQuotaRecover"]
    assert QUOTA["WorkQuotaRecover"]["next"] == ["WorkAutoOpen", "[JumpBack]BackToHomepage_Template"]
    assert QUOTA["WorkQuotaUnclear"]["recognition"]["param"]["all_of"] == ["WorkQuotaPage"]
    assert all(QUOTA[n]["max_hit"] == 1 for n in nodes)
    assert all(QUOTA[n]["action"] == {"type": "Click", "param": {"target_method": "Center"}} for n in nodes)
    assert QUOTA["WorkQuotaPage"]["recognition"]["param"] == {
        "all_of": ["PassPage", "PassLowerGraphic", "PassLowerInfo", "NavBack"], "box_index": 3}
    assert all(target in QUOTA or target in ("WorkAutoOpen", "[JumpBack]BackToHomepage_Template", "[JumpBack]NavSslRetry")
               for v in QUOTA.values() for k in ("next", "on_error") for target in v.get(k, []))
    assert not any("OCR" in str(node) for node in QUOTA.values())


def test_six_on_two_pages_cannot_run_unverified_batch():
    state = Dispatch(6, lambda _: None, quick=True)
    rows = tuple(WorkRow(str(i), i, "available", None, (550, 298), 226 + 164*i) for i in range(6))
    first = rows[:5]
    last = tuple(replace(r, top=r.top-164) for r in rows[1:])
    assert state.scan(first) == "DispatchUp"
    assert state.scan(first) == "DispatchDown"
    assert state.scan(last) == "DispatchDown"
    assert state.scan(last) in {"DispatchOpenRow", "DispatchUp"}
    assert state.quick and not state.batch_allowed()


@pytest.mark.evidence
def test_job_limit_replay(monkeypatch):
    monkeypatch.setenv("MAAXXL_LOG_LEVEL", "DEBUG")
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", __name__],
                            cwd=ROOT, capture_output=True, timeout=230, encoding="utf8", errors="replace")
    assert result.returncode == 0, result.stdout[-2000:] + result.stderr[-1700:]
    assert "在岗 4 项，目标 6 项" in result.stdout
    assert "每天 10 项，分两班，每班 5 项" in result.stdout
    assert "每天 12 项，分两班，每班 6 项" in result.stdout
    assert "上一班还有 4 项在岗" in result.stdout
    assert "在岗 6 项，目标 6 项" in result.stdout
    assert "上一班还有 5 项在岗" in result.stdout
    assert "上一班还有 3 项在岗" in result.stdout
    assert "加载完成后读取生效状态" in result.stdout
    assert result.stdout.split("加载完成后读取生效状态")[0].split("全打工")[-1].count("每天 12 项，分两班，每班 6 项") == 1
    assert "商城未打开仍先领奖" in result.stdout


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from device import DEFAULT_RESOURCE, load_bundle, register_agent_customs
    from tools.measure.startup import LoginSlides, bind
    from tools.measure.work_quota import ACTIVE, INACTIVE, LIVE
    from tools.measure.work_rewards import HALF
    from tools.measure.work_visit import basic_handover_frames, empty_frames, with_empty_visits
    from probe_pipeline import read_frame
    from work.vision import has_trailing_partial, read_rows, read_team

    shots = {i: read_frame(next(LIVE.glob(f"{i:02}-*.png"))) for i in (15, 16, 17, *range(21, 30))}
    visits = (15, 17, 21, 22, 23, 24, 25)
    # 未修改的实拍表有 16 行。12 行待派和 4 行在岗，已在岗的计入 6，绝不能把整表除以 2。
    state = Dispatch(resolve_limit("half", True), print, quick=True)
    for i in visits:
        rows = read_rows(shots[i])
        state.trailing_partial = has_trailing_partial(shots[i], rows)
        target = state.scan(rows)
    assert (len(state.board), state.running, state.limit - state.running) == (16, 4, 2)
    assert target == "DispatchUp" and state.quick and not state.batch_allowed()
    # 观光券之后还有一个名额。两项贴纸同档，都要预读，先看离当前页最近的一项。
    assert state._missing() == [4, 7, 10] and state.target == 10
    assert [state.board[i].reward for i in state._missing()] == ["观光工坊入场券", "好宝宝贴纸", "好宝宝贴纸"]
    # 同批可派行的空队实拍按列表位置对应。预读三项仍只补两项。
    for i, frame in ((4, 54), (7, 28), (10, 40)):
        team = read_team(read_frame(HALF / f"{frame:03}-DispatchEmpty.png"), preview=False)
        assert team.reward == state.board[i].reward
        state.details[i] = team
    assert not state._missing() and state._select() == 4
    assert len(state.queue) == 1 and state.queue[0] in (7, 10)

    resource = load_bundle(DEFAULT_RESOURCE)
    register_agent_customs(resource)

    def swipe(self, x1, y1, x2, y2, duration):
        self.inputs.append(["swipe", x1, y1, x2, y2])
        self.frame = next(self.frames, self.frame)
        return True

    LoginSlides.swipe = swipe
    controller, tasker = bind(resource, [shots[26]])

    def run(case, count, *, active=True, direct=False, unclaimed=False):
        # 将同一实拍中的计时条放在首屏一至两行上，构造已在岗 5 或 6 项。原始实拍不写回。
        board = [shots[i].copy() for i in visits]
        for image in board[:2]:
            for row in read_rows(image)[:count-4]:
                image[row.top+49:row.top+127, 240:612] = shots[25][542:620, 240:612]
        half = case == "打工列表上限的一半"
        # 后几屏才看到上一班时，已在前几屏看过空队。用同一列表的实际详情复核行序。
        previews = {}
        if not half or count == 4:
            previews = {1: (68, 72, 76, 64, 54)[count-4:], 2: (58, 50, 28), 3: (32, 36, 40)}
            if not half:
                previews[4] = (44,)
        board = with_empty_visits(board, {i: list(map(read_frame, empty_frames(HALF, *ids)))
                                           for i, ids in previews.items()})
        before = []
        if half:
            month = (read_frame(ACTIVE) if unclaimed else shots[28]) if active else read_frame(INACTIVE)
            before = [*([] if direct else [shots[27]]), month, shots[29]]
        slides = [*before, *board, shots[26]]
        controller.frame, controller.frames, controller.inputs = shots[26], iter(slides), []
        patch = next(c["pipeline_override"] for c in PI["option"]["派遣数量"]["cases"] if c["name"] == case)
        speed = {k: {"post_delay": 0, "post_wait_freezes": 0, "rate_limit": 45}
                 for k in ("DispatchUp", "DispatchDown", "DispatchScan")}
        job = tasker.post_task("WorkAuto", {**patch, **speed}).wait()
        names = [v.name for v in job.get().nodes]
        assert job.succeeded and names[-1] == "AtHomepage_Template", (controller.inputs, names)
        assert names.count("WorkAutoOpen") == names.count("WorkAutoInspect") == names.count("DispatchFinish") == 1
        assert not {"PassUpperClaim", "PassLowerClaim", "DispatchSubmit", "WorkAutoMatch",
                    "DispatchPickOpen", "DispatchForm"}.intersection(names)
        assert names.count("DispatchOpenRow") == names.count("DispatchLeaveTeam") == sum(map(len, previews.values()))
        assert names.count("WorkQuotaBack") == int(half)
        assert not {"WorkQuotaLevel", "WorkQuotaClose", "WorkQuotaUnclear"}.intersection(names)
        assert names.count("WorkQuotaTab") == int(half and not direct)
        assert len(controller.inputs) == len(slides), controller.inputs
        print(case, count, active, names, controller.inputs)

    run("打工列表上限的一半", 6)
    run("打工列表上限的一半", 5, active=False, direct=True)
    run("打工列表上限的一半", 4, unclaimed=True)
    run("在岗 6 项", 6)

    # 同一套 PI 的全打工分支。使用跨页十项的一键操作实录，不能逐行读详情或扫全表。
    all_case = PI["option"]["派遣数量"]["cases"][-1]
    switch = PI["option"][all_case["option"][0]]
    assert all_case["name"] == "全打工" and switch["default_case"] == "Yes"
    preset = all_case["pipeline_override"]
    enabled = next(c["pipeline_override"] for c in switch["cases"] if c["name"] == "Yes")
    before, panel, after = [
        read_frame(EVIDENCE.parent / "refresh-20261227" / (stem + ".png"))
        for stem in ("13-work-check", "16-work-selected", "18-work-result")
    ]
    for pictures in ([before, panel, after, shots[26]], [after, shots[26]]):
        controller.frame, controller.frames, controller.inputs = shots[26], iter(pictures), []
        job = tasker.post_task("WorkAuto", [preset, enabled]).wait()
        names = [v.name for v in job.get().nodes]
        assert job.succeeded and names[-1] == "AtHomepage_Template", (names, controller.inputs)
        assert names.count("WorkAllIdle") == names.count("WorkDispatch") == 1
        assert names.count("WorkAutoConfirm") == names.count("WorkAutoMatch") == int(len(pictures) == 4)
        assert not {"WorkQuotaStart", "DispatchScan", "DispatchUp", "DispatchDown",
                    "DispatchOpenRow", "DispatchForm", "DispatchSubmit"}.intersection(names)
        assert len(controller.inputs) == len(pictures)
        print("全打工", names, controller.inputs)

    # 月卡加载初期短暂显示未开通，2.3 秒后切换为真实生效图。不能先读旧状态后才等待。
    # 领取两项后，前八项只读，随后看到仍有上一班在岗。
    receipt = [read_frame(path) for path in basic_handover_frames()[4:]]
    stale = read_frame(INACTIVE)
    times = []
    def loading():
        if controller.frame is stale:
            times.append(monotonic())
            if times[-1] - times[0] >= 2.3:
                return shots[28]
        return controller.frame

    # 只替换这台内存控制器的读取函数。
    previous = LoginSlides.screencap
    LoginSlides.screencap = lambda self: loading()
    controller.frame, controller.frames, controller.inputs = shots[26], iter([stale, shots[29], *receipt]), []
    patch = PI["option"]["派遣数量"]["cases"][0]["pipeline_override"]
    job = tasker.post_task("WorkAuto", patch).wait()
    names = [v.name for v in job.get().nodes]
    assert job.succeeded and names[-1] == "AtHomepage_Template", (names, controller.inputs)
    assert times[-1] - times[0] >= 2.3 + 2.5, times[-1] - times[0]
    chain = ["WorkQuotaPage", "WorkQuotaBack", "WorkAutoOpen", "WorkAutoInspect", "WorkAutoClaim",
             "QuestCloseReward", "WorkAutoAfterReceipt", "WorkDispatch", "DispatchFinish"]
    assert [n for n in names if n in chain] == chain, names
    assert names.count("DispatchOpenRow") == names.count("DispatchLeaveTeam") == 8
    assert not {"DispatchPickOpen", "DispatchForm", "DispatchSubmit", "WorkAutoMatch", "WorkAutoConfirm"}.intersection(names)
    assert len(controller.inputs) == len(receipt) + 2
    print("加载完成后读取生效状态", round(times[-1] - times[0], 3), names)
    LoginSlides.screencap = previous

    # 商城点击丢失，仍在已核实的主页。先检查并收完打工报酬，额度不可读时绝不派遣。
    controller.frame, controller.frames, controller.inputs = shots[26], iter([shots[26], *receipt[:3]]), []
    job = tasker.post_task("WorkAuto", {**patch, "WorkQuotaMall": {"timeout": 850}}).wait()
    names = [v.name for v in job.get().nodes]
    assert not job.succeeded and names.count("WorkQuotaRecover") == 1, (names, controller.inputs)
    assert [n for n in names if n in chain] == chain[2:-1], names
    assert not {"DispatchScan", "DispatchOpenRow", "DispatchSubmit", "WorkAutoMatch"}.intersection(names)
    assert len(controller.inputs) == 4
    print("商城未打开仍先领奖", names)

    # 保持页面和按钮可读，仅遮住下方时钟，不能将识别失败当作普通账号。
    unreadable = shots[28].copy()
    unreadable[752:806, 91:146] = 0
    slides = [shots[27], unreadable, shots[29], *receipt[:3]]
    controller.frame, controller.frames, controller.inputs = shots[26], iter(slides), []
    patch = PI["option"]["派遣数量"]["cases"][0]["pipeline_override"]
    job = tasker.post_task("WorkAuto", {**patch, "WorkQuotaPage": {"timeout": 1100}}).wait()
    names = [v.name for v in job.get().nodes]
    assert not job.succeeded and names.count("WorkQuotaUnclear") == 1, (names, controller.inputs)
    assert [n for n in names if n in chain] == [chain[0], *chain[2:-1]]
    assert not {"WorkQuotaBack", "DispatchScan", "DispatchOpenRow", "WorkAutoMatch", "DispatchSubmit"}.intersection(names)
    assert len(controller.inputs) == len(slides), controller.inputs
    print("权益不可读，返回后停派", names, controller.inputs)

    from tools.replay.work_shifts import replay_first_receipt, replay_preview
    opt = PI["option"]["计算最优打工方案"]
    enabled = next(v["pipeline_override"] for v in opt["cases"] if v["name"] == opt["default_case"])
    speed = {k: {"post_delay": 0, "post_wait_freezes": 0, "rate_limit": 45} for k in (
        "DispatchUp", "DispatchDown", "DispatchScan", "DispatchLeaveTeam", "DispatchPickMore", "DispatchOpenRow")}
    for scenario in (replay_preview, replay_first_receipt):
        print(json.dumps(scenario(tasker, controller, [patch, enabled, speed])))


if __name__ == "__main__":
    replay()

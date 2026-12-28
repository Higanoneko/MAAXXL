"""培欲室三舱的无设备回放。替换控制器的输入，只推进到下一张实拍。"""

from __future__ import annotations

import json

import jsonc

from tools.measure.rooms import ROOT, EVIDENCE, OLD
from tools.measure.startup import LoginSlides
from tools.probe_pipeline import DEFAULT_RESOURCE, LoggingLevelEnum, Tasker, load_bundle, read_frame
from tools.device import register_agent_customs

PI = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf8"))


def option(key, value=None):
    definition = PI["option"][key]
    selected = value if value is not None else definition["default_case"]
    return next(c["pipeline_override"] for c in definition["cases"] if c["name"] == selected)


def frame(number):
    if isinstance(number, int):
        return read_frame(next(EVIDENCE.glob(f"{number:02d}-*.png")))
    if isinstance(number, str) and number.startswith("old:"):
        return read_frame(next(OLD.glob(number.removeprefix("old:")+"-*.png")))
    if isinstance(number, str):
        return read_frame(EVIDENCE / (number+".png"))
    return number


def steps(run, *indexes):
    """读取本地按命中节点编号保存的原始帧。只在输入时推进，不预载整场截图。"""
    directory = next(p for p in EVIDENCE.glob(f"{run:02d}-*") if p.is_dir())
    for index in indexes:
        shot, = directory.glob(f"{index:03d}-*.png")
        yield shot.relative_to(EVIDENCE).with_suffix("").as_posix()


class Slides(LoginSlides):
    def swipe(self, x1, y1, x2, y2, duration):
        self.inputs.append(["swipe", x1, y1, x2, y2, duration])
        self.frame = next(self.frames, self.frame)
        return True


def player():
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    register_agent_customs(resource)
    controller = Slides([frame(38)])
    tasker = Tasker()
    if not controller.post_connection().wait().succeeded or not tasker.bind(resource, controller):
        raise RuntimeError("培欲回放控制器连接失败")
    keys = [k for k in resource.node_list if k.startswith(("Session", "CheckHomepage_", "Flow", "Nav"))]

    def play(sequence, *, entry="SessionDaily", settings=None, extra=None, success=True):
        controller.inputs.clear()
        frames = (frame(n) for n in sequence)
        controller.frame, controller.frames = next(frames), frames
        overrides = {k: {"timeout": 2400, "rate_limit": 90, "post_wait_freezes": 0,
                         "on_error": []} for k in keys}
        for patch in [*(option(k, v) for k, v in (settings or {}).items()), extra or {}]:
            for key, value in patch.items():
                overrides.setdefault(key, {}).update(value)
        result = tasker.post_task(entry, overrides).wait().get()
        names = [n.name for n in result.nodes]
        inputs = controller.inputs.copy()
        assert result.status.succeeded == success, (names, inputs)
        return names, inputs

    return play


def preliminary(play):
    for preview, selected in [(13, 14), (10, 11)]:
        seq = [*steps(66, 2), 38, 39, preview, selected]
        names, inputs = play(seq, extra={"SessionPlanSubmit": {"next": []}})
        assert names[-1] == "SessionPlanSubmit" and [i[0] for i in inputs] == [
            "click", "click", "swipe", "click", "click"], (names, inputs)
        assert inputs[-1] == ["click", 360, 1211], inputs
    # 提交后仍停留在选人页时禁止再次提交。解除提示本身无法区分 MAX 和非 MAX。
    names, inputs = play([*steps(66, 2), 38, 39, 13, 14], success=False)
    assert names.count("SessionPlanSubmit") == 1, (names, inputs)


def daily(play):
    # 两次同账号实拍在空舱处衔接。重放解除、清洁后补位、三舱巡查、只兑一次和回家。
    before = list(steps(66, 2, 4, 5, 7, 9, 10, 12, 14, 16))
    after = list(steps(67, 8, 10, 12, 13, 15, 17, 19, 21, 23, 25, 27, 29, 31, 32, 33,
                       34, 35, 36, 39))
    settings = {"培欲处理": "自动选舱抽一次", "日常用券兑换": "Yes"}
    names, inputs = play([*before, 66, *after], settings=settings)
    assert names[-1] == "AtHomepage_Template", names
    for node in ("Release", "ConfirmRelease", "Reopen", "Submit", "Use"):
        assert names.count("SessionPlan" + node) == 1, names
    assert names.count("SessionPlanFull") == 3
    assert names.count("SessionDailyVoucher") == names.count("SessionDailyPlay") == 1
    assert names.count("SessionAccelerate") == 1 and "SessionRound1" not in names
    assert inputs[7:10] == [["click", 162, 667], ["click", 460, 722], ["click", 267, 1211]], inputs
    assert [i[2] for i in inputs if i[0] == "click" and i[1] == 628] == [404, 725, 1046, 404], inputs
    # 同样的解除弹窗不能被无上下文的入口确认。等待中的滑入帧也不能触发解除。
    names, inputs = play([*before[:7], *steps(63, 13)], success=False)
    assert "SessionPlanRelease" not in names and len(inputs) == 7, (names, inputs)
    names, inputs = play([*before, before[-1]], success=False)
    assert names.count("SessionPlanConfirmRelease") == 1 and len(inputs) == 9, (names, inputs)
    # 只领取不巡舱、换人或用卡，已有收益时正常收取。
    names, inputs = play([*steps(66, 2, 4, 5, 7), 59], settings={"培欲处理": "只领取"})
    assert names[-1] == "AtHomepage_Template" and len(inputs) == 4, (names, inputs)
    assert not any(k.startswith("SessionPlan") for k in names)


def fixed(play):
    for label, y in (("第一间", 404), ("第二间", 725), ("第三间", 1046)):
        names, inputs = play(steps(68, 2, 4, 6), settings={"培欲处理": label + "抽一次"},
                             extra={"SessionDailyDecide": {"next": []}})
        assert inputs[1] == ["click", 628, y] and names[-1] == "SessionDailyDecide"
        assert "SessionPlanProbe" not in names
    names, inputs = play(steps(68, 6), entry="SessionXP")
    assert names[-1] == "SessionXPComplete" and not inputs
    for page in (2, 4):
        names, inputs = play(steps(68, page), entry="SessionXP", success=False)
        assert not inputs and "SessionPlanList" not in names
    names, inputs = play(steps(69, 2, 5, 7, 9, 11, 12, 13, 14, 15, 16, 19),
                         settings={"培欲处理": "第三间抽一次", "日常用券兑换": "Yes"})
    assert names[-1] == "AtHomepage_Template" and "SessionPlanProbe" not in names
    assert inputs[1] == ["click", 628, 1046] and names.count("SessionDailyVoucher") == 1


def auto(play):
    game = ["old:" + str(i) for i in (21, 23, 26, 31, 35)]
    names, inputs = play([*game, "old:38"], entry="SessionXP",
                         settings={"XP卡用券兑换": "No", "XP卡局数": "1 局"})
    assert names[-1] == "SessionXPComplete" and not any(k.startswith("SessionPlan") for k in names)
    assert names.count("SessionXPPlay") == 1 and "SessionXPExchange" not in names
    assert not [i for i in inputs if i[0] == "click" and i[1] == 628]
    assert all(names.count(f"SessionRound{i}") == 1 for i in range(1, 4))
    # 默认日常只花已有 PLAY。第二轮的空余次数不会被再次使用。
    names, inputs = play([*steps(69, 2, 5), *game, "old:21", "old:41", "old:42"])
    assert names[-1] == "AtHomepage_Template" and names.count("SessionDailyPlay") == 1
    assert names.count("SessionPlanProbe") == 1 and "SessionDailyExchange" not in names
    assert inputs.count(["click", 360, 909]) == 3, inputs


if __name__ == "__main__":
    play = player()
    preliminary(play)
    daily(play)
    fixed(play)
    auto(play)
    print("培欲三舱、换人、固定舱和紫券结算回放通过")

"""离线量取登录判据，按预设截图顺序检查原生 Startup 分支。无 ADB、无真实输入。"""

from __future__ import annotations

import json
import sys

import numpy as np
from maa.define import LoggingLevelEnum
from maa.library import Library
from maa.tasker import Tasker
from PIL import Image

from tools.device import DEFAULT_RESOURCE, _run_reco, load_bundle
from tools.probe_pipeline import OfflineController


from tools.paths import EVIDENCE
START = EVIDENCE / "startup"
LANG = EVIDENCE / "languages-20261227"
ROLLOVER = EVIDENCE / "startup-complete-20270102"
FIRST_DAY = {
    "timeout": ROLLOVER / "2027.01.02-13.36.24.490_DailyLoginReward.png",
    "retry1": ROLLOVER / "2027.01.02-13.36.29.264_FlowRetryFirst.png",
    "retry2": ROLLOVER / "2027.01.02-13.36.36.157_FlowRetrySecond.png",
}
IMAGES = {
    "title": LANG / "44-ja-now.png",
    "early": LANG / "38-ja-start-frames/002-TapToStart.png",
    "ssl": LANG / "42-ja-start.png",
    "proxy": START / "startup-proxy-flow-after-failure.png",
    "connecting": START / "startup-proxy-after-confirm.png",
    "blocked": START / "startup-region-login-error.png",
    "empty": START / "startup-recommendation-before-replay.png",
    "checked": START / "startup-recommendation-after-checkbox.png",
    "home": EVIDENCE / "navigation-20261226/01-start.png",
    "reward": EVIDENCE / "navigation-20261226/reward-signin.png",
    "signin": START / "startup-signin-reward-before.png",
    "signed": START / "startup-signin-reward-after-popup-close.png",
    "event": START / "startup-event-reward-before.png",
    "event_after": START / "startup-event-reward-after-claim.png",
    "event_winter": EVIDENCE / "event-login-20261231/01-mumu8-event.png",
    "event_timeout": EVIDENCE / "event-login-20261231/2026.12.31-16.50.42.733_TapToStart.png",
    "event_retry": EVIDENCE / "event-login-20261231/2026.12.31-16.50.47.420_FlowRetryFirst.png",
    "market": EVIDENCE / "daily-market/checkbox-checked.png",
    "mall": EVIDENCE / "mall-gift-pack.png",
}


class LoginSlides(OfflineController):
    """启动仅记录包名。点击或按键只切换下一张静态图，最后一张保持不变。"""

    def __init__(self, frames):
        super().__init__()
        self.frames = iter(frames)
        self.frame = next(self.frames)
        self.inputs = []
        self.shell_checks = []

    # 无 ADB 的队尾回放。只记录命令并改变内存状态，不在系统上执行任何命令。
    game_state = None
    stop_works = True

    def shell(self, cmd, timeout):
        if self.game_state is None:
            return None
        self.shell_checks.append((cmd, timeout))
        return self.game_state

    def stop_app(self, intent):
        self.inputs.append(["stop", intent])
        if self.stop_works and self.game_state == "running" and intent == "com.nightfun.xxlwoofia":
            self.game_state = "stopped"
            self.frame = next(self.frames, self.frame)
            return True
        return False

    def get_features(self):
        return 0  # 直接记录 click / click_key

    def start_app(self, intent):
        self.inputs.append(["start", intent])
        return True

    def click(self, x, y):
        self.inputs.append(["click", x, y])
        self.frame = next(self.frames, self.frame)
        return True

    def click_key(self, keycode):
        self.inputs.append(["key", keycode])
        self.frame = next(self.frames, self.frame)
        return True


def bind(resource, frames):
    controller = LoginSlides(frames)
    controller.set_screenshot_target_short_side(720)
    tasker = Tasker()
    if not controller.post_connection().wait().succeeded or not tasker.bind(resource, controller):
        raise RuntimeError("离线控制器初始化失败")
    return controller, tasker


def measure(resource):
    # 让框架按和设备相同的短边配置处理原始 1080×1920 图。
    frames, rows = {}, {}
    controller, tasker = bind(resource, [np.zeros((1280, 720, 3), dtype=np.uint8)])
    for name, source in IMAGES.items():
        with Image.open(source) as image:
            controller.frame = np.asarray(image.convert("RGB"))[:, :, ::-1].copy()
        frame = controller.post_screencap().wait().get()
        if frame is None or frame.shape[:2] != (1280, 720):
            raise RuntimeError(f"截图尺寸不符合基线 {source}")
        frames[name] = frame
        nodes = [
            "StartupRecommendationVisible", "RecommendationCheckbox", "RecommendationBack",
            "StartupRecommendationBox", "StartupRecommendationLeft",
            "StartupRecommendationRight", "StartupRecommendationTick",
            "RewardPopupClose_Daily", "RewardPopupClose_Event",
            "SignInPage", "SignInGlow", "SignInDismissCaption", "SignInChecked",
            "SignInTopLeft", "SignInTopRight", "SignInBottomLeft", "SignInBottomRight",
            "DailyLoginReward", "DailyLoginRewardClose", "EventLoginHeader", "EventLoginDays",
            "EventLoginPage", "EventLoginReward",
        ]
        if name in ("proxy", "connecting", "blocked"):
            nodes += ["StartupProxyButton", "StartupProxyCancel", "StartupProxyLeft", "StartupProxyRight",
                      "StartupProxyFill", "ProxyConfirm", "RegionLoginUnavailable"]
        if name in ("title", "early", "ssl", "proxy", "blocked"):
            nodes += ["StartupTitleLit", "StartupResourceVersion", "StartupTapText", "TapToStart",
                      "StartupSslRetry", "StartupSslButton", "StartupSslHeader", "StartupSslMessage"]
        row = rows[name] = {}
        for node in nodes:
            reco = resource.get_node_data(node)["recognition"]
            detail = _run_reco(tasker, reco["type"], reco["param"], frame)
            if detail is None:
                raise RuntimeError(f"无识别结果 {name} {node}")
            row[node] = {"hit": detail.hit}
            if reco["type"] in ("TemplateMatch", "ColorMatch"):
                row[node]["candidates"] = detail.raw_detail.get("all", [])
            if detail.hit:
                row[node]["box"] = list(detail.box)
    return frames, rows


def replay(resource, frames, sequence):
    controller, tasker = bind(resource, [frames[name] for name in sequence])
    # 失败时尽早退出，不修改候选顺序、判据或动作。
    overrides = {node: {"timeout": 4000} for node in (
        "Startup", "ProxyConfirm", "RecommendationCheckbox", "RecommendationBack",
    )}
    for name in ("DailyLoginReward", "DailyLoginRewardReview", "DailyLoginRewardRetry",
                 "EventLoginReward", "DailyLoginRewardClose", "RewardPopupClose_Event"):
        overrides[name] = {"timeout": 1200}
    result = tasker.post_task("Startup", overrides).wait().get()
    if result is None:
        raise RuntimeError(f"未取得任务详情 {sequence}")
    return {"nodes": [node.name for node in result.nodes], "inputs": controller.inputs,
            "succeeded": result.status.succeeded, "failed": result.status.failed}


def timeout_recovery(resource):
    """复现登录逾时确认后露出旧主页、随后才回到标题。实拍拼接，不连接设备。"""
    from tools.probe_pipeline import read_frame

    root = EVIDENCE / "work-20261228"
    timeout = read_frame(root / "16-home.png")
    stale = read_frame(root / "18-login-timeout-frames/003-Main.png")
    title = read_frame(root / "21-smart-work.png")
    home = read_frame(EVIDENCE / "dispatch-20261226/18-home.png")
    unknown = timeout.copy()
    unknown[540:655, 104:616] = 0
    missed = timeout.copy()
    missed[699:746, 283:437] = 0
    result = {}

    class DelayedTitle(LoginSlides):
        seen = 0

        def screencap(self):
            if self.frame is title and self.seen < 2:
                self.seen += 1
                return stale
            return super().screencap()

    for key, entry in (("startup", "Startup"), ("navigation", "CheckHomepage_Template")):
        ctrl = DelayedTitle([timeout, title, home])
        ctrl.set_screenshot_target_short_side(720)
        tasker = Tasker()
        assert ctrl.post_connection().wait().succeeded and tasker.bind(resource, ctrl)
        job = tasker.post_task(entry, {"StartupTimedOut": {"timeout": 8000, "rate_limit": 100}})
        detail = job.wait().get()
        result[key] = {"succeeded": detail.status.succeeded, "flashes": ctrl.seen, "inputs": ctrl.inputs,
                       "nodes": [n.name for n in detail.nodes]}
    node = resource.get_node_data("StartupTimedOut")["recognition"]
    result["matches"] = {key: bool(_run_reco(tasker, node["type"], node["param"], image).hit)
                         for key, image in (("live", timeout), ("message_hidden", unknown),
                                            ("button_hidden", missed), ("old_home", stale), ("title", title))}
    result["team_back"] = replay(resource, {"team": read_frame(root / "10-match.png"),
                                             "board": read_frame(root / "01-board.png"), "home": home},
                                  ["team", "board", "home"])
    return result


def signin_cycle(resource):
    """对照换轮动画、第 1、5、8 天和首格点击丢失后的三张实拍。"""
    from tools.probe_pipeline import read_frame

    today = EVIDENCE / "routines-20261228"
    first = today / "25-real-startup-frames"
    retry = today / "26-login-retry-frames"
    cold = EVIDENCE / "refresh-20261227/01-cold-start-frames"
    files = {
        "transition": first / "003-DailyLoginReward.png",
        "day1": today / "25-real-startup.png",
        "claim1": retry / "002-DailyLoginReward.png",
        "claimed1": retry / "004-DailyLoginRewardClose.png",
        "day5": IMAGES["signin"], "claimed5": IMAGES["signed"],
        "day8": cold / "003-DailyLoginReward.png", "claimed8": cold / "005-DailyLoginRewardClose.png",
        **{f"pulse{i}": today / "SignInPulse" / f"{i:02d}.png" for i in range(10)},
        **FIRST_DAY,
    }
    slides = [read_frame(first / "002-TapToStart.png"), *(read_frame(p) for p in sorted(retry.glob("*.png")))]
    animation = read_frame(files["transition"])

    class ChangingSlide(LoginSlides):
        # 演出自行消失。第一次点击是标题页，第二次必须等真正的第一格亮起。
        seen = 0

        def screencap(self):
            if len(self.inputs) == 2 and self.seen < 2:
                self.seen += 1
                return animation
            return self.frame

    ctrl = ChangingSlide(slides)
    ctrl.set_screenshot_target_short_side(720)
    tasker = Tasker()
    if not ctrl.post_connection().wait().succeeded or not tasker.bind(resource, ctrl):
        raise RuntimeError("签到回放控制器连接失败")
    result = tasker.post_task("Startup", {"TapToStart": {"timeout": 6500}}).wait().get()
    path = {"succeeded": result.status.succeeded, "animated": ctrl.seen, "inputs": list(ctrl.inputs),
            "nodes": [node.name for node in result.nodes]}

    class DelayedRecommendation(ChangingSlide):
        # 签到收尾后有一帧可识别为主页，紧接着才出现推广。演出本身不依赖用户输入。
        interim = 0
        sliding = 0

        def screencap(self):
            if len(self.inputs) == 5:
                if not self.interim:
                    self.interim += 1
                    return slides[-1]
                # 26 的最终帧还在滚动，两枚轮播箭头都没出现。27 的首帧才是稳定页。
                if self.sliding < 2:
                    self.sliding += 1
                    return moving
            return super().screencap()

    moving = read_frame(today / "26-login-retry.png")
    settled = read_frame(today / "27-work-status-frames/002-TaskStartHome.png")
    delayed_ctrl = DelayedRecommendation([*slides[:-1], settled,
                                         read_frame(IMAGES["checked"]), read_frame(today / "27-work-status.png")])
    delayed_ctrl.set_screenshot_target_short_side(720)
    delayed_tasker = Tasker()
    if not delayed_ctrl.post_connection().wait().succeeded or not delayed_tasker.bind(resource, delayed_ctrl):
        raise RuntimeError("延迟推广回放控制器连接失败")
    later = delayed_tasker.post_task("Startup", {"TapToStart": {"timeout": 6500}}).wait().get()
    delayed = {"succeeded": later.status.succeeded, "interim": delayed_ctrl.interim, "inputs": delayed_ctrl.inputs,
               "nodes": [node.name for node in later.nodes]}

    delayed["sliding"] = delayed_ctrl.sliding
    delayed["arrows"] = {}
    for key, image in (("moving", moving), ("settled", settled)):
        ctrl.frame = image
        frame = ctrl.post_screencap().wait().get()
        delayed["arrows"][key] = {}
        for name in ("StartupRecommendationLeft", "StartupRecommendationRight", "RecommendationCheckbox"):
            reco = resource.get_node_data(name)["recognition"]
            detail = _run_reco(tasker, reco["type"], reco["param"], frame)
            delayed["arrows"][key][name] = bool(detail.hit)

    current = resource.get_node_data("SignInGlow")["recognition"]["param"]
    legacy = dict(current, lower=[230, 210, 0], count=1200)
    last_tile = resource.get_node_data("SignInLastTileLit")["recognition"]["param"]
    first_day = resource.get_node_data("SignInFirstDayGlow")["recognition"]["param"]
    details = {}
    for name, source in files.items():
        with Image.open(source) as im:
            ctrl.frame = np.asarray(im.convert("RGB"))[:, :, ::-1].copy()
        frame = ctrl.post_screencap().wait().get()
        row = details[name] = {"source": source.relative_to(EVIDENCE).as_posix()}
        for key, rule in (("old", legacy), ("new", current), ("last_tile", last_tile), ("first_day", first_day)):
            detail = _run_reco(tasker, "ColorMatch", rule, frame)
            row[key] = {"hit": detail.hit, "max": max((v["count"] for v in detail.raw_detail["all"]), default=0)}
        for node in ("SignInPage", "DailyLoginReward", "DailyLoginRewardRetry", "DailyLoginRewardClose"):
            reco = resource.get_node_data(node)["recognition"]
            detail = _run_reco(tasker, reco["type"], reco["param"], frame)
            row[node] = list(detail.box) if detail.hit else None
    return {"replay": path, "delayed": delayed, "measurements": details}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    bundle = load_bundle(DEFAULT_RESOURCE)
    if sys.argv[1:] == ["--signin"]:
        print(json.dumps(signin_cycle(bundle), ensure_ascii=False))
        raise SystemExit(0)
    frames, rows = measure(bundle)
    scenarios = {
        "ssl_recover": ["title", "ssl", "title", "home"],
        "ssl_stuck": ["ssl"],
        "retry": ["proxy", "home"],
        "exhausted": ["proxy"],
        "blocked": ["proxy", "blocked"],
        "direct_block": ["blocked"],
        "unchecked": ["empty", "checked", "home"],
        "checked": ["checked", "home"],
        "dismissed": ["empty", "home"],
        "signin": ["signin", "reward", "signed", "home"],
        "already_signed": ["signed", "home"],
        "stale_signin": ["signin"],
        "event_popup": ["event", "reward", "event_after", "home"],
        "event_timeout": ["title", "event_timeout", "home"],
        "event_chain": ["event_retry", "event", "reward", "event_winter", "reward", "home"],
        "event_daily": ["event_winter", "signin", "reward", "signed", "event", "empty", "checked", "home"],
        "daily_event": ["signin", "reward", "event_timeout", "home"],
        "event_stalled": ["event", "event_after"],
    }
    paths = {name: replay(bundle, frames, seq) for name, seq in scenarios.items()}
    # 保留真实弹窗、标题及黄键，只移除报错正文。既不应确认未知提示，也不能重按底层入口。
    unknown = frames["ssl"].copy()
    unknown[505:689, 116:604] = unknown[505:689, 115:116]
    guard_controller, guard_tasker = bind(bundle, [unknown])
    paths["unknown_checks"] = {}
    for node in ("StartupSslRetry", "TapToStart", "StartupSslMessage"):
        reco = bundle.get_node_data(node)["recognition"]
        paths["unknown_checks"][node] = _run_reco(guard_tasker, reco["type"], reco["param"], unknown).hit
    # 实拍右键中文位于 x=440..480。只替换中央文字，不触碰正文、按钮边角或背景。
    masked = frames["proxy"].copy()
    masked[707:739, 418:502] = masked[707:739, 415:416]
    frames["masked"] = masked
    paths["masked_button"] = replay(bundle, frames, ["masked", "home"])
    cold = EVIDENCE / "refresh-20261227/01-cold-start-frames"
    slides = {}
    for path in sorted(cold.glob("*.png")):
        with Image.open(path) as im:
            slides[path.stem] = np.asarray(im.convert("RGB"))[:, :, ::-1].copy()
    paths["cold_day8"] = replay(bundle, slides, list(slides))
    with Image.open(cold.parent / "36-daily-idle.png") as im:
        frames["quests"] = np.asarray(im.convert("RGB"))[:, :, ::-1].copy()
    paths["warm_quests"] = replay(bundle, frames, ["quests", "home"])
    paths["interrupted_popup"] = replay(bundle, frames, ["reward", "signed", "home"])
    print(json.dumps({"maafw": Library.version(), "measurements": rows, "paths": paths, "cycle": signin_cycle(bundle),
                      "timeout_recovery": timeout_recovery(bundle)}, ensure_ascii=False))

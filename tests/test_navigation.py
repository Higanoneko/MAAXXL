"""加载正式 Bundle，用固定帧验证公共导航的动作边界。"""

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_navigation_native_replay():
    # 隔离 MaaFW 全局日志设置和控制器回调。
    result = subprocess.run(
        [sys.executable, "-m", "tests.test_navigation"], cwd=ROOT,
        capture_output=True, encoding="utf-8", errors="replace", timeout=70,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
    from tools.measure.navigation import NAV, measure
    from tools.measure.startup import bind
    from probe_pipeline import DEFAULT_RESOURCE, LoggingLevelEnum, Tasker, load_bundle, read_frame

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)

    def frame(name):
        return read_frame(NAV / f"{name}.png")

    def run(frames, actions, success=True):
        controller, tasker = bind(resource, frames)
        detail = tasker.post_task("CheckHomepage_Template", {
            "CheckHomepage_Template": {"timeout": 500, "rate_limit": 50},
        }).wait().get()
        assert detail.status.succeeded == success, (detail, controller.inputs)
        assert len(controller.inputs) == len(actions), controller.inputs
        for actual, expected in zip(controller.inputs, actions):
            assert actual[0] == expected[0]
            if actual[0] == "key":
                assert actual[1] == expected[1]
            else:
                # 箭头在原帧里会轻微漂移，只允许同一图标中心附近。
                assert abs(actual[1] - expected[1]) <= 6 and abs(actual[2] - expected[2]) <= 3, actual
        if success:
            assert detail.nodes[-1].name == "AtHomepage_Template"

    # 重新裁取所有模板并比对像素，双条纹缺任一条都不能关闭。
    list(measure([NAV / "reward-market.png"]))
    home, market = frame("19-collapsed"), frame("02-market")
    run([home], [])
    disconnected = read_frame(NAV.parent / "session-store-20261227/28-after-quest.png")
    run([disconnected, home], [("click", 360, 746)])
    run([disconnected], [("click", 360, 746)] * 2, False)
    hidden = disconnected.copy()
    hidden[505:689, 116:604] = 0
    run([hidden], [], False)
    run([frame("03-free-panel"), market, home], [("click", 259, 811), ("click", 32, 1212)])
    run([frame("reward-market"), market, home], [("click", 360, 1216), ("click", 32, 1212)])
    run([frame("reward-signin"), home], [("click", 360, 1216)])
    run([frame("47-recommendation"), home], [("key", 4)])
    for y in (484, 784):
        incomplete = frame("reward-market")
        incomplete[y:y+16] = 0
        run([incomplete], [], False)
    for state in ("after-checkbox", "before-replay"):
        panel = read_frame(NAV.parent / "startup" / f"startup-recommendation-{state}.png")
        run([panel, home], [("key", 4)])
    # 面板未消失时，不会再按第二次返回键。
    run([panel], [("key", 4)], False)
    for name in ("12-battle", "13-battle", "16-tasks"):
        run([frame(name)], [], False)
    for name in ("07-chapter", "10-levels-scroll", "11-prepare", "14-three-star",
                 "23-event-stage", "26-event-prepare", "27-event-result", "42-final-stars"):
        run([frame(name), home], [("click", 687, 1214)])
    # 模拟遮挡结算星和单一主页锚点，避免误触右下小屋或误报回到主页。
    partial = frame("14-three-star")
    partial[904:944, 534:574] = 0
    run([partial], [], False)
    for x, y in ((280, 1000), (554, 1137)):
        partial = home.copy()
        partial[y:y+150, x:x+170] = 0
        run([partial], [], False)


if __name__ == "__main__":
    replay()

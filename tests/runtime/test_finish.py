"""只向内存控制器和隔离宿主发送关闭请求。无需设备、客户端和游戏截图。"""

from __future__ import annotations

from itertools import product
import json
import os
import subprocess
import sys

import jsonc
import pytest
from tests import ROOT

if __name__ == "__main__":
    sys.path[:0] = [str(ROOT / "agent"), str(ROOT / "tools")]

from finish import mumu
from finish.plan import CHECK_GAME, GAME, Plan, client_action, game_running, read_plan

ASSETS = ROOT / "assets"
PI = jsonc.loads((ASSETS / "interface.json").read_text(encoding="utf8"))
NODES = json.loads((ASSETS / "resource/base/pipeline/finish.json").read_text(encoding="utf8"))
ENTRY = next(t for t in PI["task"] if t["entry"] == "EndSession")
INFO = {"type": "adb", "adb_path": "C:/MuMu/nx_main/adb.exe", "adb_serial": "127.0.0.1:16608",
        "config": {"extras": {"mumu": {"path": "C:/MuMu", "index": 7}}}}
ACTIVE = {"index": "7", "pid": 1234, "error_code": 0, "is_process_started": True, "is_android_started": True,
          "player_state": "start_finished", "adb_host_ip": "127.0.0.1", "adb_port": 16608}
STOPPED = {"index": "7", "error_code": 0, "is_process_started": False, "is_android_started": False}


def patches(*bits):
    for key, bit in zip(ENTRY["option"], bits, strict=True):
        case, = (case for case in PI["option"][key]["cases"] if case["name"] == ("Yes" if bit else "No"))
        yield case["pipeline_override"]


def test_finish_only_closes_the_emulator_in_daily_profiles():
    assert ENTRY["default_check"] is False
    for p in PI["preset"]:
        end = [t for t in p["task"] if t["name"] == ENTRY["name"]]
        if p["name"] in ("日常", "日常Lite"):
            assert end == [p["task"][-1]]
            assert end[0]["option"] == {"关闭模拟器": "Yes"}
        else:
            assert not end
    assert len(ENTRY["option"]) == 3
    assert [PI["option"][key]["default_case"] for key in ENTRY["option"]] == ["Yes", "No", "No"]
    assert NODES["EndStopGame"]["action"] == {"type": "StopApp", "param": {"package": GAME}}
    assert NODES["EndFinish"].get("next", []) == []
    assert all(n["max_hit"] == 1 and n["on_error"] == [] for n in NODES.values())
    base = NODES["EndSession"]["attach"]
    assert read_plan(base) == Plan(True, False, False)
    for bits in product((True, False), repeat=3):
        options = dict(base)
        for override in patches(*bits):
            options.update(override["EndSession"]["attach"])
        assert read_plan(options) == Plan(*bits)
    for invalid in ({}, {**base, "close_client": "false"}, {**base, "close_emulator": 1}):
        with pytest.raises(ValueError):
            read_plan(invalid)


@pytest.mark.parametrize("bad", ["", None, "unavailable", "running\nstopped", "disconnected", "stopped?"])
def test_failed_queries_are_not_stopped(bad):
    with pytest.raises(ValueError):
        game_running(bad)
    with pytest.raises(ValueError):
        client_action("other")
    assert game_running("running\r\n") and not game_running("stopped\n")


@pytest.mark.parametrize("fields", [
    {"type": "custom"}, {"adb_serial": "real-device"}, {"adb_serial": "10.0.0.1:16608"},
    {"adb_serial": "127.0.0.1:65536"}, {"adb_serial": "127.0.0.1:16608 && halt"},
    {"adb_path": "C:/SDK/adb.exe"}, {"adb_path": "nx_main/adb.exe"},
    {"adb_path": "//server/XXL/nx_main/adb.exe"}, {"adb_path": "C:/MuMu/../nx_main/adb.exe"},
    {"config": {"extras": {"mumu": {"path": "C:/Other"}}}},
    {"config": {"extras": {"mumu": {"index": "all"}}}},
])
def test_never_target_a_phone_another_install_or_a_remote_host(fields):
    with pytest.raises(ValueError):
        mumu.connection({**INFO, **fields})


@pytest.mark.parametrize("bad", [
    {}, {"7": STOPPED}, {"7": ACTIVE, "8": dict(ACTIVE, index="8")}, {"7": dict(ACTIVE, pid=0)},
    {"7": dict(ACTIVE, adb_port=16610)}, {"8": dict(ACTIVE, index="8")}, {"all": ACTIVE},
    {"7": dict(ACTIVE, index="7,8")}, {"7": dict(ACTIVE, player_state="starting")},
    {"7": dict(ACTIVE, error_code=1)}, {"7": dict(ACTIVE, is_android_started=False)},
])
def test_unique_instance_required(bad):
    with pytest.raises(ValueError):
        mumu.resolve(mumu.connection(INFO), bad)


def simulate(rows, calls, *, cancelled=False):
    device = mumu.connection(INFO)
    results = iter([{"6": dict(STOPPED, index="6"), "7": ACTIVE}, *rows])

    def call(manager, *args):
        assert str(manager) == r"C:\MuMu\nx_main\MuMuManager.exe"
        calls.append(args)
        return json.dumps(next(results))

    return mumu.shutdown(device, lambda: cancelled, call=call)


def test_single_verified_shutdown(monkeypatch):
    calls = []
    monkeypatch.setattr(mumu.time, "sleep", lambda *_: None)
    assert simulate([ACTIVE, {}, ACTIVE, STOPPED], calls) == 7
    one = ("info", "-v", "7")
    assert calls == [("info", "-v", "all"), one, ("control", "-v", "7", "shutdown"), one, one]


def test_restarted_cancelled_and_failed_confirmation(monkeypatch):
    for row, cancelled in ((dict(ACTIVE, pid=999), False), (ACTIVE, True)):
        calls = []
        with pytest.raises(ValueError):
            simulate([row], calls, cancelled=cancelled)
        assert all(c[0] == "info" for c in calls)
    for row in (dict(ACTIVE, pid=999), dict(STOPPED, index="0"), {}, dict(STOPPED, error_code=3)):
        calls = []
        with pytest.raises(ValueError):
            simulate([ACTIVE, {}, row], calls)
        assert sum(c[0] == "control" for c in calls) == 1
    clock = iter((0, 31))
    monkeypatch.setattr(mumu.time, "monotonic", lambda: next(clock))
    with pytest.raises(ValueError, match="不重复"):
        simulate([ACTIVE, {}], [])


@pytest.mark.parametrize("binding,host", [("local", "MXU"), ("server", "MXU"), ("server", "MFAAvalonia")])
def test_native_shutdown(binding, host):
    p = subprocess.run([sys.executable, "-X", "utf8", "-m", __name__, binding],
                       cwd=ROOT, env={**os.environ, "PI_CLIENT_NAME": host},
                       capture_output=True, encoding="utf8", errors="replace", timeout=90)
    assert p.returncode == 0, p.stdout[-2500:] + p.stderr[-1500:]


def native():
    import numpy as np
    from maa.define import MaaCustomActionCallback
    from tools.measure.startup import bind
    from probe_pipeline import Tasker, DEFAULT_RESOURCE, load_bundle
    from tests.native_agent import registered

    Tasker.set_stdout_level(0)
    Tasker.set_log_dir(str(ROOT / "debug/finish-test"))
    resource = load_bundle(DEFAULT_RESOURCE)
    requests = []
    name, expected = client_action(os.environ["PI_CLIENT_NAME"])

    # run_action_direct 的 reco_id 为 0。宿主动作走原生回调，不需要 Python 包装层查找识别记录。
    @MaaCustomActionCallback
    def on_exit(ctx, task_id, node, action, params, reco_id, box, data):
        requests.append((action.decode(), json.loads(params), list(ctrl.inputs)))
        return 1

    class Host:
        c_arg = None
        c_handle = on_exit

    assert resource.register_custom_action(name, Host())
    with registered(resource, "server" in sys.argv, "End.Route"):
        ctrl, tasker = bind(resource, [np.zeros((1280, 720, 3), dtype=np.uint8)])

        def run(initial, bits=(), *, success=True, works=True):
            ctrl.inputs.clear()
            ctrl.shell_checks.clear()
            requests.clear()
            ctrl.game_state = initial
            ctrl.stop_works = works
            patch = list(patches(*bits)) if bits else {}
            detail = tasker.post_task("EndSession", patch).wait().get()
            trace = [n.name for n in detail.nodes]
            print(initial, bits, trace, ctrl.inputs, requests, flush=True)
            assert detail.status.succeeded == success
            assert all(cmd == CHECK_GAME and timeout == 5000 for cmd, timeout in ctrl.shell_checks)
            assert not set(trace) - NODES.keys()
            assert ctrl.inputs in ([], [["stop", GAME]])
            assert len(requests) <= 1
            return trace

        assert run("running") == ["EndSession", "EndStopGame", "EndFinish"]
        assert ctrl.inputs == [["stop", GAME]] and not requests and len(ctrl.shell_checks) == 2
        assert run("stopped") == ["EndSession", "EndFinish"]
        assert not ctrl.inputs and not requests
        run("unavailable", success=False)
        assert not ctrl.inputs and not requests
        run("running", (True, False, True), success=False, works=False)
        assert ctrl.inputs == [["stop", GAME]] and not requests
        original = ctrl.stop_app

        def unconfirmed(intent):
            ctrl.inputs.append(["stop", intent])
            return True

        ctrl.stop_app = unconfirmed
        run("running", (True, False, True), success=False)
        assert ctrl.inputs == [["stop", GAME]] and not requests and len(ctrl.shell_checks) == 2
        ctrl.stop_app = original
        run("running", (False, False, False))
        assert not ctrl.inputs and not requests and not ctrl.shell_checks
        run("running", (False, True, True), success=False)
        assert not ctrl.inputs and not requests
        run("running", (False, False, True))
        assert not ctrl.inputs and not ctrl.shell_checks and requests == [(name, expected, [])]
        run("running", (True, False, True))
        assert len(ctrl.shell_checks) == 2 and requests == [(name, expected, [["stop", GAME]])]


if __name__ == "__main__":
    native()

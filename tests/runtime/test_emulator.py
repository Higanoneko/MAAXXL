"""厂商 CLI 合同测试。输入来自公开字段格式构造，全程不启动模拟器。"""

from dataclasses import replace
import json
from pathlib import PureWindowsPath

import pytest

from finish import emulator, mumu, vendors

BOOT = "1af8cf2a-f3d3-460e-8b79-f9d98d916655"
LD = {"type": "adb", "adb_path": "D:/雷电 9/adb.exe", "adb_serial": "emulator-5558",
      "config": {"extras": {"ld": {"enable": True, "path": "D:/雷电 9", "index": 2, "pid": 3180}}}}
NOX = {"type": "adb", "adb_path": "D:/Nox/bin/nox_adb.exe", "adb_serial": "127.0.0.1:62026"}
MEMU = {"type": "adb", "adb_path": "D:/Microvirt/MEmu/adb.exe", "adb_serial": "127.0.0.1:21523"}
LIVING = "2,雷电-2,852422,590830,1,3772,3180"
OTHERS = "0,雷电-0,2032678,1704928,1,7456,3500,720,1280,320\n1,雷电-1,0,0,0,-1,-1"
TABLES = [
    (LD, "ldconsole.exe", "list2", OTHERS, LIVING, "2,雷电-2,0,0,0,-1,-1",
     ("adb", "--index", "2", "--command", "shell " + vendors.BOOT), ("quit", "--index", "2")),
    (NOX, "NoxConsole.exe", "list", "Nox,夜神,13,45,29,98\nNox_1,夜神-1,0,0,0,-1",
     "Nox_2,任务 2,852422,590830,36566,3772", "Nox_2,任务 2,0,0,0,-1",
     ("adb", "-index:2", "-command:shell " + vendors.BOOT), ("quit", "-index:2")),
    (MEMU, "memuc.exe", "listvms", "0,MEmu,812,1,16\n1,MEmu1,0,0,0",
     "2,MEmu2,192,1,3772", "2,MEmu2,0,0,0", ("-i", "2", "adb", "shell " + vendors.BOOT), ("stop", "-i", "2")),
]


def files(*programs):
    return lambda path: path.name in ("adb.exe", "nox_adb.exe", *programs)


def tape(program, outputs, calls):
    replies = iter(outputs)

    def call(path, *args):
        assert path.name == program and path.is_absolute()
        calls.append(args)
        value = next(replies)
        if isinstance(value, Exception):
            raise value
        return value

    return {"available": files(program), "call": call}


@pytest.mark.parametrize("info,program,query,other,active,stopped,probe,quit_cmd", TABLES)
def test_only_one_selected_instance_stops(monkeypatch, info, program, query, other, active, stopped, probe, quit_cmd):
    monkeypatch.setattr(emulator.time, "sleep", lambda _: None)
    listing = other + "\r\n" + active
    calls = []
    kwargs = tape(program, [listing, BOOT, BOOT, active + "\n" + other, "", listing,
                            other + "\n" + stopped], calls)
    target = emulator.prepare(info, lambda cmd: BOOT if cmd == vendors.BOOT else None, **kwargs)
    assert target.process.index == 2 and target.process.pid == 3772 and BOOT not in repr(target)
    assert target.label.endswith("实例 2")
    emulator.shutdown(target, info, lambda: False, **kwargs)
    assert calls == [(query,), probe, probe, (query,), quit_cmd, (query,), (query,)]


@pytest.mark.parametrize("info,program,serial,index", [
    (LD, "dnconsole.exe", "127.0.0.1:5559", 2),
    (dict(LD, config={}), "ldconsole.exe", "emulator-5554", 0),
    (NOX, "NoxConsole.exe", "127.0.0.1:62001", 0),
    (NOX, "NoxConsole.exe", "127.0.0.1:62025", 1),
    (MEMU, "memuc.exe", "127.0.0.1:21503", 0),
])
def test_local_aliases(info, program, serial, index):
    device = emulator.connection(dict(info, adb_serial=serial), available=files(program))
    assert device.index == index and device.manager == PureWindowsPath(info["adb_path"]).with_name(program)


@pytest.mark.parametrize("info", [
    dict(LD, adb_serial="192.168.0.1:5559"), dict(LD, adb_serial="emulator-5557"),
    dict(LD, adb_serial="emulator-5556"), dict(LD, adb_serial="emulator-5558 & exit"),
    dict(LD, adb_path="D:/Other/adb.exe"), dict(LD, adb_path="//server/LD/adb.exe"),
    dict(LD, adb_path="D:/../雷电 9/adb.exe"), dict(LD, type="custom"),
    dict(LD, config={"extras": {"mumu": {"index": 2}}}), dict(NOX, adb_serial="127.0.0.1:62024"),
    dict(MEMU, adb_serial="127.0.0.1:21524"),
])
def test_reject_unbound_addresses(info):
    program = "NoxConsole.exe" if "nox_adb" in info["adb_path"] else "memuc.exe" if "MEmu" in info["adb_path"] else "ldconsole.exe"
    with pytest.raises(ValueError):
        emulator.connection(info, available=files(program))


def test_missing_and_ambiguous_managers():
    for names in [(), ("ldconsole.exe", "memuc.exe"), ("NoxConsole.exe",)]:
        with pytest.raises(ValueError):
            emulator.connection(LD, available=files(*names))
    assert emulator.connection(LD, available=files("ldconsole.exe", "dnconsole.exe")).manager.name == "ldconsole.exe"


@pytest.mark.parametrize("bad", [
    "", OTHERS, LIVING + "\n" + LIVING, LIVING + "\n3,another,11,99,1,3772,88",
    LIVING.replace("3180", "1000"), LIVING.replace("3772", "-1"), LIVING.replace(",1,", ",0,"),
    LIVING.replace("2,", "99999,", 1), LIVING.replace("2,", "-1,", 1), "2,bad,0,0,0,0",
    "2,bad,0,0,1,29;exit,3180", LIVING + "\n99999,电脑桌面,0,0,1,81,63",
])
def test_only_unambiguous_pids_are_accepted(bad):
    calls = []
    with pytest.raises(ValueError):
        emulator.prepare(LD, lambda _: BOOT, **tape("ldconsole.exe", [bad], calls))
    assert calls == [("list2",)]


def test_no_boot_id_requires_exact_serial():
    calls = []
    kwargs = tape("ldconsole.exe", [LIVING, "emulator-5558\n", "emulator-5556"], calls)
    target = emulator.prepare(LD, lambda _: "permission denied", **kwargs)
    assert calls[-1] == ("adb", "--index", "2", "--command", "get-serialno")
    with pytest.raises(ValueError):
        emulator.shutdown(target, LD, lambda: False, **kwargs)
    for wrong in ("", "unknown", "emulator-5558\nemulator-5556"):
        with pytest.raises(ValueError):
            vendors.verify_identity(target.device, wrong, None)
    with pytest.raises(ValueError):
        vendors.stop(replace(target.device, index=99999))


@pytest.mark.parametrize("new,output,cancel", [
    (LD, ["bad-id"], False), (LD, [BOOT, LIVING.replace("3772", "219")], False),
    (LD, [BOOT, TimeoutError()], False), (LD, [], True), (dict(LD, adb_serial="127.0.0.1:5559"), [], False),
])
def test_never_close_after_reconnect_or_cancellation(new, output, cancel):
    calls = []
    kwargs = tape("ldconsole.exe", [LIVING, BOOT, *output], calls)
    target = emulator.prepare(LD, lambda _: BOOT, **kwargs)
    with pytest.raises((ValueError, TimeoutError)):
        emulator.shutdown(target, new, lambda: cancel, **kwargs)
    assert not any(c[0] == "quit" for c in calls)


@pytest.mark.parametrize("output", [["", OTHERS], ["", LIVING.replace("3772", "1203")],
                                    [TimeoutError()], ["", "unknown"]])
def test_missed_receipt_or_restarted_instance_never_reissues_shutdown(output):
    calls = []
    kwargs = tape("ldconsole.exe", [LIVING, BOOT, BOOT, LIVING, *output], calls)
    target = emulator.prepare(LD, lambda _: BOOT, **kwargs)
    with pytest.raises((ValueError, TimeoutError)):
        emulator.shutdown(target, LD, lambda: False, **kwargs)
    assert calls.count(("quit", "--index", "2")) == 1


@pytest.mark.parametrize("folder", ["nx_main", "shell"])
def test_mu_manager_keeps_the_pre_game_process(folder):
    info = {"type": "adb", "adb_path": f"C:/MuMu/{folder}/adb.exe", "adb_serial": "127.0.0.1:16608"}
    row = {"index": "7", "pid": 637, "error_code": 0, "is_process_started": True, "is_android_started": True,
           "player_state": "start_finished", "adb_host_ip": "127.0.0.1", "adb_port": 16608}
    replies = [json.dumps({"7": state}) for state in (row, dict(row, pid=891))]
    calls = []
    kwargs = tape("MuMuManager.exe", replies, calls)
    target = emulator.prepare(info, lambda _: pytest.fail("不需要设备命令"), **kwargs)
    assert isinstance(target.device, mumu.Connection)
    with pytest.raises(ValueError):
        emulator.shutdown(target, info, lambda: False, **kwargs)
    assert calls == [("info", "-v", "all")] * 2

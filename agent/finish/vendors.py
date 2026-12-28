"""雷电、夜神、逍遥的只读实例表和定向命令。无需设备或 MaaFramework 即可验证。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PureWindowsPath
import re

from . import console

LD = "雷电"
NOX = "夜神"
MEMU = "逍遥"
PROGRAMS = {LD: ("ldconsole.exe", "dnconsole.exe"), NOX: ("NoxConsole.exe",), MEMU: ("memuc.exe",)}
LIST = {LD: "list2", NOX: "list", MEMU: "listvms"}
BOOT = "cat /proc/sys/kernel/random/boot_id"


@dataclass(frozen=True)
class Device:
    vendor: str
    manager: PureWindowsPath
    index: int
    serial: str
    vm_pid: int | None = None


@dataclass(frozen=True)
class Process:
    index: int
    pid: int
    vm_pid: int = 0
    ready: bool = True

    @property
    def stopped(self) -> bool:
        return not self.ready and self.pid <= 0 and self.vm_pid <= 0


def _number(text: object) -> int:
    if not re.fullmatch(r"-1|0|[1-9][0-9]{0,9}", str(text)):
        raise ValueError("管理器返回了无效数字")
    return int(text)


def _index(number: int) -> int:
    # 雷电保留编号 99999 指向电脑桌面。绝不构造指向桌面或全体实例的命令。
    if not 0 <= number < 99999:
        raise ValueError("无效的模拟器编号")
    return number


def _candidate(vendor: str, info: dict) -> int:
    emulator = vendor == LD and str(info.get("adb_serial")).startswith("emulator-")
    port = console.local_port(info, emulator_serial=emulator)
    if vendor == NOX:
        if port == 62001:
            return 0
        if port <= 62024:
            raise ValueError("无法从夜神 ADB 端口确定候选实例")
        return _index(port - 62024)
    start, step = (21503, 10) if vendor == MEMU else (5554 if emulator else 5555, 2)
    index, remainder = divmod(port - start, step)
    if remainder:
        raise ValueError("无法从 ADB 端口确定候选实例")
    return _index(index)


def connection(info: dict, adb: PureWindowsPath, available) -> Device:
    managers = {brand: next((adb.with_name(name) for name in names if available(adb.with_name(name))), None)
                for brand, names in PROGRAMS.items()}
    candidates = [(brand, exe) for brand, exe in managers.items() if exe]
    if len(candidates) != 1:
        raise ValueError("请连接唯一受支持的模拟器自带 ADB，无法确定管理器")
    vendor, manager = candidates[0]
    if adb.name.lower() != ("nox_adb.exe" if vendor == NOX else "adb.exe"):
        raise ValueError("模拟器安装目录与 ADB 名称不一致")
    index = _candidate(vendor, info)
    extras = (info.get("config") or {}).get("extras") or {}
    ld = extras.get("ld") or {}
    if extras.get("mumu") or (ld and vendor != LD):
        raise ValueError("控制器声明的模拟器与安装目录不一致")
    if ld.get("path") and PureWindowsPath(ld["path"]) != adb.parent:
        raise ValueError("雷电安装目录与 ADB 不一致")
    if "index" in ld and _number(ld["index"]) != index:
        raise ValueError("雷电实例编号与连接不一致")
    pid = _number(ld["pid"]) if "pid" in ld else None
    if pid is not None and pid <= 0:
        raise ValueError("雷电虚拟机 PID 无效")
    return Device(vendor, manager, index, info["adb_serial"], pid)


def _row(vendor: str, line: str) -> Process:
    fields = [s.strip() for s in line.split(",")]
    if vendor == NOX and len(fields) == 6:
        # 只读内部虚拟机名，不采用可编辑的标题或列表行号。
        name = re.fullmatch(r"Nox(?:_([0-9]+))?", fields[0], re.IGNORECASE)
        if not name:
            raise ValueError("夜神实例名无法核实")
        index = _index(_number(name[1] or "0"))
        pid = _number(fields[5])
        return Process(index, pid, ready=pid > 0)
    if vendor == LD and len(fields) in (7, 10):
        state, pid, vm_pid = map(_number, fields[4:7])
    elif vendor == MEMU and len(fields) in (5, 6):
        state, pid = map(_number, fields[3:5])
        vm_pid = 0
    else:
        raise ValueError("模拟器实例表格式不明确")
    if state not in (0, 1):
        raise ValueError("模拟器状态无法核实")
    return Process(_index(_number(fields[0])), pid, vm_pid, state == 1)


def resolve(device: Device, output: str, *, after: bool = False) -> Process:
    rows = [_row(device.vendor, line) for line in output.splitlines() if line.strip()]
    matches = [row for row in rows if row.index == device.index]
    if len(matches) != 1:
        raise ValueError("管理器没有返回唯一的目标实例")
    target = matches[0]
    if any((target.pid > 0 and row.pid == target.pid) or (target.vm_pid > 0 and row.vm_pid == target.vm_pid)
           for row in rows if row.index != device.index):
        raise ValueError("目标进程与其他实例重叠")
    if not after and (not target.ready or target.pid <= 0 or (device.vendor == LD and target.vm_pid <= 0)
                      or device.vm_pid not in (None, target.vm_pid)):
        raise ValueError("实例尚未启动完成或 PID 已变化")
    return target


def probe(device: Device, *, boot: bool) -> tuple[str, ...]:
    index = str(_index(device.index))
    command = f"shell {BOOT}" if boot else "get-serialno"
    return {
        LD: ("adb", "--index", index, "--command", command),
        NOX: ("adb", f"-index:{index}", f"-command:{command}"),
        MEMU: ("-i", index, "adb", command),
    }[device.vendor]


def stop(device: Device) -> tuple[str, ...]:
    index = str(_index(device.index))
    return {
        LD: ("quit", "--index", index),
        NOX: ("quit", f"-index:{index}"),
        MEMU: ("stop", "-i", index),
    }[device.vendor]


def boot_id(value: str | None) -> str | None:
    raw = (value or "").strip().lower()
    return raw if re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", raw) and raw.strip("0-") else None


def verify_identity(device: Device, value: str, boot: str | None) -> None:
    if boot:
        if boot_id(value) != boot:
            raise ValueError("管理器与 ADB 连接的 Android 实例不一致")
        return
    # 系统限制读取启动标识时，只接受与实际连接完全一致的序列号。
    if value.strip() != device.serial:
        raise ValueError("管理器无法确认当前 ADB 序列号")

"""通过 MuMuManager 关闭本次 ADB 连接唯一对应的本机实例。"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import PureWindowsPath
import re
import time
from typing import Callable

from . import console


@dataclass(frozen=True)
class Connection:
    manager: PureWindowsPath
    port: int
    index: int | None


@dataclass(frozen=True)
class Instance:
    index: int
    pid: int


def _index(value: object) -> int:
    if not re.fullmatch(r"0|[1-9][0-9]*", str(value)):
        raise ValueError("无效的 MuMu 实例编号")
    return int(value)


def connection(info: dict) -> Connection:
    """仅信任实际连接所用 MuMu ADB 的同目录管理器，不搜索 PATH 或其他安装目录。"""
    adb = console.adb_path(info)
    port = console.local_port(info)
    if adb.name.lower() != "adb.exe" or adb.parent.name.lower() not in ("nx_main", "shell"):
        raise ValueError("请使用 MuMu 安装目录 nx_main 或 shell 下的 ADB")
    config = info.get("config") or {}
    if (config.get("extras") or {}).get("ld"):
        raise ValueError("控制器声明的模拟器不是 MuMu")
    mumu = (config.get("extras") or {}).get("mumu") or {}
    if mumu.get("path") and PureWindowsPath(mumu["path"]) != adb.parent.parent:
        raise ValueError("MuMu 安装目录与当前 ADB 不一致")
    index = _index(mumu["index"]) if "index" in mumu else None
    return Connection(adb.with_name("MuMuManager.exe"), port, index)


def resolve(device: Connection, entries: dict) -> Instance:
    matches = [(key, row) for key, row in entries.items() if isinstance(row, dict)
               and row.get("adb_host_ip") == "127.0.0.1" and str(row.get("adb_port")) == str(device.port)]
    if len(matches) != 1:
        raise ValueError("ADB 地址没有唯一对应的 MuMu 实例")
    key, row = matches[0]
    index = _index(row.get("index"))
    if _index(key) != index or device.index not in (None, index):
        raise ValueError("MuMu 实例编号与连接信息不符")
    pid = row.get("pid")
    if (row.get("error_code") != 0 or row.get("is_process_started") is not True
            or row.get("is_android_started") is not True or row.get("player_state") != "start_finished"
            or type(pid) is not int or pid <= 0):
        raise ValueError("MuMu 未启动完成或进程信息不完整")
    return Instance(index, pid)


def _info(device: Connection, index: str, call) -> dict:
    value = json.loads(call(device.manager, "info", "-v", index))
    if not isinstance(value, dict):
        raise ValueError("无法读取 MuMu 实例信息")
    return value


def inspect(device: Connection, *, call=console.run) -> Instance:
    return resolve(device, _info(device, "all", call))


def shutdown(device: Connection, stopping: Callable[[], bool], *,
             expected: Instance | None = None, call=console.run) -> int:
    """先对照全集和单实例读数，再只发一次 shutdown。断开 ADB 不能作为成功回执。"""
    instance = inspect(device, call=call)
    if expected is not None and instance != expected:
        raise ValueError("任务期间 MuMu 实例已变化")
    key = str(instance.index)
    if resolve(device, {key: _info(device, key, call)}) != instance or stopping():
        raise ValueError("实例发生变化或任务被取消，已停止关闭操作")
    call(device.manager, "control", "-v", key, "shutdown")
    deadline = time.monotonic() + 30
    while not stopping() and time.monotonic() < deadline:
        row = _info(device, key, call)
        if _index(row.get("index")) != instance.index or row.get("error_code") != 0:
            raise ValueError("关闭后无法核对 MuMu 实例")
        if row.get("is_process_started") is False and row.get("is_android_started") is False:
            return instance.index
        if row.get("pid") not in (None, 0, instance.pid):
            raise ValueError("MuMu 实例已经重启，不再操作")
        time.sleep(0.5)
    raise ValueError("无法确认 MuMu 已关闭，不重复发送命令")

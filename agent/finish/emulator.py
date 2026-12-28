"""只关闭本次连接绑定的实例。读数和提交分离，任何不确定状态都不发第二次停止命令。"""

from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import Callable

from . import console, mumu, vendors


@dataclass(frozen=True)
class Target:
    device: mumu.Connection | vendors.Device
    process: mumu.Instance | vendors.Process
    boot: str | None = field(default=None, repr=False)

    @property
    def label(self) -> str:
        vendor = "MuMu" if isinstance(self.device, mumu.Connection) else self.device.vendor
        return f"{vendor} 实例 {self.process.index}"


def connection(info: dict, *, available=console.installed) -> mumu.Connection | vendors.Device:
    adb = console.adb_path(info)
    if not available(adb):
        raise ValueError("请使用本机模拟器安装目录下的 ADB")
    if adb.parent.name.lower() in ("nx_main", "shell") and available(adb.with_name("MuMuManager.exe")):
        return mumu.connection(info)
    return vendors.connection(info, adb, available)


def _read(device: vendors.Device, call, *, after: bool = False) -> vendors.Process:
    return vendors.resolve(device, call(device.manager, vendors.LIST[device.vendor]), after=after)


def _verify(device: vendors.Device, boot: str | None, call) -> None:
    result = call(device.manager, *vendors.probe(device, boot=boot is not None))
    vendors.verify_identity(device, result, boot)


def prepare(info: dict, shell: Callable[[str], str | None], *, available=console.installed,
            call=console.run) -> Target:
    """关闭游戏以前固定目标，避免第二个节点悄悄切换到其他连接。"""
    device = connection(info, available=available)
    if isinstance(device, mumu.Connection):
        return Target(device, mumu.inspect(device, call=call))
    process = _read(device, call)
    boot = vendors.boot_id(shell(vendors.BOOT))
    _verify(device, boot, call)
    return Target(device, process, boot)


def shutdown(target: Target, info: dict, stopping: Callable[[], bool], *,
             available=console.installed, call=console.run) -> None:
    if not target or stopping() or connection(info, available=available) != target.device:
        raise ValueError("实例连接已变化或任务被取消")
    device, original = target.device, target.process
    if isinstance(device, mumu.Connection):
        mumu.shutdown(device, stopping, expected=original, call=call)
        return

    _verify(device, target.boot, call)
    if _read(device, call) != original or stopping():
        raise ValueError("实例发生变化或任务被取消")
    call(device.manager, *vendors.stop(device))
    deadline = time.monotonic() + 30
    while not stopping() and time.monotonic() < deadline:
        current = _read(device, call, after=True)
        if current.stopped:
            return
        if any(new > 0 and new != old for new, old in (
                (current.pid, original.pid), (current.vm_pid, original.vm_pid))):
            raise ValueError("模拟器实例已经重启，不再操作")
        time.sleep(0.5)
    raise ValueError("无法确认模拟器已关闭，不重复发送命令")

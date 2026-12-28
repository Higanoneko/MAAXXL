"""本机模拟器 CLI 的共同边界。安装路径来自当前控制器，命令由各厂商适配器生成。"""

from __future__ import annotations

from pathlib import Path, PureWindowsPath
import re
import subprocess
import sys


def adb_path(info: dict) -> PureWindowsPath:
    path = PureWindowsPath(info.get("adb_path") or "")
    if (info.get("type") != "adb" or not path.is_absolute() or not re.fullmatch(r"[A-Za-z]:", path.drive)
            or ".." in path.parts or len(path.parts) < 3 or ":" in str(path)[2:]
            or path.name.lower() not in ("adb.exe", "nox_adb.exe")):
        raise ValueError("请连接本机 Windows 模拟器自带的 ADB")
    return path


def local_port(info: dict, *, emulator_serial: bool = False) -> int:
    serial = str(info.get("adb_serial"))
    prefix = "emulator-" if emulator_serial else r"127\.0\.0\.1:"
    match = re.fullmatch(prefix + r"([1-9][0-9]{0,4})", serial)
    if not match or int(match[1]) > 65535:
        raise ValueError("关闭模拟器仅支持本机 ADB 连接")
    return int(match[1])


def installed(program: PureWindowsPath) -> bool:
    return sys.platform == "win32" and Path(program).is_file() and not Path(program).is_symlink()


def run(manager: PureWindowsPath, *args: str) -> str:
    if not installed(manager):
        raise ValueError("模拟器自带的实例管理工具不可用")
    try:
        result = subprocess.run([str(manager), *args], cwd=str(manager.parent), shell=False, check=True,
                                timeout=10, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    except (subprocess.SubprocessError, OSError) as exc:
        raise ValueError(f"{manager.name} 调用失败或超时") from exc
    # 中文系统的部分 CLI 采用 GBK。只解析固定字段，绝不把标题拼回命令行。
    try:
        return result.stdout.decode("utf-8-sig")
    except UnicodeDecodeError:
        return result.stdout.decode("gb18030", errors="replace")

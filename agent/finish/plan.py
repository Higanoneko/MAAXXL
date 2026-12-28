"""队尾操作的纯判断。PI 只能选择三个开关，不能传入包、进程或可执行文件名。"""

from __future__ import annotations

from dataclasses import dataclass

GAME = "com.nightfun.xxlwoofia"
# 先确认命令、应用和执行结果。空输出、设备离线、未安装都不算已经关闭。
CHECK_GAME = (
    f"if command -v pidof >/dev/null && pm path {GAME} | grep -q ^package:; then "
    f"pidof {GAME} >/dev/null; case $? in 0) echo running;; 1) echo stopped;; "
    "*) echo unavailable;; esac; else echo unavailable; fi"
)


@dataclass(frozen=True)
class Plan:
    game: bool
    emulator: bool
    client: bool


def read_plan(attach: dict) -> Plan:
    values = tuple(attach.get(key) for key in ("close_game", "close_emulator", "close_client"))
    if not all(isinstance(v, bool) for v in values):
        raise ValueError("关闭选项不完整或不是布尔值")
    return Plan(*values)


def client_action(name: str) -> tuple[str, dict[str, bool]]:
    """调用宿主为当前客户端注册的动作，永不接受按名称结束进程的参数。"""
    if name == "MXU":
        return "MXU_KILLPROC_ACTION", {"kill_self": True}
    if name == "MFAAvalonia":
        return "KillProcessAction", {"kill_self_process": True}
    raise ValueError("当前客户端不支持退出 MAAXXL，已保留客户端")


def game_running(output: str | None) -> bool:
    state = (output or "").strip()
    if state not in ("running", "stopped"):
        raise ValueError("无法确认 XXL 已安装及进程状态")
    return state == "running"

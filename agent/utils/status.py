"""带节点名的日志包装。

流程结论必须能在日志里看到：买不成的原因（两份名单都空、不在目标页、原价不买、已售完）
全部由这里输出，不做静默失败。Client 会把 Agent 子进程的 stdout 收进任务日志。

**同时落一份到 `debug/agent.log`。** 实测框架的日志回调也在写 stdout，长任务里
Python 侧的 stdout 会被缓冲/交错，只靠 stdout 排查会丢行；文件那份是权威记录。

**路径从本文件位置推出，不用相对路径**：`tools/device.py` 与 `maafw-cli` 的工作目录都
不是仓库根，`Path("debug")` 会把日志写到别处（实测 `maafw-cli` 那次就写丢了），
而日志恰恰是排查时唯一能看的东西。
"""

from __future__ import annotations

import os
from pathlib import Path

from maa.context import Context

# 仓库根 = agent/utils/status.py 往上三层
PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOG_PATH = PROJECT_ROOT / "debug" / "agent.log"


class Status:
    """所有输出都带节点名前缀，便于在长日志里定位是哪个节点给出的结论。"""

    def __init__(self, _context: Context | None, node_name: str) -> None:
        self._node = node_name

    def note(self, message: str) -> None:
        self._emit("INFO", message)

    def debug(self, message: str) -> None:
        """中间过程（识别到几条文字、名单是什么）。排查识别问题时先看这几行。"""
        self._emit("DEBUG", message)

    def warn(self, message: str) -> None:
        self._emit("WARN", message)

    def _emit(self, level: str, message: str) -> None:
        line = f"[{level}] [{self._node}] {message}"
        print(line, flush=True)
        self._append(line)

    @staticmethod
    def _append(line: str) -> None:
        try:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            with LOG_PATH.open("a", encoding="utf-8") as handle:
                handle.write(line + os.linesep)
        except OSError:
            # 日志落盘失败不影响流程：stdout 那份还在。
            pass

"""Agent 只把结果与告警送到客户端，排查细节写入有大小上限的本机日志。"""

from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import TYPE_CHECKING

from .paths import LOG_DIR

if TYPE_CHECKING:
    from maa.context import Context

LOG_PATH = LOG_DIR / "agent.log"
LEVELS = {"WARN": logging.WARNING, "INFO": logging.INFO, "DEBUG": logging.DEBUG}


class _AgentFile(RotatingFileHandler):
    def shouldRollover(self, record: logging.LogRecord) -> bool:
        # tell() 用字节计数。中文、Emoji 和 Windows 换行也要按实际写入的长度判断。
        if self.stream is None:
            self.stream = self._open()
        position = self.stream.tell()
        if not position or self.maxBytes <= 0:
            return False
        text = (self.format(record) + self.terminator).replace("\n", os.linesep)
        size = len(text.encode("utf-8", errors="backslashreplace"))
        return position + size > self.maxBytes and os.path.isfile(self.baseFilename)

    def handleError(self, record: logging.LogRecord) -> None:
        # 多个 Agent 共用目录时，Windows 可能暂时阻止日志轮换。不能因此中断提交或刷屏。
        if not isinstance(sys.exc_info()[1], OSError):
            super().handleError(record)


def _file_log(path: Path) -> logging.Logger:
    logger = logging.Logger("maaxxl", logging.DEBUG)
    logger.addHandler(logging.NullHandler())
    try:
        path.parent.mkdir(exist_ok=True, parents=True)
        sink = _AgentFile(path, maxBytes=4 * 1024 * 1024, backupCount=2, encoding="utf-8",
                          errors="backslashreplace", delay=True)
    except OSError:
        return logger
    sink.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%m-%d %H:%M:%S"))
    logger.addHandler(sink)
    return logger


class _Output:
    def __init__(self, path: Path, level: str):
        self.file = _file_log(path)
        self.level = LEVELS.get(level.strip().upper(), logging.WARNING)
        self._lock = Lock()
        self._last_warning = ("", 0.0)

    def write(self, node: str, level: int, message: str, *, result: bool = False) -> None:
        if level == logging.DEBUG and self.level != logging.DEBUG:
            return
        line = f"[{node}] {message}"
        self.file.log(level, "%s", line)
        if level < self.level and not result:
            return
        with self._lock:
            if level == logging.WARNING:
                last, when = self._last_warning
                now = monotonic()
                if line == last and now - when < 2:
                    return
                self._last_warning = (line, now)
            else:
                self._last_warning = ("", 0.0)
            try:
                print(message if result else f"[{logging.getLevelName(level)}] {line}", flush=True)
            except (OSError, ValueError):
                # 客户端关闭输出管道时，记录仍保留在文件中。
                pass


_output = _Output(LOG_PATH, os.getenv("MAAXXL_LOG_LEVEL", ""))


class Status:
    """note 记录过程，result 显示结论。已用 Pipeline focus 展示的结论只记 note。"""

    def __init__(self, _context: Context | None, node_name: str) -> None:
        self._node = node_name

    def note(self, message: str) -> None:
        _output.write(self._node, logging.INFO, message)

    def debug(self, message: str) -> None:
        _output.write(self._node, logging.DEBUG, message)

    def result(self, message: str) -> None:
        _output.write(self._node, logging.INFO, message, result=True)

    def warn(self, message: str) -> None:
        _output.write(self._node, logging.WARNING, message)

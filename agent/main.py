"""MAAXXL AgentServer 入口。

由 Client 通过 `interface.json` 的 `agent` 段拉起：

    "agent": { "child_exec": "uv", "child_args": ["run", "--locked", "--project", ".", "python", "../agent/main.py"] }

`socket_id` 由 Client 追加为**最后一个命令行参数**，不要自己写进 `child_args`。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# 版本闸门：环境不对就大声失败，不要静默地跑在错误的解释器上。
if sys.version_info < (3, 10) or sys.version_info >= (3, 15):
    raise SystemExit(f"Python >=3.10,<3.15 is required, got {sys.version.split()[0]}")

# Windows 控制台默认 GBK，中文日志会直接抛 UnicodeEncodeError。
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = PROJECT_ROOT / "agent"

# CWD 归一到项目根：Client 的 CWD 是 interface.json 所在目录，但直接跑脚本时不是。
os.chdir(PROJECT_ROOT)
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from maa.agent.agent_server import AgentServer  # noqa: E402
from maa.define import LoggingLevelEnum  # noqa: E402
from maa.tasker import Tasker  # noqa: E402

from custom import register_all  # noqa: E402
from custom.lifecycle import register_lifecycle  # noqa: E402
from utils.paths import LOG_DIR  # noqa: E402
from utils.status import Status  # noqa: E402

# PI_* 环境变量快照：排查「实际加载了哪个资源 / 哪个客户端」时非常有用。
# 缺值是正常的（协议允许省略），所以不做校验。
PI_KEYS = (
    "PI_INTERFACE_VERSION",
    "PI_CLIENT_NAME",
    "PI_CLIENT_VERSION",
    "PI_CLIENT_LANGUAGE",
    "PI_CLIENT_MAAFW_VERSION",
    "PI_VERSION",
    "PI_CONTROLLER",
    "PI_RESOURCE",
)


def log_environment() -> None:
    snapshot = ", ".join(f"{key}={os.environ.get(key, '<unset>')}" for key in PI_KEYS)
    Status(None, "agent").debug(snapshot)


def main() -> None:
    Tasker.set_stdout_level(LoggingLevelEnum.Warn)
    Tasker.set_log_dir(LOG_DIR)
    log_environment()

    if len(sys.argv) < 2:
        print("Usage: python agent/main.py <socket_id>", flush=True)
        raise SystemExit(1)

    register_all(AgentServer)
    register_lifecycle(AgentServer.add_tasker_sink, AgentServer.add_context_sink, AgentServer.add_controller_sink)

    socket_id = sys.argv[-1]
    if not AgentServer.start_up(socket_id):
        raise SystemExit("AgentServer 启动失败")
    try:
        AgentServer.join()
    finally:
        AgentServer.shut_down()


if __name__ == "__main__":
    main()

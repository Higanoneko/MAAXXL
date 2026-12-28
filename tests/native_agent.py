"""在测试进程内注册 Custom，或通过独立 AgentServer 注册到相同的 Resource。"""

from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def registered(resource, server, action="Flow.Recover"):
    from device import register_agent_customs
    from maa.agent_client import AgentClient

    if not server:
        assert action in register_agent_customs(resource)
        yield
        return
    # 走与桌面端相同的 Agent IPC，不启动真实客户端。
    client = AgentClient()
    assert client.bind(resource) and client.set_timeout(15000)
    process = subprocess.Popen(
        [sys.executable, "-X", "utf8", str(ROOT / "agent/main.py"), client.identifier],
        cwd=ROOT / "assets", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        assert client.connect() and action in client.custom_action_list
        yield
    finally:
        client.disconnect()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise

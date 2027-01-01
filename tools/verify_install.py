"""从安装目录按 PI 实际参数启动 Agent，验证框架、资源及 Custom 注册。全程不连接设备。"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path


def handshake(folder: Path, pi: dict, *, mxu: bool = False) -> None:
    from maa import Library
    from maa.agent_client import AgentClient
    from maa.define import LoggingLevelEnum
    from maa.resource import Resource
    from maa.tasker import Tasker

    version = "maafw/version.json" if mxu else "maafw-version.json"
    expected = json.loads((folder / version).read_text(encoding="utf-8"))
    if pi.get("name") != "MAAXXL" or pi.get("icon") != "./MAAXXL.png" or not (folder / "MAAXXL.png").is_file():
        raise RuntimeError("安装包缺少项目名称或图标")
    if Library.version() != expected["framework"]:
        raise RuntimeError(f"实际加载了不同版本的原生框架 {Library.version()}")
    Tasker.set_stdout_level(LoggingLevelEnum.Warn)
    Tasker.set_log_dir(folder / "debug")
    resource = Resource()
    definitions = []
    for path in dict.fromkeys(p for pack in pi["resource"] for p in pack["path"]):
        root = (folder / path).resolve()
        if not resource.post_bundle(root).wait().succeeded:
            raise RuntimeError(f"资源加载失败 {root}")
        definitions.extend(p.read_text(encoding="utf-8") for p in (root / "pipeline").rglob("*.json"))
    missing = {task["entry"] for task in pi["task"]} - set(resource.node_list)
    if missing:
        raise RuntimeError(f"安装包缺少入口 {sorted(missing)}")
    program = pi["agent"]["child_exec"]
    # MaaFwApp 的 MaaRunner 用 MaaAgentClientCreateTcp(0)。Android 不允许在默认目录创建 IPC 文件。
    mobile = program == "python3"
    client = AgentClient.create_tcp(0) if mobile else AgentClient()
    if not client.bind(resource) or not client.set_timeout(20000):
        raise RuntimeError("AgentClient 无法初始化")
    cmd = [str((folder / program).resolve()) if mxu else program, *pi["agent"]["child_args"], client.identifier]
    # 独立子进程自行解析原生库路径。自包含包走启动脚本，其他桌面包使用 uv 锁定的 wheel。
    env = os.environ.copy()
    if not mobile:  # Android 宿主和 Agent 共享 APK 内的原生库。
        env.pop("MAAFW_BINARY_PATH", None)
    process = subprocess.Popen(cmd, cwd=folder, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        if not client.connect() or not client.connected:
            raise RuntimeError("安装包内的 Agent 未连接")
        registered = {"action": client.custom_action_list, "recognition": client.custom_recognition_list}
        for kind, names in registered.items():
            required = set(re.findall(rf'"custom_{kind}"\s*:\s*"([^"]+)"', "\n".join(definitions)))
            actual = set(names)
            if not required or required != actual:
                raise RuntimeError(f"Custom {kind} 缺少 {sorted(required - actual)}，多余 {sorted(actual - required)}")
        if not client.disconnect() or process.wait(timeout=15):
            raise RuntimeError("Agent 退出异常")
        print(json.dumps({"framework": Library.version(), "python": sys.version.split()[0],
                          "tasks": len(pi["task"]), "groups": len(pi["group"]), "nodes": len(resource.node_list),
                          "customs": {k: len(v) for k, v in registered.items()}}))
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = args.folder.resolve()
    pi = json.loads((folder / "interface.json").read_text(encoding="utf-8"))
    if args.inside:
        handshake(folder, pi)
        return
    agent = pi["agent"]
    flags = agent["child_args"]
    if (agent["child_exec"] != "uv" or flags[:5] != ["run", "--locked", "--no-dev", "--project", "."]
            or flags[-2:] != ["python", "agent/main.py"]):
        raise RuntimeError("仅支持本项目的通用安装包")
    native = folder / "maafw"
    if not native.is_dir():
        native, = (folder / "runtimes").glob("*/native")
    with tempfile.TemporaryDirectory(prefix="maaxxl-runtime-") as tmp:
        env = dict(os.environ, UV_PROJECT_ENVIRONMENT=str(Path(tmp) / "env"),
                   PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", MAAFW_BINARY_PATH=str(native.resolve()))
        subprocess.run(["uv", *flags[:-1], str(Path(__file__).resolve()), str(folder), "--inside"],
                       cwd=folder, env=env, check=True, timeout=300)


if __name__ == "__main__":
    main()

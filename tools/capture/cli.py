"""开发时的只读发现与具名 CLI 会话。设备和会话均由调用者提供。"""

from __future__ import annotations

import json
import subprocess

from tools.paths import ROOT
CLI = ROOT / ".venv/Scripts/maafw-cli.exe"


def cli(*args: str, session: str | None = None):
    select = ["--on", session] if session else []
    if not session and args not in (("session", "list"), ("device", "adb")):
        raise ValueError("执行设备操作前请指定已有的 CLI 会话")
    result = subprocess.run([str(CLI), *select, "--json", *args], check=True, capture_output=True,
                            encoding="utf-8", errors="replace", timeout=35)
    return json.loads(result.stdout)


def xxl_player(address: str) -> str:
    matches = [d["name"] for d in cli("device", "adb")["adb"]
               if d["address"] == address and d["name"].startswith("XXL-MuMuPlayer")]
    if len(matches) != 1:
        raise RuntimeError("没有找到指定地址的唯一 XXL MuMu 实例")
    return matches[0]

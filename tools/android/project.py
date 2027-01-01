"""Android 只保留原生控制器能执行的队尾操作。桌面 PI 和原始资源不变。"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

from tools.project_payload import copy_project

AGENT = {"child_exec": "python3", "child_args": ["-u", "agent/main.py"]}
# 原生控制器可直接执行 StopApp，无桌面 ADB 的 PID 复查、模拟器和客户进程管理。
END = "EndStopGame"
START_GUIDE = {
    "zh_cn": "后台虚拟屏请先运行「{}」，运行期间请勿在前台打开游戏。",
    "zh_tw": "使用背景虛擬螢幕時，請先執行「{}」，執行期間請勿在前景開啟遊戲。",
    "en_us": "Run “{}” first on the virtual display. Keep the game in the background while tasks run.",
    "ja_jp": "仮想画面では最初に「{}」を実行してください。実行中はゲームを前面に出さないでください。",
    "ko_kr": "가상 화면에서는 먼저 ‘{}’ 작업을 실행하세요. 작업 중에는 게임을 전면에 띄우지 마세요.",
}
TRANSLATIONS = {
    "zh_cn": ("游戏和当前模拟器", "游戏", "请放在队尾。关闭 XXL 后结束队列。"),
    "zh_tw": ("遊戲和目前的模擬器", "遊戲", "請放在佇列最後。關閉 XXL 後結束佇列。"),
    "en_us": ("the game and current emulator instance", "the game", "Put this task last. The queue ends after XXL closes."),
    "ja_jp": ("ゲームと現在のエミュレーター", "ゲーム", "最後に設定してください。XXL を閉じてキューを終了します。"),
    "ko_kr": ("게임과 현재 에뮬레이터를", "게임을", "맨 마지막에 배치하세요. XXL을 종료한 후 대기열을 끝냅니다."),
}


def mobile_interface(desktop: dict) -> dict:
    pi = deepcopy(desktop)
    pi["agent"] = deepcopy(AGENT)
    # MaaFwApp 按当前 APK 的 ABI 选择 GitHub Release 附件。桌面客户端另行管理更新。
    pi["github"] = "https://github.com/Higanoneko/MAAXXL"
    task, = (t for t in pi["task"] if t["entry"] == "EndSession")
    options = task.pop("option")
    if set(options) != {"关闭游戏", "关闭模拟器", "关闭MAAXXL"} or "pipeline_override" in task:
        raise ValueError("桌面队尾操作有变化，请复核 Android 任务")
    for option in options:
        del pi["option"][option]
    task.update(entry=END, pipeline_override={END: {"next": []}})
    for preset in pi["preset"]:
        for item in preset["task"]:
            if item["name"] == task["name"]:
                item.pop("option", None)
    return pi


def mobile_texts(lang: str, texts: dict) -> dict:
    old, new, description = TRANSLATIONS[lang]
    result = {k: v for k, v in texts.items() if not k.startswith(("option.closeEmulator.", "option.closeClient.",
                                                                 "option.closeGame."))}
    for key in ("app.welcome", "preset.daily.description", "preset.lite.description"):
        if old not in result[key]:
            raise ValueError(f"请同步 Android 文案 {lang} / {key}")
        result[key] = result[key].replace(old, new)
    result["app.welcome"] += "\n" + START_GUIDE[lang].format(result["task.Startup.label"])
    result["task.EndSession.description"] = description
    return result


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8", newline="\n")


def payload(root: Path, dest: Path, version: str) -> None:
    desktop = copy_project(root, dest, agent=AGENT, version=version, guide=False)
    pi = mobile_interface(desktop)
    write(dest / "interface.json", pi)
    for lang, path in pi["languages"].items():
        file = dest / path
        write(file, mobile_texts(lang, json.loads(file.read_text(encoding="utf-8"))))

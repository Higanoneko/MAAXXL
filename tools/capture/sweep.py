"""单次验证活动批量选满并取消。用 device.py 的项目模型与 Custom，不在 CLI 里执行 Custom。

运行前由开发者核对目标设备的游戏语言和主页，关闭已连接的 CLI 会话。
例如 .venv/Scripts/python.exe -m tools.capture.sweep ja --address <地址> --out debug/probe/65-ja-max
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys

from tools.capture.cli import ROOT, cli, xxl_player
from tools.capture.locale import FRAMES, is_home, read
from tools.replay_preset import device_report

ENTRY = "CheckHomepage_Daily_Event_Battle"
FORBIDDEN = {
    "SweepConfirm", "EventFarmConfirm", "EventFarmLastPass", "EventFarmFight",
    "StartBattle_Daily_Event_Battle", "StoryHardConfirm", "StoryNormalStart", "StoryHardStart",
    "MaterialWorkshopConfirm", "MaterialGymConfirm", "BattleWorkshopStart", "BattleGymStart", "BatchSlide",
}


def dry_patch():
    return {
        **{name: {"enabled": False} for name in sorted(FORBIDDEN)},
        "BatchReady": {"next": ["SweepCancel"]},
        "EventFarmMode": {"next": ["[JumpBack]FarmFirst", "EventFarmSweepOpen"]},
    }


def checked_frames(report: dict, folder: Path, address: str) -> dict[str, Path]:
    names = report["nodes"]
    order = ["IntoEventBattlePage_Daily", "EventFarmSweepOpen", "EventFarmInspect", "BatchSelect",
             "BatchMax", "BatchAdjust", "BatchReady", "SweepCancel", "SweepCancelled"]
    if (report["address"] != address or report["entry"] != ENTRY or report["status"] != "succeeded"
            or names[-1:] != ["AtHomepage_Template"] or set(names) & FORBIDDEN
            or [n for n in names if n in order] != order or report.get("sweep")
            or report["battle"]["start_clicks"] != 0 or any(n.startswith("Flow") for n in names)):
        raise ValueError(f"未能证实本次仅选满与取消 {folder}")
    result = {}
    for node in ("EventFarmSweepOpen", "BatchSelect", "BatchAdjust"):
        filename = f"{names.index(node) + 1:03d}-{node}.png"
        if filename not in report["frames"] or not (folder / filename).is_file():
            raise ValueError(f"缺少 {filename}")
        result[node] = folder / filename
    return result


def collect(language: str, stem: Path, address: str) -> None:
    if cli("session", "list"):
        raise RuntimeError("请先结束自己的 CLI 连接，确保没有并发操作")
    xxl_player(address)
    if stem.suffix or any(stem.parent.glob(stem.name + ".*")) or stem.with_name(stem.name+"-frames").exists():
        raise FileExistsError(stem)
    stem.parent.mkdir(exist_ok=True, parents=True)
    frames = stem.with_name(stem.name+"-frames")
    override = stem.with_suffix(".patch.json")
    override.write_text(json.dumps(dry_patch(), indent=4), encoding="utf8")
    command = [sys.executable, "-X", "utf8", "tools/device.py", "--address", address, "run", ENTRY,
               "--timeout", "110", "--frames", str(frames), "--save", str(stem.with_suffix(".png")),
               "--override-file", str(override)]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf8", errors="replace", timeout=170)
    stem.with_suffix(".log").write_text(result.stdout + result.stderr, encoding="utf8")
    report = device_report(result.stdout)
    stem.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf8")
    result.check_returncode()
    checked_frames(report, frames, address)
    if not is_home(read(stem.with_suffix(".png")), language):
        raise RuntimeError("未回到游戏主页")
    print(language, "最大按钮、选量与取消已确认")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("language", choices=FRAMES)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--address", required=True)
    args = parser.parse_args()
    collect(args.language, args.out.resolve(), args.address)

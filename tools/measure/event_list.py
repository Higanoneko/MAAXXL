"""复核活动末尾的骷髅、普通三星卡和位移。只读 720×1280 的实拍，不加载设备。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import median

import cv2
import numpy as np
from PIL import Image

from tools.paths import EVIDENCE, ROOT

BASE = ROOT / "assets/resource/base"
# 12 月 28 日的五语窗口实录都在选关前滑过头。跨入口回放仅替换这张无文字判据的列表图。
TAIL = EVIDENCE / "event-list-20261229/02-tail-frames"
LAST_STAGE = TAIL / "011-IntoLatestEventBattleLevel.png"
DAILY = BASE / "pipeline/daily/daily_event_battle.json"
NAV = BASE / "pipeline/battle/navigation.json"


def read(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        return np.array(image.convert("RGB"))


def hits(frame, param) -> list[dict]:
    """按节点的 ROI 和阈值匹配，对同一行的相邻像素只记最高分。"""
    x, y, width, height = param["roi"]
    img = frame[y:y + height, x:x + width]
    icon = read(BASE / "image" / param["template"][0])
    mask = None
    if param.get("green_mask"):
        mask = cv2.bitwise_not(cv2.inRange(icon, (0, 255, 0), (0, 255, 0)))
    scores = cv2.matchTemplate(img, icon, cv2.TM_CCOEFF_NORMED, mask=mask)
    scores[~np.isfinite(scores)] = -1
    found = []
    while True:
        _, score, _, (left, top) = cv2.minMaxLoc(scores)
        if score < param["threshold"]:
            return sorted(found, key=lambda row: row["y"])
        h, w = icon.shape[:2]
        found.append({"x": x + left + w // 2, "y": y + top + h // 2, "score": round(score, 5)})
        scores[max(0, top - h // 2):top + h // 2 + 1] = -1


def measure(path: Path) -> dict:
    nodes = {**json.loads(DAILY.read_text(encoding="utf8")), **json.loads(NAV.read_text(encoding="utf8"))}
    frame = read(path)
    if frame.shape != (1280, 720, 3):
        raise ValueError(f"需 720×1280 实拍 {path}")
    skulls = hits(frame, nodes["BattleEventSkull"]["recognition"]["param"])
    cards = hits(frame, nodes["BattleDailyLevelIcon"]["recognition"]["param"])
    gaps = [b["y"] - a["y"] for a, b in zip(skulls, skulls[1:])]
    dx, dy, *_ = nodes["IntoLatestEventBattleLevel"]["action"]["param"]["target_offset"]
    return {
        "file": path.resolve().relative_to(EVIDENCE).as_posix() if path.resolve().is_relative_to(EVIDENCE) else path.name, "challenge": skulls, "ordinary": cards,
        "spacing": median(gaps) if gaps else None,
        "candidate": [cards[-1]["x"] + dx, cards[-1]["y"] + dy] if cards else None,
    }


def pair(before: Path, after: Path) -> dict:
    """记录第一只骷髅的位移。旧手势拉过头时不拿其他同款普通关冒充末关。"""
    first, second = measure(before), measure(after)
    source, target = first["challenge"], second["challenge"]
    return {"start": first, "stop": second, "target_shift": 2 * first["spacing"] if first["spacing"] else None,
            "measured_shift": target[0]["y"] - source[0]["y"] if target and source else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="*", type=Path, help="传入启动并进入活动刷关的 -frames 目录")
    args = parser.parse_args()
    folders = args.folders or sorted({p.parent for p in EVIDENCE.rglob("*-SwipeToFind.png")})
    for folder in folders:
        before, after = list(folder.glob("*-SwipeToFind.png")), list(folder.glob("*-IntoLatestEventBattleLevel.png"))
        if len(before) == len(after) == 1:
            print(json.dumps(pair(before[0], after[0]), ensure_ascii=False))


if __name__ == "__main__":
    main()

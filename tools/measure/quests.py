"""离线核对任务页的模板来源、按钮边角、页签面积和活跃度标志。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

import cv2
import numpy as np


from tools.paths import EVIDENCE as EVIDENCE_DIR, ROOT

BASE = ROOT / "assets/resource/base"
IMAGES = BASE / "image"
QUESTS = IMAGES / "quests"
DISCOVERY = EVIDENCE_DIR / "discovery-20261226"
CLAIMS = DISCOVERY.parent / "assistant-20261226"
DAILY = DISCOVERY / "03-daily.png"
WEEKLY = DISCOVERY / "04-weekly.png"
BUTTON = IMAGES / "rewards/get_all_reward.png"
# 坐标为 x, y, w, h。截取按钮时故意跳过中间的语言文字，只取两端。
CROPS = {
    "clipboard": (DISCOVERY / "01-home.png", (640, 357, 39, 43)),
    "event_clipboard": (DISCOVERY / "17-activity-quests.png", (9, 49, 60, 65)),
    "daily_coin": (DAILY, (139, 315, 32, 31)),
    "weekly_coin": (WEEKLY, (139, 315, 32, 31)),
    "gold_left": (BUTTON, (0, 0, 30, 50)),
    "gold_right": (BUTTON, (127, 0, 30, 50)),
    "gray_left": (WEEKLY, (281, 1186, 30, 50)),
    "gray_right": (WEEKLY, (408, 1186, 30, 50)),
    "daily_ticks": (DAILY, (296, 222, 127, 37)),
    "daily_last": (DAILY, (553, 316, 32, 28)),
    "weekly_last": (WEEKLY, (553, 316, 32, 28)),
    "chest": (CLAIMS / "83-weekly-done.png", (554, 317, 30, 27)),
    "tab_notice": (CLAIMS / "79-weekly-active.png", (451, 1102, 26, 25)),
    "tab_clear": (CLAIMS / "83-weekly-done.png", (451, 1102, 26, 25)),
    "weekly_bell": (CLAIMS / "79-weekly-active.png", (331, 213, 58, 53)),
    "weekly_tick": (CLAIMS / "83-weekly-done.png", (331, 213, 58, 53)),
}


def read(path):
    image = cv2.imread(str(path))
    if image is None:
        raise ValueError(f"图片解码失败 {path}")
    return image


def crop(frame, rect):
    x, y, w, h = rect
    return frame[y:y + h, x:x + w]


def verify_icons(write=False):
    if write:
        QUESTS.mkdir(parents=True, exist_ok=True)
    for name, (path, rect) in CROPS.items():
        original = read(path)
        expected = (50, 157) if path == BUTTON else (1280, 720)
        if original.shape[:2] != expected:
            raise ValueError(f"图像尺寸不符 {path}")
        icon = crop(original, rect)
        target = QUESTS / f"{name}.png"
        if write and not cv2.imwrite(str(target), icon):
            raise OSError(target)
        if not np.array_equal(icon, read(target)):
            raise ValueError(f"模板与原始证据不一致 {target}")


def measure(frame, nodes):
    """从 Pipeline 取 ROI 复算 method 10001 的分数和非连通的像素计数。"""
    values = {}
    for key, node in nodes.items():
        recognition = node.get("recognition", {})
        param = recognition.get("param", {})
        if recognition.get("type") == "TemplateMatch":
            assert param["method"] == 10001
            icon = read(IMAGES / param["template"][0])
            scores = cv2.matchTemplate(crop(frame, param["roi"]), icon, cv2.TM_SQDIFF_NORMED)
            values[key] = round(1 - float(scores.min()), 6)
        elif recognition.get("type") == "ColorMatch":
            assert param["method"] == 4 and not param["connected"]
            lower, upper = (tuple(param[k][::-1]) for k in ("lower", "upper"))
            mask = cv2.inRange(crop(frame, param["roi"]), lower, upper)
            values[key] = cv2.countNonZero(mask)
    return values


def chest_centers(frame):
    """对每日、每周的已领取页测箱体中心，避开横向进度线与下方的数字。"""
    centers = []
    for rough in (235, 319, 402, 485, 569):
        area = frame[318:337, rough-17:rough+17]
        _, x = np.where((area[:, :, 2] < 10) & (area[:, :, 1] > 185))
        centers.append(float((x.min() + x.max()) / 2 + rough - 17) if x.size else None)
    return centers


def first_chest_samples(nodes):
    """保留首档白箱、绿色光效与领取后普通箱的原始读数，独立记录页签和按钮。"""
    sample = re.compile(r"QuestDaily(Chest|Inspect|Done|Final|Claim)|QuestAuditDailyActivity|QuestEnergy")
    keys = ("QuestChest1Locked", "QuestChest1Icon", "QuestChest1Plain", "QuestChest1Glow",
            "QuestDailyNotice", "QuestDailyClear", "QuestDailyTab", "QuestDailyCoin",
            "QuestGrayLeft", "QuestGrayRight", "QuestGoldLeft", "QuestGoldRight")
    subset = {key: nodes[key] for key in keys}
    for path in sorted(DISCOVERY.parent.rglob("*.png")):
        if not sample.search(path.stem):
            continue
        values = measure(read(path), subset)
        yield {"image": path.relative_to(DISCOVERY.parent).as_posix(), **values}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="按原像素重建本模块模板")
    parser.add_argument("--first-chest", action="store_true", help="仅测每日活跃首档及其页签和领奖按钮")
    parser.add_argument("images", nargs="*", type=Path)
    args = parser.parse_args()
    verify_icons(args.write)
    nodes = json.loads((BASE / "pipeline/rewards/quests.json").read_text(encoding="utf-8"))
    if args.first_chest:
        for sample in first_chest_samples(nodes):
            print(json.dumps(sample, ensure_ascii=False))
        return
    paths = args.images or [*sorted(DISCOVERY.rglob("*.png")), *sorted(CLAIMS.glob("*.png"))]
    for path in paths:
        frame = read(path)
        if frame.shape[:2] != (1280, 720):
            raise ValueError(f"需要 720×1280 PNG {path}")
        print(json.dumps({
            "image": path.as_posix(), "centers": chest_centers(frame), **measure(frame, nodes),
        }, ensure_ascii=False))


if __name__ == "__main__":
    main()

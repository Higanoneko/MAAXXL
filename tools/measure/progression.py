"""从 720×1280 的实机帧复核首通标记。只读本机证据，--write 重建新增图标。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from tools.paths import EVIDENCE, ROOT


SAMPLES = EVIDENCE / "progression-20261231"
ASSETS = ROOT / "assets/resource/base/image/battle"
MAIN = SAMPLES / "11-main-landing.png"
EVENT = SAMPLES / "failures/2026.12.31-00.44.42.203_CheckUnfinishedLevel_Event.png"
MOUNTAIN = SAMPLES / "07-mountain.png"
FOREST = SAMPLES / "03-forest.png"

# 仅保留图形与底色，避开关名、楼层、余额。矩形为 x、y、宽、高。
CROPS = {
    "trial_new_stars": (MOUNTAIN, (490, 875, 89, 32)),
    "event_story_book": (EVENT, (146, 240, 83, 91)),
    "event_fight": (SAMPLES / "15-event-list.png", (146, 398, 83, 93)),
    "event_list_ten": (SAMPLES / "15-event-list.png", (483, 480, 96, 26)),
}


def main_story_skip_frame() -> Path:
    """优先复现 #8 的卡点。只保留了首轮实拍时用 #7 的剧情页模拟同一次点击丢失。"""
    reported = SAMPLES / "mumu8-020253/SkipStory.png"
    return reported if reported.is_file() else SAMPLES / "21-main-story-frames/012-SkipStory.png"


def crop(source: Path, box: tuple[int, int, int, int]) -> Image.Image:
    x, y, w, h = box
    with Image.open(source) as frame:
        if frame.size != (720, 1280) or frame.format != "PNG":
            raise ValueError(f"需要 720×1280 无损帧 {source}")
        return frame.convert("RGB").crop((x, y, x + w, y + h))


def count(source, box, low, high):
    rgb = np.asarray(crop(source, box))
    return int(np.all((low <= rgb) & (rgb <= high), axis=2).sum())


def locate(source, template, box, *, correlation=False):
    """与 Pipeline 的默认相关系数、10001（1 - 归一化平方差）保持一致。"""
    with Image.open(ASSETS / template) as image:
        marker = np.asarray(image.convert("RGB"))
    method = cv2.TM_CCOEFF_NORMED if correlation else cv2.TM_SQDIFF_NORMED
    scores = cv2.matchTemplate(np.asarray(crop(source, box)), marker, method)
    _, score, _, (x, y) = cv2.minMaxLoc(scores if correlation else 1 - scores)
    return (x + box[0], y + box[1], marker.shape[1], marker.shape[0]), round(score, 6)


def star_samples():
    """用同一帧相邻两层的图案组合一、二星反例。它们不是实机结算截图。"""
    gray = np.array(crop(*CROPS["trial_new_stars"]))
    clear = np.array(crop(MOUNTAIN, (490, 1035, 89, 32)))
    for stars in range(4):
        sample = gray.copy()
        sample[:, :30 * stars] = clear[:, :30 * stars]
        yield stars, sample


def measure():
    for source in (MAIN, *sorted(SAMPLES.glob("21-main-story-frames/*-ClickLatestAvailableLevel.png"))):
        box, score = locate(source, "../automation/new_level.png", (0, 128, 720, 960), correlation=True)
        x, y, w, h = box
        yield {"image": source.name, "new": box, "score": score,
               "target": (x + w // 2 + 134, y + h // 2 + 66),
               "green": count(source, (x + 338, y + 37, 8, 64), [0, 211, 131], [5, 226, 145])}
    gray = np.asarray(crop(*CROPS["trial_new_stars"]))
    for stars, sample in star_samples():
        score = 1 - float(cv2.matchTemplate(sample, gray, cv2.TM_SQDIFF_NORMED)[0, 0])
        yield {"stars": stars, "synthetic": stars in (1, 2), "score": round(score, 6)}
    for source in (SAMPLES / "08-mountain-ready.png", SAMPLES / "04-forest-ready.png"):
        conditions = (83, 486, 51, 133)
        yield {"image": source.name, "old": locate(source, "trial_conditions.png", conditions),
               "first_clear": locate(source, "../expedition/conditions.png", conditions)}
    for source in (MOUNTAIN, FOREST, EVENT, SAMPLES / "15-event-list.png",
                   *sorted(SAMPLES.glob("*-frames/*-BattleEventOpenFight.png"))):
        box, score = locate(source, "trial_new_stars.png", (480, 193, 113, 827))
        row = {"image": str(source.relative_to(SAMPLES)), "gray_slot": box, "score": score}
        x, y, w, h = box
        if source == EVENT:
            # 原图上第二张卡是第一张锁关。仅测这一段，避免后续锁标的高分替代首行。
            row["lock"] = locate(source, "../automation/locked_event_level.png", (331, 220, 58, 300),
                                 correlation=True)
            left, top, width, height = row["lock"][0]
            row["book"] = locate(source, "event_story_book.png", (left - 203, top - 206, width + 61, height + 80))
        elif source in (MOUNTAIN, FOREST):
            icon = "trial_fist.png" if source == MOUNTAIN else "trial_leaf.png"
            row["icon"] = locate(source, icon, (x - 345, y + 14, w + 3, h + 58))
            row["price"] = locate(source, "trial_cost.png", (x - 10, y + 90, w + 12, h + 4))
            row["zero"] = locate(source, "trial_cost_zero.png", (x + 21, y + 95, w - 24, h - 6))
        else:
            row["fight"] = locate(source, "event_fight.png", (x - 349, y + 8, w + 4, h + 71))
            row["price"] = locate(source, "event_list_ten.png", (x - 12, y + 90, w + 17, h + 4))
        yield row
    for source in (MOUNTAIN, FOREST):
        for state, y in (("locked", 715), ("new", 875), ("clear", 1035)):
            yield {"image": source.name, "state": state, "top": y,
                   "gray": count(source, (490, y, 89, 32), [120, 113, 112], [148, 144, 141])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    for name, (source, box) in CROPS.items():
        image = crop(source, box)
        path = ASSETS / f"{name}.png"
        if args.write:
            image.save(path)
        with Image.open(path) as actual:
            if not np.array_equal(image, actual.convert("RGB")):
                raise ValueError(f"模板不匹配 {path}")
        kind = "digits" if name == "event_list_ten" else "icon"
        print(f"battle/{path.name},{kind},{hashlib.sha256(path.read_bytes()).hexdigest()}")
    for row in measure():
        print(json.dumps(row))


if __name__ == "__main__":
    main()

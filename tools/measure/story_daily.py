"""普通和困难主线的已通关卡片、切换开关及费用。默认核对本地证据，--write 可重建裁图。"""

from __future__ import annotations

import argparse
import json

import cv2
import numpy as np

from tools.paths import EVIDENCE, ROOT

STORY = EVIDENCE / "story-daily-20261227"
NAV = EVIDENCE / "navigation-20261226"
FOLDER = ROOT / "assets/resource/base/image/battle"
# 屏蔽中部名称、角色头像、数字和背景。各块分别是拳头或困难标识、星、闪电及边框。
CARD = (220, 208, 345, 139)
PARTS = {
    "normal": [(237, 225, 76, 86), (457, 212, 89, 31), (466, 301, 26, 27), (358, 336, 154, 8)],
    "hard": [(461, 212, 87, 31), (371, 302, 29, 24), (470, 302, 22, 25), (358, 336, 154, 8)],
}
CROPS = {
    "story_hard_switch": (9, (390, 1184, 58, 56)),
    "story_hard_balance": (12, (409, 84, 40, 40)),
    "story_hard_unit": (12, (475, 1211, 21, 21)),
    "story_hard_token": (57, (444, 495, 36, 36)),
    "story_hard_token_after": (57, (444, 586, 36, 36)),
}


def read(source):
    folder = NAV if str(source).startswith("n") else STORY
    prefix = str(source).removeprefix("n").zfill(2)
    path, = folder.glob(prefix + (".png" if "/" in prefix else "-*.png"))
    image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
    if image.shape != (1280, 720, 3):
        raise ValueError(path)
    return image


def crop(image, rect):
    x, y, w, h = rect
    return image[y:y+h, x:x+w]


def masked(mode):
    source = read(11 if mode == "hard" else 16)
    image = np.full_like(source, (0, 255, 0))
    for part in PARTS[mode]:
        crop(image, part)[:] = crop(source, part)
    return crop(image, CARD)


def templates(write=False):
    images = {name: crop(read(source), rect) for name, (source, rect) in CROPS.items()}
    images.update({f"story_{mode}_row": masked(mode) for mode in PARTS})
    for name, image in images.items():
        path = FOLDER / f"{name}.png"
        if write:
            cv2.imencode(".png", image)[1].tofile(path)
        if not np.array_equal(cv2.imdecode(np.fromfile(path, np.uint8), 1), image):
            raise ValueError(f"模板与原始区域不符 {path}")


def stars(frame, x, y):
    return [cv2.countNonZero(cv2.inRange(crop(frame, (x + 239 + i * 29, y + 5, 28, 31)),
                                        (0, 103, 235), (95, 178, 255))) for i in range(3)]


def observations(frame, mode):
    needle = masked(mode)
    mask = cv2.bitwise_not(cv2.inRange(needle, (0, 255, 0), (0, 255, 0)))
    area = crop(frame, (94, 147, 540, 928))
    scores = cv2.matchTemplate(area, needle, cv2.TM_SQDIFF_NORMED, mask=mask)
    matches = []
    for _ in range(4):
        cost, _, (x, y), _ = cv2.minMaxLoc(scores)
        if cost > 0.2 and matches:
            break
        matches.append({"similarity": round(1 - cost, 5), "xy": [94 + x, 147 + y],
                        "stars": stars(frame, 94 + x, 147 + y)})
        scores[max(0, y-65):y+65] = 5
    return sorted(matches, key=lambda item: item["xy"][1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    templates(args.write)
    for source in (11, 15, 16, 21, 22, "n09", "n10",
                   "24-normal-preview-frames/008-StoryNormalScroll",
                   "24-normal-preview-frames/010-StoryNormalLocate",
                   "26-hard-preview-frames/009-StoryHardLocate"):
        frame = read(source)
        print(json.dumps({"source": source, **{m: observations(frame, m) for m in PARTS}}))
    for mode, number, color in (("normal", 16, (205, 218, 230)), ("hard", 11, (40, 40, 40))):
        x, y, _, height = PARTS[mode][1 if mode == "normal" else 0]
        for i in range(3):
            frame = read(number)
            crop(frame, (x + i * 29, y, 29, height))[:] = color
            print(json.dumps({"masked_star": i + 1, "mode": mode, "top": observations(frame, mode)[0]}))


if __name__ == "__main__":
    main()

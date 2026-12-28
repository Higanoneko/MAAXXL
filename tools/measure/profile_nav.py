"""只核对个人档案返回主页时需要的两个图标。"""

from __future__ import annotations

import argparse
import hashlib
import json
import cv2
import numpy as np

from tools.paths import EVIDENCE, ROOT

BASE = ROOT / "assets/resource/base"
ICONS = BASE / "image/rewards"
LIVE = EVIDENCE / "completion-20261227"
# 纯图标，裁剪框和局部搜索框均为 xywh。
CROPS = {
    "NavPortrait": ("profile_portrait", (4, 45, 69, 67), (0, 37, 81, 84)),
    "NavFile": ("profile_file", (183, 1190, 43, 41), (155, 1175, 98, 78)),
}


def crop(image, roi):
    x, y, w, h = roi
    return image[y:y+h, x:x+w]


def read(path):
    image = cv2.imread(str(path))
    if image is None:
        raise ValueError(path)
    return image


def check(write=False):
    original = read(LIVE / "01-profile.png")
    templates = {}
    for node, (name, rect, _) in CROPS.items():
        target = ICONS / f"{name}.png"
        pixels = crop(original, rect)
        if write and not cv2.imwrite(str(target), pixels):
            raise OSError(target)
        templates[node] = read(target)
        if not np.array_equal(templates[node], pixels):
            raise ValueError(name)
    # 直接采的正反例与第一轮动画帧都保留，避免只测已稳定的画面。
    live = [LIVE / name for name in ("00-home.png", "01-profile.png", "02-profile.png",
                                    "03-back.png", "04-verified.png")]
    for phase in ("OnceWait", "OnceSample", "OnceIdentify"):
        live.extend(sorted(LIVE.rglob(f"*-{phase}.png")))
    for path in [*live, *sorted((EVIDENCE / "discovery-20261226").glob("*.png"))]:
        frame = read(path)
        if frame.shape != (1280, 720, 3):
            continue
        scores = {}
        for node, (_, _, roi) in CROPS.items():
            score = 1 - cv2.matchTemplate(crop(frame, roi), templates[node], cv2.TM_SQDIFF_NORMED).min()
            scores[node] = round(float(score), 5)
        row = {"image": path.relative_to(EVIDENCE).as_posix(), **scores}
        yield row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--visual", action="store_true")
    options = parser.parse_args()
    for result in check(options.write):
        if not options.visual:
            print(json.dumps(result, ensure_ascii=False))
    if options.visual:
        for name, _, _ in CROPS.values():
            path = ICONS / f"{name}.png"
            print(f"rewards/{path.name},icon,{hashlib.sha256(path.read_bytes()).hexdigest()}")

"""复核公共导航锚点。--write 从原帧导出不含文字的局部图，默认只输出测量数据。"""
from pathlib import Path
import argparse

import cv2
import numpy as np

from tools.paths import EVIDENCE, ROOT

NAV = EVIDENCE / "navigation-20261226"
OUTPUT = ROOT / "assets/resource/base/image"

# 720×1280，(源图, xywh 裁剪框, 模板搜索范围)；拳头沿用旧图。
ANCHORS = {
    "MainPageTarget": (None, None, (278, 994, 168, 152)),
    "navigation/drink": ("01-start", (573, 1157, 61, 71), (554, 1137, 101, 108)),
    "navigation/back": ("06-battle-mode", (6, 1195, 55, 34), (0, 1174, 87, 76)),
    "navigation/home": ("14-three-star", (663, 1193, 48, 43), (640, 1174, 80, 76)),
    "navigation/go": ("06-battle-mode", (6, 49, 67, 65), (0, 32, 85, 100)),
    "navigation/quest": ("17-tasks-ready", (9, 49, 60, 65), (0, 32, 85, 100)),
    "navigation/chapter": ("09-levels", (10, 51, 60, 59), (0, 32, 85, 100)),
    "navigation/event": ("22-event", (10, 51, 60, 59), (0, 32, 85, 100)),
    "navigation/cancel": ("03-free-panel", (179, 781, 40, 57), (164, 765, 77, 89)),
    "navigation/quantity": ("03-free-panel", (511, 689, 94, 46), (497, 672, 125, 82)),
    "navigation/panel": ("03-free-panel", (133, 367, 57, 60), (113, 349, 98, 99)),
}


def crop(frame, rect):
    x, y, w, h = rect
    return frame[y:y+h, x:x+w]


def stripes(frame):
    return tuple(cv2.countNonZero(cv2.inRange(frame[y:y+16], (100, 162, 0), (224, 248, 48)))
                 for y in (484, 784))


def measure(paths, write=False):
    templates = []
    for name, (source, rect, roi) in ANCHORS.items():
        filename = OUTPUT / f"{name}.png"
        if source:
            pixels = crop(cv2.imread(str(NAV / f"{source}.png")), rect)
            if write:
                filename.parent.mkdir(parents=True, exist_ok=True)
                if not cv2.imwrite(str(filename), pixels):
                    raise OSError(filename)
            if not np.array_equal(pixels, cv2.imread(str(filename))):
                raise ValueError(f"模板与证据不符 {name}")
        templates.append((cv2.imread(str(filename)), roi))
    for path in paths:
        frame = cv2.imread(str(path))
        if frame is None:
            raise ValueError(path)
        if frame.shape[:2] != (1280, 720):
            raise ValueError(f"需要短边 720 的原图 {path}")
        scores = [1 - cv2.matchTemplate(crop(frame, roi), icon, cv2.TM_SQDIFF_NORMED).min()
                  for icon, roi in templates]
        yield path, scores, stripes(frame)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("images", type=Path, nargs="*")
    args = parser.parse_args()
    print(*(Path(key).name for key in ANCHORS), "upper lower image")
    for path, scores, bands in measure(args.images or sorted(NAV.glob("*.png")), args.write):
        print(*(f"{s:.3f}" for s in scores), *bands, path.stem)

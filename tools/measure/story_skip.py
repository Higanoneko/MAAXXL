"""离线量取五语剧情概要的相似度。仅使用经 StorySkipVerified 核实的实拍。"""
from __future__ import annotations

from itertools import combinations
import json
import sys

import cv2
import numpy as np

from tools.paths import EVIDENCE as EVIDENCE_DIR, ROOT

sys.path.insert(0, str(ROOT / "agent"))
from battle.prompt import similarity, summary_ink

EVENT = EVIDENCE_DIR / "event-i18n-20261227"
SHOTS = ("08-cn-skip", "24-tw-skip", "32-en-skip", "41-ja-skip-frames/003-SkipEventStoryConfirm",
         "49-ko-skip-frames/003-SkipEventStoryConfirm", "18-cn-main-skip", "57-cn-main-skip-frames/003-SkipStoryConfirm")


def masks():
    for key in SHOTS:
        image = cv2.imdecode(np.fromfile(EVENT / (key + ".png"), dtype=np.uint8), cv2.IMREAD_COLOR)
        assert image.shape == (1280, 720, 3), key
        yield key, summary_ink(image)


def results():
    for (a, first), (b, second) in combinations(masks(), 2):
        yield {"first": a, "second": b, "same_text": (a, b) == SHOTS[-2:],
               "pixels": [cv2.countNonZero(first), cv2.countNonZero(second)],
               "similarity": round(similarity(first, second), 6)}


if __name__ == "__main__":
    for row in results():
        print(json.dumps(row))

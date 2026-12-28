"""重建三间培欲室及选人标记，复核心形、进度条、候选框和名单内容。"""

from __future__ import annotations

import argparse
import json
import sys

from tools.paths import EVIDENCE as EVIDENCE_DIR
from tools.measure.local import measure, rebuild
from tools.measure.quests import BASE, IMAGES, ROOT, read

sys.path.insert(0, str(ROOT / "agent"))
EVIDENCE = EVIDENCE_DIR / "session-store-20261227"
OLD = EVIDENCE.parent / "daily-20261227"
DIRECTORY = IMAGES / "session"
PIPELINE = BASE / "pipeline/daily/session_plan.json"

# 取心形内的图案，避开卡面、姓名和头像。灰心、I 至 V 按不同状态保留。
CENTERS = (
    ("15-picker-lower", 113, 666),
    ("15-picker-lower", 340, 666),
    ("16-picker-iv", 566, 706),
    ("11-iii-preview", 340, 590),
    ("16-picker-iv", 453, 706),
    ("16-picker-iv", 113, 706),
)
CROPS = {
    "empty": ("39-open-setup", (345, 331, 31, 32)),
    "empty_dark": ("11-iii-preview", (345, 331, 31, 32)),
    "locked": (OLD / "20-session-gold.png", (335, 960, 49, 59)),
    "remove": ("40-setup-max", (136, 320, 52, 53)),
    "picker": ("39-open-setup", (324, 473, 71, 22)),
    "next_room": ("39-open-setup", (594, 290, 39, 50)),
    "release": ("42-max-release", (150, 444, 45, 68)),
    "mates": ("55-home-mates", (577, 1042, 63, 69)),
    "roster": ("56-mates", (9, 48, 61, 66)),
    "roster_sort": ("56-mates", (653, 135, 54, 54)),
    **{f"heart_{i}": (stem, (x-12, y-11, 24, 21)) for i, (stem, x, y) in enumerate(CENTERS)},
}


def board_marks(frame):
    """用实际 Pipeline 参数复核三舱加号、角标及滑入时的右端胶片。"""
    nodes = json.loads(PIPELINE.read_text(encoding="utf8"))
    return measure(frame, {k: v for k, v in nodes.items()
                           if k.endswith(("Plus", "CornerL", "CornerR", "ThirdFilm"))})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("images", nargs="*")
    args = parser.parse_args()
    rebuild(EVIDENCE, DIRECTORY, CROPS, args.write)
    if not args.images:
        return
    from rooms.vision import bar_stats, cards, ribbon_stats, selection
    for img in args.images:
        frame = read(EVIDENCE / f"{img}.png")
        details = {"image": img, "bars": [bar_stats(frame, i) for i in range(1, 4)]}
        details["marks"] = board_marks(frame)
        roster = "mates" in img or "RosterScan" in img
        details["cards"] = [[c.x, c.y, c.level, c.busy, round(c.score, 4), round(c.margin, 4),
                             selection(frame, c), ribbon_stats(frame, c.x, c.y)]
                            for c in cards(frame, full=False, roster=roster)]
        print(json.dumps(details))


if __name__ == "__main__":
    main()

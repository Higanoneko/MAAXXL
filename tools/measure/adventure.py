"""复核推关、剧情和体力面板。只读 9:16 证据，无设备输入。--write 重建清单中的局部模板。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from tools.measure.local import measure, read, rebuild

from tools.paths import EVIDENCE, ROOT

LIVE = EVIDENCE / "event-i18n-20261227"
BASE = ROOT / "assets/resource/base"
CROPS = {
    "potion_large": ("64-cn-refill", (281, 477, 46, 54)),
    "potion_small": ("65-cn-refill-other", (378, 477, 46, 54)),
    "potion_large_balance": ("64-cn-refill", (176, 608, 40, 40)),
    "potion_small_balance": ("65-cn-refill-other", (176, 608, 40, 40)),
    "potion_large_remaining": ("64-cn-refill", (176, 698, 40, 40)),
    "potion_small_remaining": ("65-cn-refill-other", (176, 698, 40, 40)),
    "potion_large_unit": ("64-cn-refill", (438, 826, 47, 31)),
    "potion_small_unit": ("65-cn-refill-other", (438, 826, 47, 31)),
    "story_menu": ("07-cn-dialogue", (648, 68, 49, 49)),
    "event_zero": ("10-cn-challenge-preview", (380, 1200, 49, 22)),
    "event_ten": (EVIDENCE / "navigation-20261226/26-event-prepare.png", (470, 1200, 57, 22)),
    "event_ten_red": (EVIDENCE / "daily-20261227/90-event-low.png", (470, 1200, 57, 22)),
}
SAMPLES = [
    LIVE / (name + ".png") for name in (
        "64-cn-refill", "65-cn-refill-other", "66-cn-refill-back", "63-cn-low",
        "07-cn-dialogue", "08-cn-skip", "10-cn-challenge-preview",
        "17-cn-main-dialogue", "18-cn-main-skip", "23-tw-dialogue", "24-tw-skip",
    )
] + [EVIDENCE / path for path in (
    "navigation-20261226/26-event-prepare.png", "daily-20261227/90-event-low.png",
    "daily-20261227/91-event-refill-preview.png", "navigation-20261226/11-prepare.png",
    "languages-20261227/42-ja-start.png", "languages-20261227/13-tw-start-frames/002-TapToStart.png",
)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("paths", type=Path, nargs="*")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    rebuild(LIVE, BASE / "image/battle", CROPS, args.write)
    nodes = {n: v for path in (BASE / "pipeline/battle").glob("*.json")
             for n, v in json.loads(path.read_text(encoding="utf-8")).items()
             if n.startswith(("StorySkip", "Adventure", "StoryPotion", "StoryRefill"))}
    for path in args.paths or SAMPLES:
        image = read(path)
        print(json.dumps({"image": path.name, **measure(image, nodes)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

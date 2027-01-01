"""从 #7 无药实拍重建虹石图标，量取两种补给弹窗和备战页的识别分数。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools.measure.adventure import BASE, LIVE
from tools.measure.dialogs import measure as dialog_scores
from tools.measure.local import measure, read, rebuild
from tools.pipeline_nodes import load_pipeline
from tools.paths import EVIDENCE

REFILL = EVIDENCE / "potion-20261231"
# 只含兑换前的虹石图标，右侧余额、下方的报价与剩余次数均在裁剪范围外。
CROPS = {"refill_gem": ("05-refill", (180, 483, 36, 36))}
SAMPLES = [REFILL / "05-refill.png", REFILL / "03-home.png", *(
    LIVE / f"{stem}.png" for stem in (
        "63-cn-low", "64-cn-refill", "65-cn-refill-other", "68-cn-refill-small-tick",
        "73-cn-after-confirm", "74-cn-dose-dismiss",
    )
)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("paths", type=Path, nargs="*")
    args = parser.parse_args()
    rebuild(REFILL, BASE / "image/battle", CROPS, args.write)
    nodes = {k: v for k, v in load_pipeline(BASE / "pipeline/battle").items()
             if k.startswith(("BattleRefillGem", "StoryPotion"))}
    dialogs = load_pipeline(BASE / "pipeline/infra")
    for path in args.paths or SAMPLES:
        image = read(path)
        print(json.dumps({"frame": path.name, **measure(image, nodes), **dialog_scores(image, dialogs)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

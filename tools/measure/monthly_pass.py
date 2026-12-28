"""重建商城月卡无文字图标，核对按钮填充和卡片标记。不会连接设备。"""

from __future__ import annotations

import argparse
import json

from tools.paths import EVIDENCE as EVIDENCE_DIR
from tools.measure.local import measure, rebuild
from tools.measure.quests import BASE, IMAGES, ROOT, read

EVIDENCE = EVIDENCE_DIR / "session-store-20261227"
PIPELINE = BASE / "pipeline/rewards/month_pass.json"
CROPS = {
    "mall": ("01-current", (628, 264, 47, 43)),
    "cart": ("02-store", (6, 51, 65, 62)),
    "tab": ("02-store", (307, 1164, 54, 36)),
    "selected": ("03-month", (307, 1164, 54, 36)),
    "clock": ("03-month", (103, 410, 32, 30)),
    "info": ("03-month", (570, 427, 29, 29)),
    "lower_info": ("03-month", (570, 782, 29, 29)),
    "upper": ("03-month", (509, 473, 94, 90)),
    "lower": ("03-month", (509, 828, 94, 90)),
    "ticket": ("03-month", (298, 643, 58, 34)),
    "voucher": ("03-month", (338, 990, 54, 45)),
}


def samples(nodes, names):
    # 旧红标有绿幕。只用 MaaFW 的原生回放验证，不把背景当相似度。
    selected = {k: v for k, v in nodes.items() if not
                v.get("recognition", {}).get("param", {}).get("green_mask")}
    for name in names:
        yield name, measure(read(EVIDENCE / (name + ".png")), selected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("images", nargs="*", default=["01-current", "02-store", "03-month"])
    args = parser.parse_args()
    rebuild(EVIDENCE, IMAGES / "pass", CROPS, args.write)
    if PIPELINE.exists():
        print(json.dumps(dict(samples(json.loads(PIPELINE.read_text(encoding="utf8")), args.images)),
                         indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

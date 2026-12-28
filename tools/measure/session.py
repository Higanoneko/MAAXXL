"""重建培欲图标并核对 PLAY 余额、按钮状态和双重费用门槛。默认只读。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools.paths import EVIDENCE as EVIDENCE_DIR
from tools.measure.local import measure, rebuild
from tools.measure.quests import BASE, IMAGES, ROOT, read


EVIDENCE = EVIDENCE_DIR / "daily-20261227"
DIRECTORY = IMAGES / "session"
PIPELINE = BASE / "pipeline/daily/session.json"
# 像素来自 9:16 竖屏的 720 短边截图。界面文字、伙伴、房间背景和抽到的牌不参与模板。
CROPS = {
    "home": ("42-home", (80, 1162, 84, 61)),
    "link": ("20-session-gold", (6, 56, 65, 48)),
    "film": ("20-session-gold", (17, 198, 112, 20)),
    "enter": ("20-session-gold", (551, 381, 28, 47)),
    "play": ("21-card-room", (559, 84, 42, 41)),
    "deck": ("21-card-room", (18, 905, 9, 35)),
    "price": ("21-card-room", (392, 1200, 23, 22)),
    "one": ("21-card-room", (416, 1200, 20, 22)),
    "red_one": ("36-zero", (416, 1200, 20, 22)),
    "zero": ("36-zero", (634, 92, 25, 24)),
    "stars": ("23-round-one", (116, 477, 64, 25)),
    "arrow": ("23-round-one", (346, 706, 28, 22)),
    "round1": ("23-round-one", (324, 463, 33, 45)),
    "round2": ("26-current", (324, 463, 33, 45)),
    "round3": ("31-third", (324, 463, 33, 45)),
    "dim_link": ("35-result", (6, 56, 65, 48)),
    "dim_play": ("35-result", (559, 84, 42, 41)),
    "dim_film": ("40-claim", (17, 198, 112, 20)),
    "plus": ("36-zero", (686, 93, 22, 22)),
    # 兑换券、PLAY 和加速弹层共用箭头图标，先区分两列兑换与单列加速。
    "exchange_flag": ("50-play-add", (150, 402, 42, 58)),
    "exchange_arrow": ("50-play-add", (343, 546, 34, 28)),
    "exchange_play": ("50-play-add", (377, 494, 36, 41)),
    "exchange_play_after": ("50-play-add", (377, 585, 36, 41)),
    "exchange_zero": ("50-play-add", (513, 499, 32, 32)),
    "exchange_gain": ("50-play-add", (513, 589, 32, 32)),
    "exchange_done": ("52-ticket-success", (513, 499, 32, 32)),
    "voucher": ("50-play-add", (177, 494, 42, 41)),
    "voucher_account": ("50-play-add", (559, 84, 42, 41)),
    "voucher_after": ("50-play-add", (177, 585, 42, 41)),
    "voucher_pair": ("50-play-add", (323, 672, 44, 28)),
    "play_pair": ("50-play-add", (412, 672, 46, 28)),
    "voucher_price": ("50-play-add", (439, 713, 48, 29)),
    "fast_flag": ("55-direct-result", (150, 385, 42, 58)),
    "fast_play": ("55-direct-result", (277, 500, 37, 42)),
    "fast_play_after": ("55-direct-result", (277, 590, 37, 42)),
    "fast_one": ("55-direct-result", (421, 505, 27, 32)),
    "fast_zero": ("55-direct-result", (421, 595, 27, 32)),
    "fast_count": ("55-direct-result", (394, 661, 42, 28)),
    "fast_minus": ("55-direct-result", (166, 687, 43, 44)),
    "unlock_left": ("71-unlock-stage", (27, 470, 86, 41)),
    "unlock_right": ("71-unlock-stage", (589, 779, 99, 58)),
    "notice_flag": ("72-after-unlock", (150, 426, 42, 54)),
}


def verify_icons(write=False):
    rebuild(EVIDENCE, DIRECTORY, CROPS, write)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="仅按原图重建裁剪图标")
    parser.add_argument("images", nargs="*", type=Path)
    args = parser.parse_args()
    verify_icons(args.write)
    nodes = json.loads(PIPELINE.read_text(encoding="utf-8"))
    for path in args.images or sorted(EVIDENCE.glob("*.png")):
        print(json.dumps({"image": path.name, **measure(read(path), nodes)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

"""原像素复核公会图标、页签与一键领取按钮。不连接设备。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from tools.measure.quests import BASE, CLAIMS, DISCOVERY, IMAGES, crop, measure, read


GUILD = IMAGES / "guild"
REFRESH = CLAIMS.parent / "refresh-20261227"
SIGN_IN = REFRESH / "10-latest.png"
SIGN_THREE = CLAIMS.parent / "routines-20261228/35-real-extended-frames/06-GuildDailyRewards.png"
# 仅裁图标，避开公告、昵称、成员信息、红标、按钮文字和星数。
CROPS = {
    "home_flag": ("13-home", (87, 1053, 55, 51)),
    "target": ("14-guild", (478, 267, 81, 65)),
    "gear": ("14-guild", (647, 96, 50, 48)),
    "title": ("15-guild-quests", (7, 54, 63, 56)),
    "reset": ("15-guild-quests", (499, 1044, 34, 34)),
    "blue": ("19-guild-wish", (126, 196, 37, 36)),
    "pink": ("19-guild-wish", (293, 196, 37, 36)),
    "gold": ("19-guild-wish", (460, 196, 37, 36)),
    "sign_target": (SIGN_IN, (478, 267, 81, 65)),
    "sign_people": (SIGN_IN, (155, 511, 31, 37)),
    "sign_coin": (SIGN_IN, (185, 647, 54, 56)),
    "sign_button": (SIGN_IN, (283, 798, 29, 48)),
}


def verify_icons(write=False):
    if write:
        GUILD.mkdir(parents=True, exist_ok=True)
    for name, (source, rect) in CROPS.items():
        frame = read(source if isinstance(source, Path) else CLAIMS / f"{source}.png")
        if frame.shape[:2] != (1280, 720):
            raise ValueError(source)
        pixels = crop(frame, rect)
        target = GUILD / f"{name}.png"
        if write and not cv2.imwrite(str(target), pixels):
            raise OSError(target)
        if not np.array_equal(read(target), pixels):
            raise ValueError(f"模板与证据不一致 {target}")


def samples():
    return [*sorted(DISCOVERY.rglob("*.png")), *sorted(CLAIMS.glob("1[0-9]-*.png"))]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="从已保存的证据图重建公会模板")
    parser.add_argument("--signin", action="store_true", help="核对三件和四件签到收据上的公会币位置")
    parser.add_argument("images", nargs="*", type=Path)
    args = parser.parse_args()
    verify_icons(args.write)
    directory = BASE / "pipeline/rewards"
    nodes = json.loads((directory / "guild.json").read_text(encoding="utf-8"))
    quests = json.loads((directory / "quests.json").read_text(encoding="utf-8"))
    for name in ("QuestGoldLeft", "QuestGoldRight", "QuestGrayLeft", "QuestGrayRight"):
        nodes[name] = quests[name]
    if args.signin:
        coin = read(GUILD / "sign_coin.png")
        for path in (SIGN_IN, SIGN_THREE):
            frame = read(path)
            matches = cv2.matchTemplate(frame, coin, cv2.TM_SQDIFF_NORMED)
            loc = cv2.minMaxLoc(matches)[2]
            old = crop(frame, (175, 637, 74, 76))
            old_score = 1 - float(cv2.matchTemplate(old, coin, cv2.TM_SQDIFF_NORMED).min())
            print(json.dumps({"image": path.stem, "coin": loc, "old": round(old_score, 6),
                              **{k: v for k, v in measure(frame, nodes).items() if k.startswith("GuildSign")}}))
        return
    for path in args.images or samples():
        frame = read(path)
        if frame.shape[:2] != (1280, 720):
            raise ValueError(f"需要 720×1280 PNG {path}")
        print(json.dumps({"image": path.stem, **measure(frame, nodes)}))


if __name__ == "__main__":
    main()

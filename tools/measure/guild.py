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
ROUTINE = CLAIMS.parent / "guild-20261229"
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
    "pool_star": (ROUTINE / "03-lobby.png", (195, 237, 69, 68)),
    "door_ear": (ROUTINE / "03-lobby.png", (313, 249, 35, 29)),
    "wish_corner": (ROUTINE / "04-wish.png", (90, 467, 36, 39)),
    "wish_corner_end": (ROUTINE / "04-wish.png", (318, 644, 38, 17)),
    "wish_blue": (ROUTINE / "04-wish.png", (231, 510, 33, 32)),
    "pool_progress": (ROUTINE / "04-wish.png", (112, 395, 34, 34)),
    "timer": (ROUTINE / "17-escape.png", (185, 322, 28, 28)),
    "escape_ear": (ROUTINE / "17-escape.png", (302, 402, 115, 50)),
    "escape_progress": (ROUTINE / "17-escape.png", (452, 636, 35, 34)),
    "panel_corner": (ROUTINE / "05-pool-panel.png", (145, 286, 49, 58)),
    "panel_blue": (ROUTINE / "05-pool-panel.png", (127, 616, 37, 39)),
    "panel_pink": (ROUTINE / "05-pool-panel.png", (127, 700, 37, 38)),
    "panel_gold": (ROUTINE / "05-pool-panel.png", (127, 783, 37, 38)),
    "panel_cancel": (ROUTINE / "05-pool-panel.png", (182, 869, 42, 49)),
    "panel_escape": (ROUTINE / "18-escape-panel.png", (130, 385, 141, 52)),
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


def simulated_wish(*, blank: bool):
    """在内存里沿用本人卡与实拍字形。只用于测试领取和空卡分流，不能当作实机领取证据。"""
    image = read(ROUTINE / "15-pool-receipt.png")
    # 按钮只用于验证黄底状态。颜色取自同屏右侧亮按钮，实际点击框始终留在本人卡。
    image[607:649, 102:217] = image[607:649, 378:493]
    for top in (510, 561, 611):
        row = image[top:top + 32]
        if blank:
            # 原图 12 / 20，仅保留斜线并将分母的 0 复制到两侧。
            zero = row[:, 320:333].copy()
            row[:, 264:294] = row[:, 264:265]
            row[:, 306:337] = row[:, 264:265]
            row[:, 278:291] = row[:, 309:322] = zero
        else:
            row[:, 267:293] = row[:, 307:333]
    return image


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

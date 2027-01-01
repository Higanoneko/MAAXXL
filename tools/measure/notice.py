"""离线复测主页红框感叹号。模板得分由 MaaFW 输出，好友行作为同尺寸邮件图标的参照。"""

import json
from pathlib import Path

import cv2

from tools.measure.quests import read
from tools.probe_pipeline import probe, read_frame
from tools.paths import EVIDENCE, ROOT

BASE = ROOT / "assets/resource/base"
ENTRIES = ("Market", "Energy", "Mail", "Quest")


def friend_score(path):
    """好友在邮件下方一格。用同一绿幕模板测量实际可见的侧栏红标，不充当邮件正例。"""
    icon = read(BASE / "image/have_notice.png")
    mask = cv2.bitwise_not(cv2.inRange(icon, (0, 255, 0), (0, 255, 0)))
    region = read_frame(path)[334:382, 36:84]
    result = cv2.matchTemplate(region, icon, cv2.TM_SQDIFF_NORMED, mask=mask)
    return round(1 - cv2.minMaxLoc(result)[0], 6)


def measure():
    nav = EVIDENCE / "navigation-20261226"
    paths = [EVIDENCE / "notice/startup-after-normal-replay.png", *sorted(nav.glob("*.png"))]
    paths.extend(EVIDENCE / "assistant-20261226" / f"{name}.png" for name in (
        "02-now", "09-energy-home", "53-energy", "65-energy-recheck",
        "76-trial-20", "79-weekly-active", "84-weekly-back",
    ))
    names = [f"{entry}NoticeIcon_Template" for entry in ENTRIES]
    combined = [f"Home{entry}Notice_Template" for entry in ENTRIES]
    rows = {}
    readouts = Path(__file__).with_name("data") / "notice.json"
    for item in probe(["AtHomepage_Template", *names, *combined], paths, readouts=readouts):
        path, name = Path(item["image"]), item["node"]
        row = rows.setdefault(path.stem, {})
        if name == "AtHomepage_Template":
            row["home"] = item["hit"]
            if row["home"]:
                row["friend_reference"] = friend_score(path)
        elif name in names:
            scores = [v["score"] for v in item["detail"]["all"]]
            row[ENTRIES[names.index(name)]] = {"score": max(scores, default=None), "local": item["hit"]}
        else:
            row[ENTRIES[combined.index(name)]]["hit"] = item["hit"]
    return rows


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2, allow_nan=False))

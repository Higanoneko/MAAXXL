"""从原始实拍复核打工领取与一键打工。默认只读，--write 才重建图标。"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path

import cv2
import numpy as np

from tools.measure.quests import BASE, CLAIMS, IMAGES, crop, measure, read


READOUTS = Path(__file__).with_name("data") / "work.json"
WORK = IMAGES / "work"
REFRESH = CLAIMS.parent / "refresh-20261227"
AUTO_PANEL = REFRESH / "15-work-in-game.png"
CROPS = {
    # 入口定位针不含右上红标、下方文字，重置时钟不含倒计时。
    "pin": ("85-work-preview", (644, 448, 30, 43)),
    "title": ("86-work-entry", (19, 49, 42, 63)),
    "reset": ("86-work-entry", (252, 159, 34, 34)),
    "auto_left": ("90-work-after", (188, 1186, 30, 50)),
    "auto_right": ("90-work-after", (315, 1186, 30, 50)),
    "auto_dim_pin": (AUTO_PANEL, (19, 49, 42, 63)),
    "auto_tick": (AUTO_PANEL, (116, 348, 36, 37)),
    "auto_header": (AUTO_PANEL, (144, 137, 60, 56)),
    "auto_cancel": (AUTO_PANEL, (182, 1010, 28, 50)),
}


def verify_icons(write=False):
    if write:
        WORK.mkdir(parents=True, exist_ok=True)
    for name, (stem, rect) in CROPS.items():
        original = read(stem if isinstance(stem, Path) else CLAIMS / f"{stem}.png")
        if original.shape[:2] != (1280, 720):
            raise ValueError(stem)
        icon = crop(original, rect)
        target = WORK / f"{name}.png"
        if write and not cv2.imwrite(str(target), icon):
            raise OSError(target)
        if not np.array_equal(read(target), icon):
            raise ValueError(f"图标与原始像素不符 {target}")


def samples():
    return [p for p in sorted(CLAIMS.glob("??-work-*.png")) if 85 <= int(p.name[:2]) <= 95]


def empty_samples():
    """新一天结束后的两次取样，另用有内容、待领取、进行中和组队弹层作反例。"""
    root = REFRESH.parent
    new = root / "ci-pipelines-20261227"
    positives = [new / "07-work-preview.png", new / "07b-empty-2.png"]
    negatives = [*samples(), AUTO_PANEL, root / "daily-20261227/78-work-check.png",
                 *sorted((root / "dispatch-20261226").glob("??-*.png")),
                 *sorted(REFRESH.glob("*-frames/*-DispatchScan.png"))]
    return positives, negatives


def measured_nodes():
    def pipeline(stem):
        return json.loads((BASE / f"pipeline/{stem}.json").read_text(encoding="utf-8"))

    nodes = pipeline("daily/daily_work")
    nodes.update(pipeline("daily/work_auto"))
    nodes.update(json.loads(READOUTS.read_text(encoding="utf-8")))
    nodes["NavBack"] = pipeline("infra/mainpage")["NavBack"]
    popup = pipeline("infra/rewardpopup")
    for name in ("RewardStripeTop", "RewardStripeBottom"):
        param = popup[name]["recognition"]["param"]
        for key in ("lower", "upper"):
            if isinstance(param[key][0], list):
                param[key] = param[key][0]
        nodes[name] = popup[name]
    return nodes


def home_anchors(paths):
    """复算真实命中帧中三个图标各自与联合命中的分布，不把未标注截图当作负样本。"""
    home = json.loads((BASE / "pipeline/infra/mainpage.json").read_text(encoding="utf8"))
    keys = ("MainPage_Template", "NavDrink", "WorkHomePin")
    nodes = {k: home[k] for k in keys[:2]}
    nodes[keys[2]] = measured_nodes()[keys[2]]
    hits, labeled, errors = Counter(), Counter(), []
    lower = dict.fromkeys(keys, 1.0)
    upper = dict.fromkeys(keys, 0.0)
    for path in paths:
        frame = read(path)
        if frame.shape[:2] != (1280, 720):
            continue
        scores = measure(frame, nodes)
        parts = [k for k in keys if scores[k] >= nodes[k]["recognition"]["param"]["threshold"]]
        hits["+".join(parts) or "none"] += 1
        name = path.stem.partition("-")[2]
        if name in ("WorkAutoOpen", "AtHomepage_Template"):
            labeled["home"] += 1
            lower = {k: min(lower[k], scores[k]) for k in keys}
            if len(parts) != len(keys):
                errors.append({"source": path.relative_to(CLAIMS.parent).as_posix(), "scores": scores})
        elif name in ("WorkAutoInspect", "WorkAutoClaim", "DispatchScan", "DispatchEmpty", "DispatchFilled",
                      "QuestCloseReward", "DispatchSubmit", "NavReturn"):
            labeled["other"] += 1
            upper = {k: max(upper[k], scores[k]) for k in keys}
            if set(keys[:2]).issubset(parts):
                errors.append({"source": path.relative_to(CLAIMS.parent).as_posix(), "scores": scores})
    return {"frames": hits.total(), "combinations": dict(hits), "labeled": dict(labeled),
            "min_home": lower, "max_other": upper, "review": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="按证据原像素重建模板")
    parser.add_argument("--anchors", action="store_true", help="从历次任务的节点命中帧核查主页和打工入口")
    parser.add_argument("--empty", action="store_true", help="复测空列表提示框两侧与上、下边界的像素计数")
    parser.add_argument("images", nargs="*", type=Path)
    args = parser.parse_args()
    verify_icons(args.write)
    nodes = measured_nodes()
    if args.anchors:
        paths = args.images or sorted(path for folder in CLAIMS.parent.glob("*-20??????")
                                      for path in folder.rglob("???-*.png") if path.name[:3].isdigit())
        print(json.dumps(home_anchors(paths), ensure_ascii=False, indent=2))
        return
    if args.empty:
        keys = [k for k in nodes if k.startswith("WorkEmpty")]
        for expected, paths in zip((True, False), empty_samples()):
            for path in paths:
                actual = measure(read(path), nodes)
                counts = {k: actual[k] for k in keys}
                hit = all(n >= nodes[k]["recognition"]["param"]["count"] for k, n in counts.items())
                print(json.dumps({"image": path.relative_to(REFRESH.parent).as_posix(), "expected": expected,
                                  "color_hit": hit, **counts}, ensure_ascii=False))
        return
    for path in args.images or samples():
        print(json.dumps({"image": path.stem, **measure(read(path), nodes)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

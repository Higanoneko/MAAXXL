"""打工数字、条件和物品框的原图量取。默认只读，绝不连接设备。"""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path

import cv2
import numpy as np

from tools.measure.work_dispatch import DISPATCH, EVIDENCE, ROUTINES, TEMPLATES, read, vision


LIVE = ROUTINES / "30-work-rechecked-frames"
HALF = EVIDENCE / "guild-20261229/38-work-half-frames"
NUMBERS = TEMPLATES / "digits"
# 右侧半格不取。首格、主奖、三个完整额外格的中心，三种色条独立量取。
CENTERS = (141, 246, 350, 455, 560)
CROPS = {
    "chance": {100: (33, 0), 22: (33, 1), 44: (39, 1), 56: (51, 1), 31: (35, 1),
               62: (41, 1), 78: (53, 1), 40: (HALF / "114-DispatchFilled.png", 3), 25: (67, 3),
               34: (HALF / "068-DispatchEmpty.png", 1), 48: (HALF / "114-DispatchFilled.png", 1)},
    "amount": {1500: (33, 0), 1: (33, 1), 400: (51, 1), 5: (65, 1), 35000: (71, 1),
               270: (35, 2), 72: (53, 3), 3: (67, 3), 6300: (73, 3),
               300: ("02-sticker", 1), 54: ("03-sticker-formed", 3),
               7: (HALF / "036-DispatchEmpty.png", 1), 10: (HALF / "068-DispatchEmpty.png", 1),
               750: (HALF / "058-DispatchEmpty.png", 1)},
    "progress": {"04": (39, 387), "05": (33, 387), "44": (73, 368),
                 "54": (41, 387), "55": (35, 387)},
}


def template_sources():
    for key, samples in CROPS.items():
        for value, (frame, column) in samples.items():
            if isinstance(frame, Path):
                path = frame
            elif isinstance(frame, str):
                path = DISPATCH / f"{frame}.png"
            else:
                path = next(LIVE.glob(f"{frame:03d}-Dispatch*.png"))
            if key == "progress":
                x, y, w, h = column-42, 936, 45, 25
            else:
                cx = CENTERS[column]
                if key == "chance":
                    x, y, w, h = cx-51, 1055, 43 + (11 if column == 0 else 0), 17
                else:
                    x, y, w, h = cx-37, 1135, 74, 16
            yield f"{key}-{value}", path, (x, y, w, h)


def verify_numbers(write=False):
    if write:
        NUMBERS.mkdir(parents=True, exist_ok=True)
    for name, source, (x, y, w, h) in template_sources():
        image = read(source)
        assert image.shape == (1280, 720, 3)
        crop = image[y:y+h, x:x+w]
        target = NUMBERS / f"{name}.png"
        if write:
            cv2.imencode(".png", crop)[1].tofile(target)
        if not np.array_equal(read(target), crop):
            raise ValueError(f"{target} 与 {source} 不符")


def sample_paths():
    for stem in ("02-sticker", "03-sticker-formed", "05-ticket", "06-ticket-formed",
                 "08-food", "09-food-formed", "21-ticket-two", "22-ticket-wood-formed"):
        yield DISPATCH / f"{stem}.png"
    for folder in sorted(ROUTINES.glob("*work*-frames")):
        for p in sorted(folder.glob("*-Dispatch*.png")):
            if p.stem.split("-")[-1] in {"DispatchEmpty", "DispatchFilled", "DispatchSubmit"}:
                yield p


def measure(path):
    image = read(path)
    team = vision.read_team(image)
    return {"source": path.relative_to(EVIDENCE).as_posix(), "team": asdict(team) if team else None}


def calibrate():
    """复核数字模板、颜色及历史桌面。只保存识别摘要，不输出角色和账号画面。"""
    from collections import Counter, defaultdict
    from work import readouts as ro
    from work.planner import plan

    scores = defaultdict(list)
    colors = defaultdict(list)
    progress = defaultdict(list)
    count = Counter()
    missed = []
    sources = [*sample_paths()]
    live = EVIDENCE / "work-20261228/22-title-to-work-frames"
    for path in sorted(live.glob("*-Dispatch*.png")):
        if path.stem.split("-")[-1] in {"DispatchEmpty", "DispatchFilled", "DispatchSubmit"}:
            sources.append(path)

    def record(kind, area):
        hits = ro.scores(kind, area)
        if hits:
            scores[kind].append((hits[0][0], hits[0][0] - hits[1][0] if len(hits) > 1 else None))
        if ro.classify(kind, area) is None:
            count[f"{kind}_unknown"] += 1

    for source in sources:
        image = read(source)
        team = vision.read_team(image)
        if team is None:
            missed.append(source.relative_to(EVIDENCE).as_posix())
            continue
        count["filled" if team.formed else "empty"] += 1
        area = ro.progress_area(image)
        if area is not None:
            record("progress", area)
            fg = area[ro._ink("progress", area) > 0.5].astype(np.int16)
            if len(fg):
                key = "empty" if not team.formed else "formed"
                progress[key].append(float(np.median(fg[:, 2] - fg[:, 1])))
            if ro._required_only(area) != team.need.count:
                count["suffix_inconsistent"] += 1
        for i, prize in enumerate(team.prizes):
            border, rate, amount = ro.fields(image, i)
            record("chance", rate)
            record("amount", amount)
            counts = {}
            for name, rgb in ro.COLORS.items():
                diff = border[:, :, ::-1].astype(np.int16) - np.array(rgb)
                counts[name] = int(np.count_nonzero(np.max(np.abs(diff), axis=2) <= 32))
            for name, hits in counts.items():
                colors[name if name == prize.grade else "other"].append(hits)

    history = sorted(LIVE.glob("*-DispatchEmpty.png"))[:12]
    offers = {i: vision.read_team(read(p)) for i, p in enumerate(history)}
    selected = plan(offers, 3)
    return {
        "source": "dispatch-20261226, routines-20261228 and work-20261228/22",
        "templates": {name: [p.relative_to(EVIDENCE).as_posix(), xywh]
                      for name, p, xywh in template_sources()},
        "frames": len(sources), "counts": dict(count), "rejected": missed,
        "observed_digits": {k: {"n": len(v), "min_score": round(min(a for a, _ in v), 6),
                                 "min_margin_with_multiple_labels": round(min(b for _, b in v if b is not None), 6)}
                            for k, v in sorted(scores.items())},
        "progress_median_R_minus_G": {k: [min(v), max(v)] for k, v in progress.items()},
        "border_RGB": ro.COLORS, "border_matching_pixels": {k: [min(v), max(v)] for k, v in colors.items()},
        "history_30": {"candidates": len(offers), "vacancies": 3,
                       "result_one_based": [{"row": i + 1, "need": asdict(offers[i].need),
                                             "main": asdict(offers[i].prizes[1])} for i in selected]},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calibrate", type=Path, help="保存实拍的数字、颜色与奖励排序量取结果")
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--out", type=Path)
    parser.add_argument("paths", nargs="*", type=Path)
    args = parser.parse_args()
    verify_numbers(args.write)
    if args.calibrate:
        args.calibrate.write_text(json.dumps(calibrate(), indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    if args.out or args.paths:
        body = "".join(json.dumps(measure(p), ensure_ascii=False) + "\n" for p in (args.paths or sample_paths()))
        if args.out:
            args.out.write_text(body, encoding="utf8")
        else:
            print(body, end="")


if __name__ == "__main__":
    main()

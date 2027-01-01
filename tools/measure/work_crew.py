"""用本机选人实拍复测 M/L 头像、任务标题和加成，分别统计 XL/XXL 无加成样本。

python -m tools.measure.work_crew --out <报告路径>
不访问站点，不保存原头像，不连接模拟器。
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from tools.measure.work_picker import ROOT, read
from work.catalog import TITLE_ROI, catalog, fingerprint, read_category
from work.picker_vision import available, picker_page, similarity

LIVE = ROOT / "76-work-half-frames"
SHIFT = ROOT.parent / "optimization-20261231/17-shift-frames"
SKINS = ROOT.parent / "crew-skins-20270101"
# 以下是截图标题直接可辨的类别。实拍 9、17、23、29、47 是选人前的空队。
DETAILS = {9: "fair", 17: "survey", 23: "survey", 29: "other", 47: "survey"}
LIVE_DETAILS = {25: "survey", 29: "survey", 33: "tasting", 39: "fair", 45: "fair", 51: "other",
                55: "fair", 73: "fair", 97: "survey", 121: "survey", 147: "other", 175: "tasting"}
# 01～06 是园游会导游，10～14 是园游会陪玩。按各自上一帧标题核对。
MANUAL = {**dict.fromkeys(range(1, 7), "fair"), **dict.fromkeys(range(10, 15), "fair"),
          **dict.fromkeys((18, 19, 20, 24), "survey"), **dict.fromkeys(range(30, 43), "other"),
          **dict.fromkeys(range(48, 54), "survey"), **dict.fromkeys(range(65, 73), "survey")}


def title_measurements():
    from tools.measure.game_languages import Probe, Tasker, LoggingLevelEnum
    from utils.recognition import text_reader

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    context = Probe()
    for sources, folder in ((DETAILS, ROOT), (LIVE_DETAILS, LIVE)):
        for i, expected in sources.items():
            path, = folder.glob(f"{i:02}-*.png" if folder == ROOT else f"{i:03}-DispatchEmpty.png")
            reader = text_reader(context, read(path), 0.66)
            observed = []

            def read_title(roi, model, *, reader=reader, observed=observed):
                text = reader(roi, model)
                observed.append((model, text))
                return text

            category = read_category(read_title)
            if category != expected:
                raise ValueError((path.name, observed, expected))
            yield {"sample": path.name, "labels": observed, "category": category}


def cards():
    refs = catalog()
    samples, previous = [], defaultdict(list)
    unskilled = Counter()
    for folder, pattern in ((ROOT, "??-*.png"), (LIVE, "*-DispatchPickRead.png"),
                            (SHIFT, "*-DispatchPickRead.png"), (SKINS, "21-pick-*.png")):
        for path in sorted(folder.glob(pattern)):
            image = read(path)
            if not picker_page(image):
                continue
            index = int(path.name.partition("-")[0])
            if folder == ROOT:
                kind = MANUAL.get(index)
            elif folder == LIVE:
                kind = LIVE_DETAILS[max(i for i in LIVE_DETAILS if i < index)]
            else:
                kind = "survey" if folder == SKINS else None
            for card in available(image):
                scores = refs.scores(card)
                hit = refs.identify(card)
                if not card.member.worker:
                    if hit or card.member.yellow or card.member.special:
                        raise ValueError("高稀有度卡片误入专属库或加成矛盾")
                    unskilled[card.member.rarity] += 1
                    continue
                if not hit:
                    raise ValueError((path.name, card.x, scores))
                if kind and card.member.special != (hit.specialty == kind):
                    raise ValueError((path.name, hit.id, kind, hit.specialty, card.member.special))
                vector = fingerprint(card.portrait)
                # 标记最近的采样特征，不据此断言玩家穿戴了某件时装。
                poses = ((0, hit.portrait), *hit.skins)
                nearest = [s for s, v in poses if (v ^ vector).bit_count() == scores[0][0]]
                other = min(m.distance(vector) for m in refs.members if m.id != hit.id)
                if other <= scores[0][0]:
                    raise ValueError(("徽章与全表近邻不一致", path.name, card.x, hit.id, other))
                previous[hit.id].append(card)
                samples.append({"frame": path.relative_to(ROOT.parent).as_posix(),
                                "x": card.x, "id": hit.id, "category": kind,
                                "nearest": nearest, "default_distance": (hit.portrait ^ vector).bit_count(),
                                "nearest_other": other,
                                "double": card.member.double, "distance": scores[0][0],
                                "margin": scores[1][0] - scores[0][0] if len(scores) > 1 else None})
    # 同属性同职业同稀有度时，避免相邻卡面的最优次序偶然对调。
    within = min(similarity(card.portrait, group[0].portrait)
                 for group in previous.values() for card in group)
    between = max(similarity(a[0].portrait, b[0].portrait)
                  for u, a in previous.items() for v, b in previous.items() if u != v)
    variants = [face for m in refs.members for _, face in ((0, m.portrait), *m.skins)]
    return {"count": len(samples), "profiles": len(previous), "no_bonus": dict(unskilled),
            "appearances": len(variants), "distinct": len(set(variants)),
            "default_max": max(x["default_distance"] for x in samples),
            "improved": sum(x["distance"] < x["default_distance"] for x in samples),
            "min_other": min(x["nearest_other"] for x in samples),
            "general_only": sorted(ref.id for ref in refs.members if ref.sticker_only and ref.id in previous),
            "max_distance": max(x["distance"] for x in samples),
            "min_margin": min(x["margin"] for x in samples if x["margin"] is not None),
            "matched_arrow_checks": sum(bool(x["category"]) for x in samples),
            "same_min": round(within, 5), "different_max": round(between, 5)}, samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    stats, samples = cards()
    titles = list(title_measurements())
    head = {**stats, "title_roi": TITLE_ROI, "title_checks": len(titles)}
    args.out.write_text(json.dumps({**head, "titles": titles, "cards": samples},
                                   ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(head)


if __name__ == "__main__":
    main()

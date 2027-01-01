"""只读统计打工界面的奖励预览。按实际格子去重列举显示值，不能把画面次数换算成掉率。"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path

import cv2
import numpy as np

from tools.measure.work_rewards import EVIDENCE, read, sample_paths, vision
from market.art import ART_MARGIN, template_by_name
from market.infra.art import art_variants, rank_templates
from utils.paths import IMAGE_DIR
from work import readouts
from work.offers import prize_name


def preview_paths():
    files = {p for p in sample_paths() if not p.stem.endswith("DispatchSubmit")}
    for folder in ("work-20261228", "guild-20261229"):
        for node in ("DispatchEmpty", "DispatchFilled"):
            files.update((EVIDENCE / folder).glob(f"*-frames/*-{node}.png"))
    return sorted(files)


def art_catalog():
    """仅辅助离线核对未命名的框色，不能据此提高派遣档位或授权购买。"""
    for name, stem in template_by_name().items():
        path = IMAGE_DIR / "market/items" / f"{stem}.png"
        raw = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        yield name, art_variants(raw, vision.ART_SIZES[46])


def summarize(paths):
    distinct = {}
    digit_scores = defaultdict(list)
    runner = []
    missing = []
    unknown = []
    catalog = tuple(art_catalog())
    total = 0
    for path in paths:
        total += 1
        source = path.relative_to(EVIDENCE).as_posix()
        image = read(path)
        team = vision.read_team(image)
        if team is None:
            missing.append(source)
            continue
        for index, prize in enumerate(team.prizes):
            _, chance, amount = readouts.fields(image, index)
            for kind, area in (("chance", chance), ("amount", amount)):
                best, *rest = readouts.scores(kind, area)
                if readouts.classify(kind, area) is None:
                    unknown.append([source, index, kind])
                else:
                    digit_scores[kind].append((best[0], best[0] - rest[0][0] if rest else 1))
            x = readouts.CENTERS[index]
            area = image[1069:1139, x-38:x+38]
            runner.append(vision.reward_scores(area, 46)["征才广告"])
            name = prize_name(prize)
            evidence = "打工图标"
            if not prize.name:
                alt = rank_templates(area, catalog)
                if alt.score >= 0.90 and alt.score - alt.runner_up >= ART_MARGIN:
                    name = alt.name
                    evidence = "市集图标复核"
                else:
                    evidence = "仅框色"
            slot = "固定" if not index else "主奖" if index == 1 else "额外"
            state = "已编队" if team.formed else "空队"
            key = name, state, slot, prize.chance, prize.amount, evidence
            distinct.setdefault(key, {"name": name, "state": state, "slot": slot, "chance": prize.chance,
                                      "amount": prize.amount, "method": evidence, "source": source, "cell": index})
    return {"frames": total, "rejected": missing, "unknown": unknown,
            "digits": {kind: {"n": len(data), "min_score": round(min(v[0] for v in data), 6),
                              "min_margin": round(min(v[1] for v in data), 6)}
                       for kind, data in digit_scores.items()},
            "flyer_peak": round(max(runner), 6) if runner else None,
            "rows": list(distinct.values())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = summarize(preview_paths())
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({**report, "rows": len(report["rows"])}, ensure_ascii=False))

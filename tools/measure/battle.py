"""复核战斗模板与 RGB 判据。默认只读，传 --write 按原始像素裁出模板。"""

from __future__ import annotations

import argparse
import json
import sys
from itertools import groupby
from operator import itemgetter
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


from tools.paths import EVIDENCE as EVIDENCE_DIR, ROOT

EVIDENCE = EVIDENCE_DIR / "navigation-20261226"
BASE = ROOT / "assets/resource/base"
TEMPLATES = BASE / "image/battle"
STAR_SLOTS = ("BattleStarLeft", "BattleStarMiddle", "BattleStarRight")
CONFIRMED = {"defeat": 0, "one_star": 1, "two_stars": 2, "three_stars": 3}
RESULT_NODES = [
    "BattleResultPanel", "BattleResultStars", *STAR_SLOTS,
    "BattleZeroStars", "BattleOneStar", "BattleTwoStars", "BattleThreeStars",
]

# 每项是文件名和基线截图中的 x, y, w, h。避开关卡名、角色、语言及动态数值。
CROPS = {
    # 独立裁出实拍左橙星与中右两灰星。两者同屏的 1 星结算仍待补样。
    "result_first_lit": ("../challenge-20261227/33-forest-88-result", (451, 905, 38, 37)),
    "result_last_dim": ("../challenge-20261227/08-forest-zero", (493, 905, 80, 37)),
    "result_two": ("../challenge-20261227/33-forest-88-result", (451, 905, 122, 37)),
    "result_empty": ("../challenge-20261227/08-forest-zero", (451, 905, 122, 37)),
    "story_arrow": ("06-battle-mode", (197, 475, 146, 78)),
    "challenge_hex": ("06-battle-mode", (546, 719, 137, 146)),
    "normal_switch": ("07-chapter", (276, 1183, 66, 56)),
    "chapter_star": ("08-chapter-normal", (237, 744, 36, 34)),
    "level_arrow": ("09-levels", (4, 45, 71, 72)),
    "team_left": ("11-prepare", (5, 1004, 43, 49)),
    "team_left_edge": ("../refresh-20261227/23-workshop", (4, 1007, 33, 43)),
    "start_energy": ("11-prepare", (470, 1198, 26, 26)),
    "result_report": ("14-three-star", (584, 897, 53, 53)),
    "result_coin": ("14-three-star", (504, 970, 36, 36)),
    "result_stars": ("14-three-star", (450, 904, 124, 40)),
    "next_corner": ("14-three-star", (371, 1183, 27, 27)),
    "repeat_corner": ("14-three-star", (186, 1183, 27, 27)),
    "event_header": ("22-event", (4, 44, 71, 73)),
    "event_tasks": ("24-event-levels", (582, 143, 52, 52)),
    "event_skull": ("24-event-levels", (144, 484, 86, 84)),
    "event_row": ("25-event-scroll", (143, 819, 439, 124)),
}


def frame(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        if image.size != (720, 1280) or image.format != "PNG":
            raise ValueError(f"需 720×1280 PNG：{path}")
        return np.asarray(image.convert("RGB"))


def rect(image: np.ndarray, roi) -> np.ndarray:
    x, y, w, h = roi
    return image[y : y + h, x : x + w]


def crop(name: str) -> np.ndarray:
    source, roi = CROPS[name]
    image = frame(EVIDENCE / f"{source}.png")
    if name == "event_row":
        # 同一行的拳头、三星和体力图标。避开关卡名、等级、体力值和活动背景。
        masked = np.full_like(image, [0, 255, 0])
        for part in [(146, 833, 82, 92), (489, 822, 89, 28), (490, 914, 27, 26)]:
            rect(masked, part)[:] = rect(image, part)
        image = masked
    return rect(image, roi)


def color_count(image: np.ndarray, param: dict) -> int:
    mask = cv2.inRange(rect(image, param["roi"]), np.ravel(param["lower"]), np.ravel(param["upper"]))
    if not param.get("connected"):
        return cv2.countNonZero(mask)
    stats = cv2.connectedComponentsWithStats(mask)[2]
    return int(stats[1:, cv2.CC_STAT_AREA].max(initial=0))


def result_diagnosis(hits: dict[str, bool]) -> dict:
    """只报告整组形状、分隔条和独立星槽都确认的结果。"""
    slots = {name: hits[name] for name in STAR_SLOTS}
    lower_bound = sum(slots.values()) if hits["BattleResultPanel"] else None
    if not hits["BattleResultPanel"]:
        state = "not_result"
        reason = "未确认战报和金币同时出现，不能判定为结算页"
    elif hits.get("BattleZeroStars") and not lower_bound:
        state = "defeat"
        reason = "战败，已确认灰色分隔条和三个灰星槽"
    elif hits.get("BattleOneStar") and list(slots.values()) == [True, False, False]:
        state = "one_star"
        reason = "胜利页左星亮，中右两灰星，按一星停止"
    elif hits.get("BattleTwoStars") and list(slots.values()) == [True, True, False]:
        state = "two_stars"
        reason = "已确认两星，停止继续战斗"
    elif hits["BattleThreeStars"]:
        state = "three_stars"
        reason = "已确认三星"
    elif not lower_bound:
        state = "no_lit_slot"
        reason = "没有星槽达到亮色阈值，无法区分暗星、动画或遮挡"
    elif not all(slots[name] for name in STAR_SLOTS[:lower_bound]):
        state = "nonconsecutive_slots"
        reason = "左侧存在未确认的星槽，请检查遮挡、动画或星槽位置"
    elif lower_bound < 3:
        state = "left_lit" if lower_bound == 1 else "left_middle_lit"
        reason = f"仅确认左起 {lower_bound} 个槽的亮色，无法确认实际星级"
    else:
        state = "unconfirmed_shape"
        reason = "未确认并排三星轮廓"
    return {
        "hits": hits,
        "state": state,
        "lit_slots_lower_bound": 0 if state == "defeat" else lower_bound or None,
        "confirmed_stars": CONFIRMED.get(state),
        "reason": reason,
    }


def result_observations(rows) -> dict:
    """使用这次 MaaFW 识别自身的候选与阈值，兼顾被阈值拒绝的小色块。"""
    records = {row["node"]: row for row in rows}
    observations = {}
    for name in STAR_SLOTS:
        record = records[name]
        candidates = record["detail"]["all"]
        observations[name] = {
            "max_connected_pixels": max((item["count"] for item in candidates), default=0),
            "required_pixels": record["recognition"]["param"]["count"],
        }
    hits = {name: row["hit"] for name, row in records.items()}
    return {**result_diagnosis(hits), "slot_measurements": observations}


def scan_new_markers(paths: list[Path]):
    """用已有 NEW 模板查找待人工复核的整屏证据。不把最高分当成命中。"""
    data = json.loads((BASE / "pipeline/battle/navigation.json").read_text(encoding="utf-8"))
    param = data["BattleLevelNew"]["recognition"]["param"]
    with Image.open(BASE / "image" / param["template"][0]) as image:
        template = np.asarray(image.convert("RGB"))
    for path in paths:
        candidates = sorted(path.rglob("*.png")) if path.is_dir() else [path]
        matches, rejected, skipped = [], [], 0
        for source in candidates:
            try:
                with Image.open(source) as image:
                    if image.width * 16 != image.height * 9:
                        skipped += 1
                        continue
                    rgb = np.asarray(image.convert("RGB"))
            except OSError:
                skipped += 1
                continue
            baseline = cv2.resize(rgb, (720, 1280), interpolation=cv2.INTER_AREA)
            area = rect(baseline, param["roi"])
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
            item = {
                "image": source.as_posix(), "score": round(score, 6),
                "top_left": [x + param["roi"][0], y + param["roi"][1]],
            }
            (matches if score >= param["threshold"] else rejected).append(item)
        yield {
            "path": path.as_posix(), "threshold": param["threshold"],
            "checked": len(matches) + len(rejected), "skipped": skipped, "candidates": matches,
            "best_rejected": max(rejected, key=itemgetter("score"), default=None),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="按证据图更新模板")
    mode.add_argument("--diagnose", action="store_true", help="用 MaaFW 原生识别逐槽排查结算截图")
    mode.add_argument("--find-new", action="store_true", help="在选定 PNG 或目录中筛选竖屏 NEW 正例候选")
    parser.add_argument("images", nargs="*", type=Path, help="另选待量取的基线截图")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if args.find_new:
        for summary in scan_new_markers(args.images or [EVIDENCE]):
            print(json.dumps(summary, ensure_ascii=False))
        return
    images = args.images or sorted(EVIDENCE.glob("*.png"))
    if args.diagnose:
        from tools.probe_pipeline import probe

        results = probe(RESULT_NODES, images)
        for path, rows in groupby(results, key=itemgetter("image")):
            print(json.dumps({"image": path, **result_observations(rows)}, ensure_ascii=False))
        return
    if args.write:
        TEMPLATES.mkdir(exist_ok=True)
    for name in CROPS:
        path = TEMPLATES / f"{name}.png"
        pixels = crop(name)
        if args.write:
            Image.fromarray(pixels).save(path)
        with Image.open(path) as template:
            if not np.array_equal(pixels, np.asarray(template.convert("RGB"))):
                raise ValueError(f"模板与证据不一致：{path}")

    colors = {}
    paths = [*(BASE / "pipeline/battle").glob("*.json"), BASE / "pipeline/daily/daily_event_battle.json"]
    for path in paths:
        for name, node in json.loads(path.read_text(encoding="utf-8")).items():
            reco = node.get("recognition", {})
            if reco.get("type") == "ColorMatch":
                colors[name] = reco["param"]
    for path in images:
        image = frame(path)
        counts = {name: color_count(image, param) for name, param in colors.items()}
        print(json.dumps({"image": path.name, **counts}, ensure_ascii=False))


if __name__ == "__main__":
    main()

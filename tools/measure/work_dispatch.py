"""复核打工派遣的列表、编队和 RGB 连通块。默认只读本地实拍，不连接设备。"""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

import cv2
import numpy as np

from tools.paths import EVIDENCE, ROOT

if str(ROOT / "agent") not in sys.path:
    sys.path.insert(0, str(ROOT / "agent"))

from utils.paths import IMAGE_DIR
from work import vision


CLAIMS = EVIDENCE / "assistant-20261226"
DISPATCH = EVIDENCE / "dispatch-20261226"
TEMPLATES = IMAGE_DIR / "work_dispatch"
ROUTINES = EVIDENCE / "routines-20261228"
LIVE = ROUTINES / "28-work-preview-frames"
EXTRA_ICONS = {
    "support": (ROUTINES / "28-work-preview.png", (282, 930, 32, 34)),
    "disrupt": (LIVE / "076-DispatchEmpty.png", (282, 930, 32, 34)),
}
CROPS = {
    "clock": ("01-board", (253, 325, 27, 26)),
    "dim_title": ("02-sticker", (18, 49, 43, 62)),
    "bar": ("02-sticker", (238, 550, 136, 36)),
    "empty": ("02-sticker", (126, 709, 25, 27)),
    "fighter": ("02-sticker", (284, 931, 30, 31)),
    "four": ("05-ticket", (304, 930, 28, 32)),
    "wood": ("21-ticket-two", (282, 930, 33, 33)),
}


def read(path: Path) -> np.ndarray:
    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(path)
    return image


TICKET_CROPS = {
    "hard_stage_ticket": (DISPATCH / "01-board.png", (143, 261, 52, 52)),
    "gym_ticket": (EVIDENCE / "guild-20261229/35-work-half-frames/017-DispatchScan.png", (143, 755, 52, 52)),
}


def verify_icons(write=False):
    if write:
        TEMPLATES.mkdir(parents=True, exist_ok=True)
    sources = {key: (DISPATCH / f"{stem}.png", region) for key, (stem, region) in CROPS.items()}
    for key, (source, (x, y, w, h)) in {**sources, **EXTRA_ICONS, **TICKET_CROPS}.items():
        image = read(source)
        if image.shape != (1280, 720, 3):
            raise ValueError(source)
        crop = image[y:y+h, x:x+w]
        path = (IMAGE_DIR / "goods" if key in TICKET_CROPS else TEMPLATES) / f"{key}.png"
        if write:
            cv2.imencode(".png", crop)[1].tofile(path)
        if not np.array_equal(read(path), crop):
            raise ValueError(f"证据与图标不符 {path}")


def samples():
    before = [p for p in sorted(CLAIMS.glob("??-work-*.png")) if 85 <= int(p.name[:2]) <= 95]
    return [*before, *sorted(DISPATCH.glob("*.png"))]


def measure(image):
    rows = []
    records = vision.read_rows(image)
    for record in records:
        row = image[record.top:record.top + 141]
        scores = vision.reward_scores(row[24:101, 130:208], 52)
        rows.append({**{k: v for k, v in vars(record).items() if k != "sample"}, "counts": vision.row_counts(row),
                     "clock": round(vision.clock_score(row), 4),
                     "best_icon": round(max(scores.values()), 4)})
    team = vision.read_team(image)
    values = None
    if team:
        values = {**asdict(team), "condition": vision.condition_scores(image),
                  "base_areas": vision.bonus_areas(image, extra=False),
                  "extra_areas": vision.bonus_areas(image, extra=True),
                  "best_icon": round(max(vision.reward_scores(image[1069:1139, 205:281], 46).values()), 4)}
    return {"rows": rows, "team": values, "edges": vision.row_edges(image) if records else (),
            "trailing_partial": vision.has_trailing_partial(image, records) if records else None}


def simulated_flyer(board_size=72, team_size=64):
    """在实拍的两个主奖位置叠加现有市集美术，仅作缩放接线正例，不作为掉落记录。"""
    art = IMAGE_DIR / "market/items/recruit_flyer.png"
    rgba = cv2.imdecode(np.fromfile(art, np.uint8), cv2.IMREAD_UNCHANGED)

    def place(frame, cx, cy, size):
        patch = cv2.resize(rgba, (size, size), interpolation=cv2.INTER_AREA)
        alpha = patch[:, :, 3:4].astype(np.float32) / 255
        x, y = cx - size // 2, cy - size // 2
        frame[y:y+size, x:x+size] = np.rint(patch[:, :, :3] * alpha + (1-alpha) * (48, 50, 54))
        return frame

    return (place(read(DISPATCH / "01-board.png"), 169, 287, board_size),
            place(read(DISPATCH / "03-sticker-formed.png"), 246, 1100, team_size))


def compare_rewards():
    board = read(DISPATCH / "01-board.png")
    teams = {stem: read(DISPATCH / f"{stem}.png") for stem in (
        "02-sticker", "03-sticker-formed", "05-ticket", "06-ticket-formed", "08-food", "09-food-formed",
    )}
    for row in vision.read_rows(board):
        icon = vision.crop_reward(board, row.top)
        yield {"top": row.top, **{k: round(vision.reward_similarity(icon, img), 4) for k, img in teams.items()}}


def compare_conditions():
    """同一组编队状态内逐对比较。四星、战士和木属性的类别来自原图人工核实。"""
    evidence = (
        (CLAIMS, "91-work-team", "four"), (CLAIMS, "93-work-team", "fighter"),
        (DISPATCH, "02-sticker", "fighter"), (DISPATCH, "03-sticker-formed", "fighter"),
        (DISPATCH, "05-ticket", "four"), (DISPATCH, "06-ticket-formed", "four"),
        (DISPATCH, "08-food", "four"), (DISPATCH, "09-food-formed", "four"),
        (DISPATCH, "21-ticket-two", "wood"), (DISPATCH, "22-ticket-wood-formed", "wood"),
    )
    previous = []
    for folder, stem, expected in evidence:
        image = read(folder / f"{stem}.png")
        team = vision.read_team(image)
        patch = vision.condition_patch(image)
        assert team and patch is not None and vision.condition_key(image) == expected
        gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        for name, other, formed, ref in previous:
            if formed == team.formed:
                yield {"image": stem, "ref": name, "same": expected == other, "formed": formed,
                       "std": round(float(gray.std()), 4), "changes": int(np.count_nonzero(patch != ref)),
                       "similarity": round(vision.condition_similarity(ref, patch), 6)}
        previous.append((stem, expected, team.formed, patch))


def panel_alignment():
    """记录入场和停稳两种情况下的分隔栏偏移、图标匹配及点击资格。"""
    paths = [*samples(), *sorted(LIVE.glob("*-Dispatch*.png")), ROUTINES / "28-work-preview.png"]
    for path in paths:
        image = read(path)
        if not vision._valid(image) or vision._score(image[35:125, 5:75], "work_dispatch/dim_title") < 0.92:
            continue
        bars = [vision.bar_offset(image, y) for y in (550, 868, 997)]
        if not all(score >= 0.98 for _, score in bars):
            continue
        team = vision.read_team(image)
        yield {"image": path.relative_to(EVIDENCE).as_posix(),
               "offsets": [d for d, _ in bars], "min_score": round(min(s for _, s in bars), 6),
               "condition": vision.condition_key(image),
               "scores": {k: round(v, 6) for k, v in vision.condition_scores(image).items()},
               "accepted": team is not None, "formed": team.formed if team else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--alignment", action="store_true", help="量取编队面板三条分隔栏的偏移")
    parser.add_argument("--write", action="store_true", help="按原始证据图重建图标")
    parser.add_argument("--conditions", action="store_true", help="比较同状态加成条件区域的差异")
    parser.add_argument("--compare", action="store_true", help="只输出 01 与 6 张编队详情交叉比对")
    parser.add_argument("images", nargs="*", type=Path)
    args = parser.parse_args()
    verify_icons(args.write)
    if args.alignment:
        for row in panel_alignment():
            print(json.dumps(row, ensure_ascii=False))
        return
    if args.conditions:
        for row in compare_conditions():
            print(json.dumps(row))
        return
    if args.compare:
        for row in compare_rewards():
            print(json.dumps(row))
        return
    for path in args.images or samples():
        print(json.dumps({"image": path.stem, **measure(read(path))}, ensure_ascii=False))


if __name__ == "__main__":
    main()

"""打工选人页量取。python -m tools.measure.work_picker [--write] [--report 输出.json]

只读本地实拍。--write 只从指定实拍重取无文字图标，不含伙伴头像或角色名称。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from tools.measure.work_dispatch import TEMPLATES, read, vision
from tools.paths import EVIDENCE
from utils.paths import RESOURCE_BASE

ROOT = EVIDENCE / "work-picker-20261229"
STABILITY = EVIDENCE / "work-picker-stable-20270101"
MEMBER = EVIDENCE / "work-member-20270101"
MEMBER_CASES = (
    ("2027.01.01-15.54.54.518_DispatchPickRead.png", "water"),
    ("2027.01.01-15.55.48.490_DispatchPickRead.png", "four"),
)
# 徽章中心 (37,151,264,377,491,604) × 782。用白色轮廓消除不同属性底色。
ICONS = {
    "guard": (17, (282, 930, 32, 34)),
    "fire": (23, (282, 930, 32, 34)),
    "healer": (29, (282, 930, 32, 34)),
    "role_fighter": (1, (24, 769, 27, 27)),
    "role_guard": (1, (138, 769, 27, 27)),
    "role_disrupt": (1, (364, 769, 27, 27)),
    "role_support": (1, (478, 769, 27, 27)),
    "role_healer": (30, (24, 769, 27, 27)),
}


def frame(index: int) -> np.ndarray:
    path, = ROOT.glob(f"{index:02d}-*.png")
    return read(path)


def shifted_cards(image, dy):
    """只移动候选卡区。原图为超时帧，规划时的位置没有留图，位移仅供构造回归用例。"""
    result = image.copy()
    result[758:1163] = 0
    start, end = max(758, 758 + dy), min(1163, 1163 + dy)
    result[start:end] = image[start-dy:end-dy]
    return result


def measure_member():
    """将两台实拍保留为最终位置，逐个复核每张可见 M/L 卡在合成位移后的点击授权。"""
    from work.offers import Requirement
    from work.picker import ADD, READ, Picker
    from work.picker_vision import available, picker_page, picker_slots

    reports = []
    for name, kind in MEMBER_CASES:
        image = read(MEMBER / name)
        current = available(image)
        if not picker_page(image) or picker_slots(image) != () or len(current) != 6:
            raise ValueError(f"不是完整的空队选人页 {name}")
        cases = []
        for dy in (0, 2, 3, 13, 26):
            prior = shifted_cards(image, dy)
            for before, after in zip(available(prior), current, strict=True):
                if not after.member.worker:
                    continue
                if before.y - after.y != dy or not before.same(after):
                    raise ValueError(f"合成位移改变了卡面 {name} {dy}")
                picker = Picker(Requirement(kind, 4), (), lambda _: None, whole_shift=True,
                                moves=1, pending=(before,))
                if (picker.check(READ, prior, 0) or not picker.check(READ, prior, .1)
                        or picker.route != ADD):
                    raise ValueError(f"未生成选人计划 {name} {dy}")
                clicks = [picker.check(ADD, image, t) for t in (.2, .3, .4)]
                cases.append(dict(dy=dy, x=after.x, initial_y=before.y, final_y=after.y,
                                  target=after.click, clicks=clicks))
        reports.append(dict(frame=name, need=kind, workers=sum(c.member.worker for c in current),
                            synthetic_previous_positions=cases))
    return reports


def measure_stability():
    """用两次预览的原帧复核六列候选区域。卡片上移时，标题和空槽仍保持不变。"""
    from work.picker import FIRST_BADGE_Y
    from work.picker_vision import available, picker_page

    pipeline = RESOURCE_BASE / "pipeline/daily/work_picker.json"
    wait = json.loads(pipeline.read_text(encoding="utf-8"))["DispatchPickOpen"]["post_wait_freezes"]
    x, y, w, h = wait["target"]
    opened = {}
    for folder in (ROOT / "76-work-half-frames", EVIDENCE / "optimization-20261231/17-shift-frames"):
        for path in sorted(folder.glob("*-DispatchPickOpen.png")):
            step = int(path.name.split("-")[0]) + 1
            first = folder / f"{step:03}-DispatchPickRead.png"
            if first.is_file():
                opened[first.relative_to(EVIDENCE).as_posix()] = [c.y for c in available(read(first))]
    if not opened or any(FIRST_BADGE_Y not in ys for ys in opened.values()):
        raise ValueError("开窗后首排卡位与实拍标定不符")
    samples = []
    for path in sorted(STABILITY.glob("*.png")):
        image = read(path)
        cards = available(image)
        if not picker_page(image) or len(cards) != 6:
            raise ValueError(f"未读到完整六列 {path.name}")
        area = image[y:y+h, x:x+w]
        samples.append((path.name, cards[0].y, area))
    if len({row for _, row, _ in samples}) < 2:
        raise ValueError("缺少两次翻排在不同位置停止的实拍")
    pairs = []
    for i, (name, top, area) in enumerate(samples):
        for other, row, target in samples[i+1:]:
            score = float(cv2.matchTemplate(area, target, wait["method"])[0, 0])
            if (score >= wait["threshold"]) != (top == row):
                raise ValueError(f"静止判据与卡位不一致 {name} {other} {score}")
            pairs.append({"frames": [name, other], "badge_y": [top, row], "score": round(score, 6)})
    return {"wait": wait, "opened": opened, "pairs": pairs}


def verify_icons(write=False):
    for name, (index, (x, y, w, h)) in ICONS.items():
        crop = frame(index)[y:y+h, x:x+w]
        target = TEMPLATES / f"{name}.png"
        if write:
            cv2.imencode(".png", crop)[1].tofile(target)
        if not np.array_equal(crop, read(target)):
            raise ValueError(f"{name} 与实拍不符")


def measure(image):
    from work import picker_vision as pv
    from work.readouts import condition_color, progress

    identity = pv.picker_page(image)
    offset = pv.OFFSET if identity else 0
    result = {
        "picker": bool(identity),
        "bars": [vision.bar_offset(image, y) for y in (235, 553)],
        "purple": int(np.count_nonzero((image[669:678, :, 0] > 170) & (image[669:678, :, 1] < 70))),
        "cancel_white": vision._count(image[1188:1234, 191:344], vision.WHITE),
        "confirm_gold": vision._count(image[1188:1234, 376:529], vision.GOLD),
    }
    if not identity and not vision.read_team(image, preview=False):
        return result
    result.update(kind=vision.condition_key(image, offset), progress=progress(image, offset),
                  green=condition_color(image, offset), seat_areas=[
                      vision.bonus_areas(image, extra=b, offset=offset) for b in (False, True)])
    if not identity:
        return result
    cards = []
    for center in pv.COLUMNS:
        c = pv.read_card(image, center)
        if c is None:
            continue
        (score, _, x, y), (second, *_), *_ = pv.badge_scores(image, center)
        badge = image[y-12:y+12, x-10:x+11]
        bars = [vision.bonus_area(image, x-3, y+169, extra=b) for b in (False, True)]

        def rgb(sample):
            return np.median(sample.reshape(-1, 3), axis=0)[::-1].astype(int).tolist()

        cards.append({
            "center": (x, y), "badge": c.member.role, "score": round(score, 4),
            "margin": round(score - second, 4), "element": c.member.element,
            "background": rgb(badge[np.ptp(badge, axis=2) > 92]),
            "tint": rgb(image[y+185:y+192, x+81:x+86]), "rarity": c.member.rarity,
            "yellow_green": bars, "click": c.click,
        })
    result["cards"] = cards
    return result


def healer_route():
    """离线选人回放。首排即可选人，也保留旧流程下翻后再回顶的实拍分支。"""
    from work.offers import Requirement
    from work.picker import ADD, CONFIRM, MORE, READ, TOP, Picker

    logs, steps = [], []
    picker = Picker(Requirement("healer", 5), (), logs.append)
    down = {30: 31, 31: 35, 35: 36, 36: 36}
    index = 30
    for turn in range(20):
        image = frame(index)
        if picker.settling and picker.check(READ, image, turn):
            raise ValueError("滑动后第一帧不应直接选人")
        if not picker.check(READ, image, turn):
            raise ValueError(f"选人第 {index} 帧未匹配")
        step = picker.route
        box = picker.check(step, image, turn)
        if not box:
            raise ValueError(f"选人动作复核失败 {index} {step}")
        steps.append({"frame": index, "action": step, "box": box})
        if step == CONFIRM:
            detail = frame(43)
            info = vision.read_team(detail)
            if not picker.matches_detail(detail) or not info or not info.eligible or info.matched != 5:
                raise ValueError("治疗队回执无效")
            return {"evidence": "offline picker frames, no dispatch", "steps": steps,
                    "moves": picker.moves, "members": [c.member.rarity for c in picker.selected],
                    "yellow": info.base, "green": info.green, "detail": 43, "log": logs}
        if step == ADD and index in (30, 37, 38, 39, 40, 41):
            index = 38 + len(picker.selected)
        elif step == MORE and index in down:
            index = down[index]
        elif step == TOP and index in down:
            index = 37
        else:
            raise ValueError(f"缺少下一帧 {index} {step}")
    raise ValueError("治疗队选人未在预期操作数内完成")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--stability", type=Path, help="保存编辑页静止区域与翻排差异复测")
    parser.add_argument("--member", type=Path, help="在选人超时原图上复测点击前回弹")
    parser.add_argument("--healer", type=Path, help="保存治疗 5 人选人到绿字的回放结果")
    args = parser.parse_args()
    if args.member:
        args.member.write_text(json.dumps(measure_member(), indent=2) + "\n", encoding="utf-8")
        if not (args.write or args.stability or args.healer or args.report):
            return
    verify_icons(args.write)
    print(f"复核 {len(ICONS)} 个图标")
    if args.stability:
        args.stability.write_text(json.dumps(measure_stability(), indent=2) + "\n", encoding="utf-8")
    if args.healer:
        result = healer_route()
        args.healer.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"治疗队滑动 {result['moves']} 次，绿字 {result['green']}")
    if args.report:
        result = {p.name: measure(read(p)) for p in sorted(ROOT.glob("??-*.png"))}
        args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

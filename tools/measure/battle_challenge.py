"""核对挑战入口、分类、关卡和双费用出击键。默认只读，传 --write 才更新模板。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


from tools.paths import EVIDENCE, ROOT

DISCOVERY = EVIDENCE / "discovery-20261226"
TRIAL = EVIDENCE / "assistant-20261226"
DISPATCH = EVIDENCE / "dispatch-20261226"
DAILY = EVIDENCE / "daily-20261227"
REFRESH = EVIDENCE / "refresh-20261227"
BASE = ROOT / "assets/resource/base"
FOLDER = BASE / "image/battle"

# 不取挑战标题、余额、角色图或底部“推荐”开关。
CROPS = {
    "challenge_schedule": ("20-challenges", (278, 1197, 38, 32)),
    "workshop_card": ("20-challenges", (231, 539, 30, 34)),
    "gym_card": ("20-challenges", (231, 762, 34, 34)),
    "material_arrow": ("21-workshop", (4, 45, 71, 72)),
    "workshop_balance": ("21-workshop", (409, 84, 40, 40)),
    "gym_balance": ("24-gym", (409, 84, 40, 40)),
    "material_lock": ("21-workshop", (241, 191, 29, 35)),
    "material_stars": ("22-workshop-list", (521, 364, 89, 32)),
    "material_one": ("22-workshop-list", (461, 459, 28, 23)),
    "material_twenty": ("22-workshop-list", (522, 459, 84, 23)),
    "material_start_twenty": ("25-workshop-prepare", (475, 1190, 51, 20)),
    "material_start_one": ("25-workshop-prepare", (499, 1212, 24, 19)),
    "material_one_red": ("86-gym-state", (461, 371, 28, 23)),
    "material_twenty_red": ("81-workshop-view", (522, 459, 84, 23)),
    "material_start_one_red": ("87-gym-prepare-low", (499, 1212, 24, 19)),
    "material_start_twenty_red": ("82-workshop-low-view", (475, 1190, 51, 20)),
    "refill_flag": ("83-workshop-sweep-preview", (147, 282, 54, 68)),
    "refill_before": ("83-workshop-sweep-preview", (377, 607, 37, 43)),
    "refill_after": ("83-workshop-sweep-preview", (377, 697, 37, 43)),
    "refill_arrow": ("83-workshop-sweep-preview", (336, 656, 48, 38)),
    "workshop_start_ticket": ("25-workshop-prepare", (475, 1212, 23, 19)),
    "gym_start_ticket": ("30-gym-prepare", (475, 1212, 23, 19)),
    "trial_card": ("36-challenge", (430, 870, 168, 166)),
    "trial_mountain": ("37-trials", (96, 182, 56, 56)),
    "trial_forest": ("15-trial", (96, 445, 56, 56)),
    "trial_fire": ("44-trial-regions", (96, 270, 56, 56)),
    "trial_water": ("44-trial-regions", (96, 357, 56, 56)),
    "trial_flame": ("45-trial-fire", (150, 230, 82, 80)),
    "trial_wave": ("49-trial-water", (150, 230, 82, 80)),
    "trial_unlocked": ("37-trials", (577, 189, 41, 44)),
    "trial_fist": ("38-trial-levels", (150, 230, 82, 80)),
    "trial_leaf": ("16-forest", (150, 230, 82, 80)),
    "trial_cost": ("38-trial-levels", (485, 306, 91, 26)),
    # 数值单独取全宽，前导数字也参与匹配，不能只看末位的 0。
    "trial_cost_zero": ("38-trial-levels", (513, 308, 61, 22)),
    "trial_stars": ("38-trial-levels", (490, 211, 89, 32)),
    "trial_start_zero": ("39-trial-prep", (380, 1201, 50, 20)),
    "trial_conditions": ("39-trial-prep", (91, 498, 35, 109)),
    # 多队塔也有 0 体力、五人和橙色星级。取页头下侧景物及切队箭头尖端，不取文字。
    "trial_cliff": ("39-trial-prep", (0, 128, 85, 36)),
    "tower_column": ("72-tower", (70, 742, 53, 141)),
    "tower_building": ("85-tower-ready", (274, 128, 157, 36)),
    "tower_next": ("85-tower-ready", (702, 1004, 18, 46)),
    "tower_previous": ("86-tower-team-two", (0, 1004, 15, 46)),
    "trial_empty_slots": ("17-forest-ready", (451, 1009, 149, 49)),
    # 居中的白色再战键，单独复核左右端，排除次关/再战并列的双按钮。
    "trial_again_left": ("71-trial-finish", (282, 1186, 28, 50)),
    "trial_again_right": ("71-trial-finish", (410, 1186, 28, 50)),
}

# 折叠行和展开行标题的左上角 y。每个已展开分类必须有独立实拍。
ROWS = {
    "toy": ("52-workshop-sunday", 179, "53-toy-open", 179),
    "jelly": ("21-workshop", 267, "22-workshop-list", 267),
    "fight": ("24-gym", 179, "25-gym-list", 179),
    "judo": ("24-gym", 267, "32-judo", 267),
    "spin": ("24-gym", 354, "33-spin", 354),
    "cardio": ("24-gym", 442, "34-cardio", 442),
    "yoga": ("24-gym", 530, "35-yoga", 530),
}


def read_frame(source: str) -> np.ndarray:
    path = next((folder / f"{source}.png" for folder in (DISCOVERY, TRIAL, DISPATCH, DAILY, REFRESH)
                 if (folder / f"{source}.png").is_file()), None)
    if path is None:
        raise FileNotFoundError(f"未找到量取帧：{source}.png")
    with Image.open(path) as frame:
        if frame.size != (720, 1280) or frame.format != "PNG":
            raise ValueError(f"需使用 720×1280 PNG：{path}")
        return np.asarray(frame.convert("RGB"))


def template_path(name):
    folder = ROOT / "tests/fixtures/battle/image/battle" if name == "trial_stars" else FOLDER
    return folder / f"{name}.png"


def templates():
    for name, (source, (x, y, w, h)) in CROPS.items():
        yield name, read_frame(source)[y:y+h, x:x+w]
    # 保留中央出击键的左上角和零体力价签，点击框中心落在原始实测触点。
    button = read_frame("39-trial-prep")[1184:1242, 270:438]
    mask = np.full_like(button, [0, 255, 0])
    mask[3:25, 13:36] = button[3:25, 13:36]
    mask[17:37, 110:160] = button[17:37, 110:160]
    yield "trial_start", mask
    for name, (closed, y1, opened, y2) in ROWS.items():
        for state, source, y, h in (("folded", closed, y1, 64), ("stage", opened, y2, 223)):
            # 同一模板绑定材料图标、三角方向及紧邻的第一张关卡卡片。
            # 费用会在库存不足时变红。大图只定位星级与图标，数字由同一卡片上的独立模板确认。
            actual = read_frame(source)[y:y+h, 93:629]
            masked = np.full_like(actual, [0, 255, 0])
            if state == "folded":
                # 原亮态图标单独用相关系数匹配，亮暗同款都定位，相关系数不用于判断开放。
                yield f"material_{name}_icon", actual[6:57, 6:56].copy()
            masked[6:57, 6:56] = actual[6:57, 6:56]
            masked[17:47, 488:522] = actual[17:47, 488:522]
            if state == "stage":
                # 仅用标题判断开放。关卡卡片不全时要在这一类等待，不能跳去其他分类。
                yield f"material_{name}_opened", masked[:64].copy()
                masked[97:129, 428:517] = actual[97:129, 428:517]
                masked[190:217, 320:360] = actual[190:217, 320:360]
                masked[190:217, 425:458] = actual[190:217, 425:458]
            yield f"material_{name}_{state}", masked


def trial_examples(tower=False):
    """同屏核对四区、锁行及秘境反例，记录原生识别与每个队员槽实际像素数。"""
    from tools.probe_pipeline import probe

    paths = [
        TRIAL / "37-trials.png", DISPATCH / "15-trial.png", REFRESH / "44-trial-regions.png",
        TRIAL / "38-trial-levels.png", REFRESH / "45-trial-fire.png", REFRESH / "49-trial-water.png",
        DISPATCH / "16-forest.png", TRIAL / "39-trial-prep.png", REFRESH / "46-trial-fire-prep.png",
        REFRESH / "50-trial-water-prep.png", DISPATCH / "17-forest-ready.png",
        EVIDENCE / "challenge-20261227/40-forest-93-ready.png",
        EVIDENCE / "explore-20261227/27-expedition-final-frames/009-ExpeditionReady.png",
        REFRESH / "72-tower.png", REFRESH / "79-tower-close-help.png", REFRESH / "84-tower-upper.png",
        REFRESH / "85-tower-ready.png", REFRESH / "86-tower-team-two.png",
    ]
    if tower:
        stages = EVIDENCE / "tower-20261227"
        paths = paths[-5:] + [stages / name for name in (
            "03-one-team1.png", "04-one-team2.png", "05-one-return.png", "11-one-result.png",
            "12-two-prep.png", "13-pair-review-frames/003-TowerCheckSecond.png",
            "14-two-floors-frames/007-TowerThreeStars.png", "14-two-floors-frames/014-TowerThreeStars.png",
        )]
    nodes = json.loads((BASE / "pipeline/battle/trial.json").read_text(encoding="utf-8"))
    labels = ["BattleTrial" + name for name in (
        "MountainOpen", "FireOpen", "WaterOpen", "ForestOpen", "Fist", "Flame", "Wave", "Leaf",
        "Levels", "Cliff", "Zero", "PreviewZero", "Page", "ClimbStart")]
    labels += ["BattleTowerList", "BattleTowerPrepare", "BattlePrepare", "BattleStandardPrepare"]
    if tower:
        labels = ["BattleTowerList", "BattleTowerPrepare", "BattleTowerNextTip", "BattleTowerPreviousTip",
                  "TowerFull", "TowerCheckFirst", "TowerCheckSecond", "TowerReady", "TowerThreeStars",
                  "BattleNextReady", "BattleRepeatReady"]
    by_path = {path.as_posix(): [] for path in paths}
    for row in probe(labels, paths):
        if row["hit"]:
            by_path[row["image"]].append(row["node"])
    for path in paths:
        with Image.open(path) as im:
            rgb = np.asarray(im.convert("RGB"))
        counts = [slot_count(rgb, nodes[f"BattleTrialSlot{i}"]["recognition"]["param"]) for i in range(1, 6)]
        sides = [slot_count(rgb, nodes["BattleTrialSide" + key]["recognition"]["param"])
                 for key in ("Left", "Right")]
        ref = read_frame("39-trial-prep")[128:164, :85]
        score = float(cv2.matchTemplate(rgb[125:168, :94], ref, cv2.TM_SQDIFF_NORMED).min())
        yield {"image": path.relative_to(EVIDENCE).as_posix(), "slots": counts, "sides": sides,
               "cliff": round(1 - score, 5), "hits": by_path[path.as_posix()]}


def slot_count(rgb, param):
    x, y, w, h = param["roi"]
    crop = rgb[y:y+h, x:x+w]
    masks = [cv2.inRange(crop, tuple(low), tuple(high))
             for low, high in zip(param["lower"], param["upper"], strict=True)]
    return cv2.countNonZero(np.maximum.reduce(masks))


# 取自折叠行和展开后下移的标题。图标在 x=99 附近，最下行展开移位后为 y=696。
# 独立对照先按图标寻找同一行的锁。生产 Pipeline 从全部锁反查图标，二者应一致。
ICON_ROI = (87, 161, 76, 623)
LOCK_OFFSET = (91, 0, 100, 0)


def material_locks(rgb, images):
    """列出每个候选图标在本帧的最佳定位及该行的锁分数，包含不匹配的对照。"""
    x, y, w, h = ICON_ROI
    dx, dy, dw, dh = LOCK_OFFSET
    result = {}
    for name in ROWS:
        icon = images[f"material_{name}_icon"]
        scores = cv2.matchTemplate(rgb[y:y+h, x:x+w], icon, cv2.TM_CCOEFF_NORMED)
        _, score, _, (ix, iy) = cv2.minMaxLoc(scores)
        ix, iy = ix+x, iy+y
        rx, ry = ix+dx, iy+dy
        region = rgb[ry:ry+icon.shape[0]+dh, rx:rx+icon.shape[1]+dw]
        lock = cv2.matchTemplate(region, images["material_lock"], cv2.TM_SQDIFF_NORMED)
        distance, _, (lx, ly), _ = cv2.minMaxLoc(lock)
        result[name] = {"xy": [ix, iy], "icon": round(score, 6), "lock_xy": [lx+rx, ly+ry],
                        "lock": round(1-distance, 6)}
    return result


def lock_windows(rows, rgb, images):
    """从实拍标记的图标与锁标测量相对偏移，并复核 Pipeline 实际搜索窗口。"""
    nodes = json.loads((BASE / "pipeline/battle/challenge.json").read_text(encoding="utf-8"))
    lock = nodes["BattleMaterialPadlock"]["recognition"]["param"]
    x, y, w, h = lock["roi"]
    lh, lw = images["material_lock"].shape[:2]
    results = {}
    for name, score in rows.items():
        stem = ("BattleWorkshop" if name in ("toy", "jelly") else "BattleGym") + name.title()
        _, source, icon = nodes[stem + "Locked"]["recognition"]["param"]["all_of"]
        param = icon["recognition"]["param"]
        if param["roi"] != source or source != "BattleMaterialPadlock":
            raise ValueError(f"{stem} 未按同帧锁标定位")
        if score["icon"] < param["threshold"] or score["lock"] < lock["threshold"]:
            continue
        lx, ly = score["lock_xy"]
        ix, iy = score["xy"]
        dx, dy, dw, dh = param["roi_offset"]
        left, top, width, height = lx + dx, ly + dy, lw + dw, lh + dh
        tpl = images[f"material_{name}_icon"]
        if not (x <= lx <= x+w-lw and y <= ly <= y+h-lh and
                0 <= left <= ix <= left+width-tpl.shape[1] and 0 <= top <= iy <= top+height-tpl.shape[0]):
            raise ValueError(f"{stem} 实拍图标或锁标落在搜索窗口外")
        window = rgb[top:top+height, left:left+width]
        _, peak, _, pos = cv2.minMaxLoc(cv2.matchTemplate(window, tpl, cv2.TM_CCOEFF_NORMED))
        if peak < param["threshold"] or (left+pos[0], top+pos[1]) != (ix, iy):
            raise ValueError(f"{stem} 从锁标回查时图标位置不符")
        results[name] = {"delta": [ix-lx, iy-ly], "roi": [left, top, width, height],
                         "icon": round(peak, 6)}
    return results


def lock_languages(images):
    """以 12 月 28 日相同开放状态的五语实拍，核对每个独立指定项和同页反例。"""
    from tools.probe_pipeline import probe

    directory = EVIDENCE / "routines-20261228/53-languages"
    languages = ("cn", "tw", "en", "ja", "ko")
    available = {"workshop": "BattleWorkshopToy", "gym": "BattleGymFight"}
    unavailable = {"workshop": ["BattleWorkshopJellyLocked"],
                   "gym": ["BattleGym" + s + "Locked" for s in ("Judo", "Spin", "Cardio", "Yoga")]}
    stems = ["Battle" + ("Workshop" if key in ("toy", "jelly") else "Gym") + key.title() for key in ROWS]
    labels = [stem + suffix for stem in stems for suffix in ("", "Locked")] + ["BattleMaterialUnavailable"]
    frames = {directory / f"{lang}-{group}.png": (lang, group) for lang in languages for group in available}
    hits = {path.as_posix(): [] for path in frames}
    for result in probe(labels, list(frames)):
        if result["hit"]:
            hits[result["image"]].append(result["node"])
    for path, (language, group) in frames.items():
        with Image.open(path) as screen:
            rgb = np.asarray(screen.convert("RGB"))
            scores = material_locks(rgb, images)
            windows = lock_windows(scores, rgb, images)
        expected = sorted([available[group], *unavailable[group]])
        actual = sorted(hits[path.as_posix()])
        by_lock = sorted(("BattleWorkshop" if group == "workshop" else "BattleGym") +
                         item.title() + "Locked" for item in windows)
        if by_lock != sorted(unavailable[group]):
            raise ValueError(f"{path.name} 从锁标反查图标与预期不符")
        if actual != expected:
            raise ValueError(f"{path.name} 应识别 {expected}，实际 {actual}")
        record = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
        last = record["nodes"][-1]
        if record["status"] != "succeeded" or last["name"] != unavailable[group][0] or not last["completed"]:
            raise ValueError(f"{path.name} 实机分类分支不符")
        yield {"image": path.relative_to(EVIDENCE).as_posix(), "language": language, "checks": len(labels),
               "hits": actual, "live_branch": last["name"], "rows": scores, "lock_windows": windows}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="按实拍截图重新裁切")
    parser.add_argument("--lock-languages", action="store_true", help="用原生框架复核五语素材分类锁标")
    parser.add_argument("--locks", action="store_true", help="输出同一行的分类图标与锁标匹配分数")
    parser.add_argument("--tower", action="store_true", help="双队满员和塔内三星结算实拍")
    parser.add_argument("--trial", action="store_true", help="四个试炼区、锁行和秘境的离线对照")
    parser.add_argument("images", type=Path, nargs="*", help="按 Pipeline 的 ROI 复测匹配分数")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    images = dict(templates())
    for name, pixels in images.items():
        path = template_path(name)
        if args.write:
            Image.fromarray(pixels).save(path)
        with Image.open(path) as template:
            if not np.array_equal(pixels, np.asarray(template.convert("RGB"))):
                raise ValueError(f"模板与证据图不符：{path}")

    if args.lock_languages:
        for row in lock_languages(images):
            print(json.dumps(row, ensure_ascii=False))
        return
    if args.trial or args.tower:
        for row in trial_examples(tower=args.tower):
            print(json.dumps(row, ensure_ascii=False))
        return
    # 跨图对照使用 1 - TM_SQDIFF_NORMED。最终是否命中以原生回放为准。
    nodes = {}
    for filename in ("challenge.json", "trial.json", "shortage.json", "tower.json"):
        nodes.update(json.loads((BASE / "pipeline/battle" / filename).read_text(encoding="utf-8")))
    for path in args.images or sorted(DISCOVERY.glob("*.png")):
        with Image.open(path) as frame:
            if frame.size != (720, 1280):
                raise ValueError(path)
            rgb = np.asarray(frame.convert("RGB"))
        if args.locks:
            rows = material_locks(rgb, images)
            print(json.dumps({"image": path.resolve().relative_to(EVIDENCE).as_posix() if path.resolve().is_relative_to(EVIDENCE)
                             else path.name, "rows": rows, "lock_windows": lock_windows(rows, rgb, images)},
                             ensure_ascii=False))
            continue
        scores = {}
        for name, node in nodes.items():
            reco = node.get("recognition", {})
            if reco.get("type") == "ColorMatch" and name.startswith(("BattleTrialSlot", "BattleTrialSide")):
                scores[name] = slot_count(rgb, reco["param"])
                continue
            if reco.get("type") == "ColorMatch" and name.startswith(("BattleRefill", "BattleEnergyCostRed")):
                param = reco["param"]
                x, y, w, h = param["roi"]
                scores[name] = cv2.countNonZero(cv2.inRange(
                    rgb[y:y+h, x:x+w], tuple(param["lower"]), tuple(param["upper"])))
                continue
            if reco.get("type") != "TemplateMatch":
                continue
            param = reco["param"]
            template = images[Path(param["template"][0]).stem]
            if isinstance(param["roi"], str):
                # 前一步的实际识别框由原生控制器回放验证。
                continue
            x, y, w, h = param["roi"]
            mask = None
            if param.get("green_mask"):
                mask = np.any(template != [0, 255, 0], axis=2).astype(np.uint8)
            values = cv2.matchTemplate(rgb[y:y+h, x:x+w], template, cv2.TM_SQDIFF_NORMED, mask=mask)
            scores[name] = round(1.0 - float(np.nanmin(values)), 5)
        print(json.dumps({"image": path.name, **scores}, ensure_ascii=False))


if __name__ == "__main__":
    main()

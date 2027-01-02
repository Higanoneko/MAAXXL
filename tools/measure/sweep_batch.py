"""复测拖条、最大按钮、次数和各列扣减。只读本机实拍，默认不连接设备。"""
from __future__ import annotations

import argparse
import json
import sys

import cv2

from tools.paths import ROOT
sys.path.insert(0, str(ROOT / "agent"))
from battle.sweep import ENERGY_WIDTHS, energy_roi, number_roi, slider_x
from tools.measure.local import rebuild
from tools.measure.quests import read
from tools.measure.sweep import DIRECTORY, EVIDENCE as D, WORKSHOP, GYM, MATERIAL as F

R = D.parent / "routines-20261228"
S = D.parent / "story-daily-20261227"
CROPS = {
    "max": (R / "56-event-preview.png", (563, 689, 40, 40)),
    "knob_left": (R / "56-event-preview.png", (215, 698, 23, 23)),
    "knob_mid": (R / "57-normal-slider11.png", (456, 698, 23, 23)),
    "knob_right": (R / "56-event-max.png", (480, 698, 23, 23)),
    "total_power": (R / "56-event-preview.png", (437, 742, 22, 30)),
    "total_power_alt": (R / "57-gym-max.png", (435, 742, 22, 30)),
    "total_power_long": (R / "56-event-max.png", (432, 742, 22, 30)),
}


def samples():
    for n in (5, 6, 7, 9, 12, 103):
        yield next(D.glob(f"{n:02d}-*.png")), False
    for stem in ("18-normal-confirm", "54-normal-sweep-preview"):
        yield S / (stem + ".png"), False
    for path in (WORKSHOP, GYM, F / "55-toy-panel.png", S / "57-hard-sweep-preview.png"):
        yield path, True
    for path in sorted([*R.glob("5[67]-*-slider*.png"), *R.glob("5[67]-*-max.png"),
                        R / "56-event-preview.png", R / "57-normal-preview.png", R / "57-gym-preview.png"]):
        yield path, "gym" in path.name
    for key in ("020-MaterialGymInspect", "023-BatchAdjust", "026-MaterialGymConfirm"):
        yield R / "60-gym-batch-frames" / f"{key}.png", True


def single_low_confidence():
    """用实拍末位 5 复现 1/1 的宽窗漏读，保留原面板的票数、费用和控件。"""
    frame = read(D / "103-sweep-1-1-preview.png").copy()
    frame[493:535, 328:345] = read(R / "57-normal-preview.png")[493:535, 327:344]
    frame[584:626, 328:345] = read(R / "57-normal-slider11.png")[584:626, 328:345]
    return frame


def single_energy():
    """对照同一张图的宽窗与两种窄窗。低阈值仅用于记录原始分数。"""
    from tools.measure.game_languages import Probe, Tasker, LoggingLevelEnum
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    ctx = Probe()
    cases = [
        (D / "103-sweep-1-1-preview.png", 10),
        (S / "18-normal-confirm.png", 11),
        (D.parent / "session-store-20261227/32-event-auto/037-EventFarmConfirm.png", 17),
        (S / "54-normal-sweep-preview.png", 19),
        (None, 15),
    ]
    for path, before in cases:
        frame = read(path) if path else single_low_confidence()
        for name, amount in (("SweepEnergyBalance", before), ("SweepEnergyAfter", before - 10)):
            params = ctx.resource.get_node_data(name)["recognition"]["param"]
            area = params["roi"]
            row = {"image": path.name if path else "synthetic-15", "node": name, "expected": amount}
            for roi in [area, *(energy_roi(frame, area, width=w) for w in ENERGY_WIDTHS)]:
                if not roi:
                    raise ValueError(f"体力数字被截断 {row}")
                x, y, w, h = roi
                result = ctx.node(name, frame[y:y+h, x:x+w], roi=[0, 0, w, h], threshold=.1, expected=[".+"])
                hit, = result.filtered_results
                row[w] = [hit.text, round(hit.score, 6)]
                if w in ENERGY_WIDTHS and (hit.text != str(amount) or hit.score < params["threshold"]):
                    raise ValueError(f"单场体力复读异常 {row}")
            yield row


def receipts():
    """首行会滚出可视区域，固定的合计框上方则始终有两像素宽分隔线。"""
    from tools.measure.local import measure
    from tools.measure.sweep import PIPELINE
    nodes = json.loads(PIPELINE.read_text(encoding="utf-8"))
    names = ["SweepResultFlag", "SweepFirstBox", "SweepResultDivider", "SweepTotalBox",
             "SweepResultEdge", "SweepFinishFill"]
    for path in [D / "10-event-reward.png", R / "60-gym-batch-frames/027-MaterialSweepComplete.png",
                 R / "60-gym-batch.png", R / "57-gym-cancel.png", WORKSHOP, GYM]:
        yield {"image": path.relative_to(ROOT).as_posix(),
               "measurements": measure(read(path), {k: nodes[k] for k in names})}


def icon(frame, prefix, area):
    x, y, w, h = area
    matches = []
    for name in CROPS:
        if name.startswith(prefix):
            template = read(DIRECTORY / f"{name}.png")
            scores = cv2.matchTemplate(frame[y:y+h, x:x+w], template, cv2.TM_SQDIFF_NORMED)
            value, _, (px, py), _ = cv2.minMaxLoc(scores)
            matches.append((round(1-value, 6), x+px+template.shape[1]//2, y+py+template.shape[0]//2))
    return max(matches)


def language_runs():
    """五语同款客户端模型实测。由正式选量路径到达 BatchReady 后只允许取消。"""
    from tools.capture.sweep import checked_frames, dry_patch
    from tools.measure.local import measure
    from tools.measure.sweep import PIPELINE
    nodes = json.loads(PIPELINE.read_text(encoding="utf8"))
    if json.loads((R / "64-verify-sweep-patch.json").read_text(encoding="utf8")) != dry_patch():
        raise ValueError("实测覆盖与不提交补丁不符")
    reference_address = json.loads((R / "66-cn-max.json").read_text(encoding="utf8"))["address"]
    for code in ("cn", "tw", "en", "ja", "ko"):
        name = f"66-{code}-max"
        if json.loads((R / f"{name}.patch.json").read_text(encoding="utf8")) != dry_patch():
            raise ValueError(f"{code} 采样补丁不同")
        report = json.loads((R / f"{name}.json").read_text(encoding="utf8"))
        paths = checked_frames(report, R / (name + "-frames"), reference_address)
        edges = measure(read(paths["EventFarmSweepOpen"]),
                        {k: nodes[k] for k in ("SweepLeft", "SweepRight", "SweepFill")})
        if any(value < nodes[k]["recognition"]["param"].get("threshold", 0)
               or value < nodes[k]["recognition"]["param"].get("count", 0) for k, value in edges.items()):
            raise ValueError(f"{code} 速通入口颜色或边框不符")
        yield code, paths, edges


def measurements(native=False, *, languages=False):
    if native:
        from tools.device import _run_reco, load_bundle, DEFAULT_RESOURCE
        from tools.measure.startup import bind
        from tools.probe_pipeline import Tasker, LoggingLevelEnum
        Tasker.set_stdout_level(LoggingLevelEnum.Off)
        resource = load_bundle(DEFAULT_RESOURCE)
        controller, tasker = bind(resource, [read(GYM)])
    evidence = {path: (code, edges) for code, paths, edges in language_runs()
                for key, path in paths.items() if key != "EventFarmSweepOpen"} if languages else {}
    for path, material in (((p, False) for p in evidence) if languages else samples()):
        frame = read(path)
        row = dict(image=path.relative_to(ROOT).as_posix(), columns=3 if material else 2,
                   knob=icon(frame, "knob", (204, 684, 310, 48)),
                   max=icon(frame, "max", (554, 680, 58, 58)),
                   power=icon(frame, "total_power", (397, 735, 75, 44)))
        if native:
            controller.frame = frame
            fields = ([f"Material{col}{suffix}" for col in ("Energy", "Pass", "Entry")
                       for suffix in ("Before", "After")] if material else
                      ["SweepEnergyBalance", "SweepEnergyAfter", "SweepTicketBalance", "SweepTicketAfter"])
            areas = {"ratio": number_roi(frame, (248, 662, 307, 31)),
                     "cost": number_roi(frame, (413, 742, 98, 31))}
            areas.update({name: resource.get_node_data(name)["recognition"]["param"]["roi"] for name in fields})
            row["numbers"] = numbers = {}
            for name, roi in areas.items():
                if roi is None:
                    raise ValueError(f"{path} 未定位 {name} 数字行")
                result = _run_reco(tasker, "OCR", dict(roi=roi, only_rec=True, expected=[".+"], threshold=.1), frame)
                hits = [(v.text, round(v.score, 6)) for v in result.filtered_results]
                numbers[name] = dict(roi=roi, values=hits)
            ratio = numbers["ratio"]["values"][0][0]
            from battle.sweep import parse_panel
            row["expected_x"] = slider_x(*map(int, ratio.split("/")))
            origin = "MaterialGymInspect" if material else "EventFarmInspect"
            panel = parse_panel(origin, ratio, numbers["cost"]["values"][0][0],
                                [numbers[field]["values"][0][0] for field in fields])
            row["checked"] = bool(panel) and all(
                len(data["values"]) == 1 and data["values"][0][1] >= .9 for data in numbers.values())
            if languages:
                row["lang"], row["entry"] = evidence[path]
                expected = 1 if path.stem.endswith("BatchSelect") else (panel.maximum if panel else None)
                row["checked"] = row["checked"] and panel.count == expected and (
                    (row["max"][0] >= .97) == (panel.count < panel.maximum))
            row["dx"] = row["knob"][1] - row["expected_x"]
            if languages and (not row["checked"] or abs(row["dx"]) > 3 or row["power"][0] < .94):
                raise ValueError(f"多语言速通窗口数据不符 {row}")
        yield row


def opener_edges():
    """从打开动作和取消动作各自的命中帧验证模板。不要把动作完成后的截图当作命中帧。"""
    from tools.measure.local import measure
    from tools.measure.sweep import PIPELINE
    nodes = json.loads(PIPELINE.read_text(encoding="utf8"))
    probes = {k: nodes[k] for k in ("SweepLeft", "SweepRight", "SweepFill")}
    opened = {"EventFarmSweepOpen", "StoryNormalSweepOpen", "StoryHardSweepOpen",
              "BattleWorkshopSweepOpen", "BattleGymSweepOpen", "SweepOpen"}
    closed = {"SweepCancel", "MaterialSweepCancel", "MaterialSweepComplete", "EventFarmComplete"}
    for path in sorted(R.parent.glob("*/*-frames/*.png")):
        action = path.stem.split("-")[-1]
        if action not in opened | closed:
            continue
        frame = read(path)
        scores = measure(frame, probes)
        positive = action in opened
        qualified = {name: score >= probes[name]["recognition"]["param"][
            "count" if name == "SweepFill" else "threshold"] for name, score in scores.items()}
        if all(qualified.values()) != positive:
            raise ValueError(f"速通按钮状态异常 {path} {scores}")
        yield {"image": path.relative_to(ROOT).as_posix(), "open": positive, **scores}


def event_labels():
    """比较活动页的文字检测区域。只计完整标签命中，不用活动插图定位。"""
    from tools.measure.game_languages import Probe, Tasker, LoggingLevelEnum
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    ctx = Probe()
    old_roi = [0, 175, 720, 925]
    root = R.parent
    known = ["event-i18n-20261227", "refresh-20261227", "session-store-20261227", R.name]
    lobby = sorted(p for group in known for p in (root / group).glob("*/*-IntoEventBattlePage*.png"))
    lobby.append(R / "65-ko-max.png")
    for path in lobby:
        frame = read(path)
        name = "BattleEventGoKorean" if "-ko-" in path.as_posix() else "BattleEventGoBase"
        current = ctx.resource.get_node_data(name)["recognition"]["param"]["roi"]
        row = {"image": path.relative_to(ROOT).as_posix(), "node": name, "roi": current}
        for key, roi in (("before", old_roi), ("now", current)):
            result = ctx.node(name, frame, roi=roi)
            row[key] = [{"text": t.text, "score": round(t.score, 6), "box": list(t.box)}
                        for t in result.filtered_results]
        hits = row["now"]
        # 42 的活动货币栏还遮着主页按钮的上沿。文字已就位，必须继续等待导航按钮完整露出。
        blocked = path.relative_to(root).as_posix() == (
            "refresh-20261227/42-event-battle-2-frames/006-IntoEventBattlePage_Daily.png")
        row["home_occluded"] = blocked
        row["ready"] = ctx.hit("BattleEventLobby", frame)
        if len(hits) != 1 or row["ready"] == blocked:
            raise ValueError(f"活动关卡入口识别异常 {row}")
        yield row
    for code, _, _ in language_runs():
        folder = R / f"66-{code}-max-frames"
        for node in ("IntoLatestEvent_Daily", "EventFarmMode"):
            path, = folder.glob(f"*-{node}.png")
            matched = ctx.hit("BattleEventLobby", read(path))
            if matched:
                raise ValueError(f"活动列表或准备页误命中 {path}")
            yield {"image": path.relative_to(ROOT).as_posix(), "negative": True, "hit": matched}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true")
    parser.add_argument("--single", action="store_true", help="复测 1/1 体力读数和合成漏读样本")
    parser.add_argument("--receipts", action="store_true")
    parser.add_argument("--edges", action="store_true", help="对照打开速通前的按钮和浮层反例")
    parser.add_argument("--lobbies", action="store_true", help="比较旧、新活动入口 OCR 范围与五语反例")
    parser.add_argument("--languages", action="store_true", help="复核五种语言的确认框和最大值")
    parser.add_argument("--write", action="store_true", help="由实拍重建数字以外的局部控件")
    args = parser.parse_args()
    rebuild(R, DIRECTORY, CROPS, args.write)
    if args.single:
        rows = single_energy()
    elif args.edges:
        rows = opener_edges()
    elif args.lobbies:
        rows = event_labels()
    elif args.receipts:
        rows = receipts()
    else:
        rows = measurements(args.native or args.languages, languages=args.languages)
    for row in rows:
        print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()

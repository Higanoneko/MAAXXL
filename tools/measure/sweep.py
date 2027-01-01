"""在真实准备、速通确认、多次及结算帧上复核模板，--write 重建图标。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools.paths import EVIDENCE as EVIDENCE_DIR
from tools.measure.local import measure, rebuild
from tools.measure.quests import BASE, IMAGES, ROOT, read


EVIDENCE = EVIDENCE_DIR / "daily-20261227"
MATERIAL = EVIDENCE.parent / "refresh-20261227"
WORKSHOP = MATERIAL / "24-workshop-sweep.png"
GYM = MATERIAL / "27-gym-sweep.png"
DIRECTORY = IMAGES / "sweep"
PIPELINE = BASE / "pipeline/battle/sweep.json"
CROPS = {
    # 只取不含文字的外边框。日语「クイック戦闘」占到旧模板的内侧，见 64-ja-max。
    "open_left": ("04-event-prepare", (181, 1186, 24, 50)),
    "open_right": ("04-event-prepare", (330, 1186, 24, 50)),
    "flag": ("09-event-one", (151, 373, 41, 57)),
    "energy": ("09-event-one", (181, 494, 31, 40)),
    "energy_after": ("09-event-one", (181, 585, 31, 40)),
    "pass": ("09-event-one", (373, 498, 46, 32)),
    "pass_after": ("09-event-one", (373, 589, 46, 32)),
    "ten": ("09-event-one", (436, 741, 56, 33)),
    "minus": ("09-event-one", (166, 688, 43, 42)),
    "result_flag": ("10-event-reward", (151, 193, 41, 57)),
    "result_first": ("10-event-reward", (112, 287, 28, 60)),
    "result_sum": ("10-event-reward", (112, 775, 28, 60)),
    "result_edge": ("10-event-reward", (82, 1029, 53, 35)),
    "material_pass": (WORKSHOP, (306, 498, 45, 32)),
    "material_pass_after": (WORKSHOP, (306, 589, 45, 32)),
    "material_workshop": (WORKSHOP, (444, 495, 36, 36)),
    "material_workshop_after": (WORKSHOP, (444, 586, 36, 36)),
    "material_gym": (GYM, (444, 495, 36, 36)),
    "material_gym_after": (GYM, (444, 586, 36, 36)),
    "material_twenty": (WORKSHOP, (436, 741, 56, 33)),
}


def verify_icons(write=False):
    rebuild(EVIDENCE, DIRECTORY, CROPS, write)


def material_numbers(paths, standard=False):
    """让 MaaFW 读取两列或三列面板。输出每一格原文和分数，不连接设备。"""
    import sys
    sys.path.insert(0, str(ROOT / "agent"))
    from battle.material import FIELDS, verified_cost, verified_standard_cost
    from tools.probe_pipeline import probe

    if standard:
        labels = ["SweepOne", "SweepEnergyBalance", "SweepEnergyAfter", "SweepTicketBalance", "SweepTicketAfter"]
    else:
        labels = ["BattleMaterialBalance", "SweepOne"]
        labels += [f"Material{field}{suffix}" for field in FIELDS for suffix in ("Before", "After")]
    rows = {p.as_posix(): {} for p in paths}
    for row in probe(labels, paths, readouts=Path(__file__).with_name("data") / "sweep.json"):
        best = row["detail"].get("best")
        rows[row["image"]][row["node"]] = {
            "hit": row["hit"], "text": best["text"] if best else "",
            "score": round(float(best["score"]), 5) if best else None,
        }
    for path, row in rows.items():
        ok = all(row[label]["hit"] for label in labels)
        if standard:
            costs = ok and verified_standard_cost([row[label]["text"] for label in labels[1:]])
        else:
            values = [row[label]["text"] for label in labels[2:]]
            costs = ok and verified_cost(values) and row["BattleMaterialBalance"]["text"] == values[4]
        yield {"image": Path(path).name, "verified_numbers": costs, "observations": row}


def entry_examples():
    """用同字型的实拍数字测试余票 ROI。0、1 只是排版反例，不作为已支付的证据。"""
    from tools.device import DEFAULT_RESOURCE, _run_reco, load_bundle
    from tools.probe_pipeline import LoggingLevelEnum, Tasker
    from tools.measure.startup import bind

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    panel, direct = read(WORKSHOP), read(EVIDENCE / "55-direct-result.png")
    controller, tasker = bind(resource, [panel])
    for digit, pixels in (
        ("3", panel[496:531, 481:545]), ("2", panel[586:621, 481:545]),
        ("1", direct[500:535, 385:449]), ("0", direct[591:626, 385:449]),
    ):
        frame = panel.copy()
        frame[586:621, 481:545] = pixels
        controller.frame = frame
        chosen = resource.get_node_data("MaterialEntryAfter")["recognition"]["param"]["roi"]
        row = {"digit": digit, "source": "workshop" if digit in "32" else "synthetic"}
        for roi in ([481, 586, 64, 35], chosen):
            pair = dict(roi=roi, only_rec=True, expected=[".+"], threshold=0.1)
            result = _run_reco(tasker, "OCR", pair, frame)
            row[str(roi)] = [(r.text, round(r.score, 5)) for r in result.filtered_results]
        yield row


def exhausted_panels(panel, *, material=False):
    """只改内存副本。返回速通券 1→0 及 0→0，保留实拍中的入场券、体力和确认图标。"""
    last = panel.copy()
    if material:
        # 同款窄列的 1 和 0。目标 ROI 与 MaterialPassBefore、MaterialPassAfter 完全相同。
        one = read(EVIDENCE / "55-direct-result.png")
        last[496:531, 351:416] = one[500:535, 384:449]
        last[586:621, 351:416] = one[591:626, 384:449]
        empty = last.copy()
        empty[496:531, 351:416] = last[586:621, 351:416]
    else:
        ten = read(EVIDENCE / "103-sweep-1-1-preview.png")
        last[493:535, 420:545] = ten[493:535, 220:345]
        last[493:535, 526:545] = ten[493:535, 240:259]
        last[584:626, 420:545] = ten[584:626, 220:345]
        empty = last.copy()
        empty[493:535, 420:545] = last[584:626, 420:545]
    return last, empty


def pass_examples():
    """对比三列费用的宽窗、窄窗及左侧留白，验证以 0 结尾的多位数字不会匹配。"""
    from tools.device import DEFAULT_RESOURCE, _run_reco, load_bundle
    from tools.probe_pipeline import LoggingLevelEnum, Tasker
    from tools.measure.startup import bind

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    panel = read(WORKSHOP)
    _, tasker = bind(resource, [panel])
    last, empty = exhausted_panels(panel, material=True)
    ten = read(EVIDENCE / "103-sweep-1-1-preview.png")
    other = panel.copy()
    other[496:531, 351:416] = ten[496:531, 280:345]
    other[586:621, 351:416] = ten[587:622, 280:345]

    def check(name, frame):
        node = resource.get_node_data(name)["recognition"]
        return _run_reco(tasker, node["type"], node["param"], frame)

    def observations(detail):
        return [(r.text, round(r.score, 5)) for r in detail.all_results]

    colors = json.loads((PIPELINE.parent / "farm_count.json").read_text(encoding="utf8"))
    for label, source, frame, expected in (
        ("6474-6473", "workshop", panel, (False, False)),
        ("6474-6473", "gym", read(GYM), (False, False)),
        ("10-0", "synthetic", other, (False, True)),
        ("1-0", "synthetic", last, (False, True)),
        ("0-0", "synthetic", empty, (True, True)),
    ):
        counts = measure(frame, colors)
        for side, wanted in zip(("Before", "After"), expected, strict=True):
            wide = check("MaterialPass" + side, frame)
            narrow = check("FarmDigitZero" + side, frame)
            match = check("FarmPassZero" + side, frame)
            assert match.hit == wanted, (label, side, match.raw_detail)
            yield {"example": label, "source": source, "side": side, "wide": observations(wide),
                   "narrow": observations(narrow), "space": counts["FarmPassSpace" + side],
                   "zero": match.hit}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="用原图重建速通图标")
    parser.add_argument("--standard", action="store_true", help="核对普通主线和活动的两列速通扣减")
    parser.add_argument("--native", action="store_true", help="记录工坊、健身的三列费用和顶栏入场券 OCR")
    parser.add_argument("--passes", action="store_true", help="三列速通券为零时的识别与反例")
    parser.add_argument("--digits", action="store_true", help="比较入场券原始与现行数字窗口")
    parser.add_argument("images", nargs="*", type=Path)
    args = parser.parse_args()
    verify_icons(args.write)
    if args.passes:
        for row in pass_examples():
            print(json.dumps(row, ensure_ascii=False))
        return
    if args.digits:
        for row in entry_examples():
            print(json.dumps(row, ensure_ascii=False))
        return
    if args.standard:
        paths = args.images or [next(EVIDENCE.glob(f"{i:02d}-*.png")) for i in (5, 6, 7, 9, 12, 103)] + [
            EVIDENCE.parent / "story-daily-20261227/18-normal-confirm.png",
            EVIDENCE.parent / "story-daily-20261227/54-normal-sweep-preview.png"]
        for row in material_numbers(paths, standard=True):
            print(json.dumps(row, ensure_ascii=False))
        return
    if args.native:
        paths = args.images or [
            WORKSHOP, GYM, MATERIAL / "55-toy-panel.png", MATERIAL / "54-toy-prepare.png",
            EVIDENCE.parent / "story-daily-20261227/57-hard-sweep-preview.png",
            MATERIAL / "23-workshop.png", MATERIAL / "26-gym.png",
            EVIDENCE / "82-workshop-low-view.png", EVIDENCE / "87-gym-prepare-low.png",
        ]
        for row in material_numbers(paths):
            print(json.dumps(row, ensure_ascii=False))
        return
    nodes = json.loads(PIPELINE.read_text(encoding="utf-8"))
    for path in args.images or [*sorted(EVIDENCE.glob("*-event-*.png")), WORKSHOP, GYM]:
        print(json.dumps({"image": path.name, **measure(read(path), nodes)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

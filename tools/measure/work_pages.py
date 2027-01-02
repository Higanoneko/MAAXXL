"""比较原始投影与量化指纹。只读已存的打工实拍帧。"""

from __future__ import annotations

from itertools import combinations
import json

import numpy as np

from tools.measure.work_dispatch import EVIDENCE, read, samples, vision

REFRESH = EVIDENCE / "refresh-20261227"
OVERLAP = EVIDENCE / "work-overlap-20270102/2027.01.02-13.40.59.804_DispatchScan.png"
REFERENCE = EVIDENCE / "work-member-20270101/mumu8/default/frames/013-DispatchScan.png"
# 人工逐行核对 009/011/013/015 的标题与图标、数量。相同字母表示同款，重复行不去重。
BOARD = "aabcdefggfhij"
STARTS = (0, 0, 3, 6, 8, 8)


def scan_frames(prefix="91"):
    folder, = REFRESH.glob(f"{prefix}-*-frames")
    return sorted(folder.glob("*-DispatchScan.png"))


def metrics(a, b):
    return [v for pair in a.sample.differences(b.sample) for v in pair]


def measure():
    pages = [vision.read_rows(read(path)) for path in scan_frames()]
    observed = [(BOARD[start + i], row) for start, page in zip(STARTS, pages, strict=True)
                for i, row in enumerate(page)]
    matched, different = [], []
    for (left, a), (right, b) in combinations(observed, 2):
        assert (left == right) == a.sample.matches(b.sample), (left, right)
        (matched if left == right else different).append(metrics(a, b))
    # 另取其他实拍作分布参考。量化相同只用于对照，不能当作人工真值。
    extra = [*samples(), *scan_frames("34")]
    reference = [r for path in extra for r in vision.read_rows(read(path))]
    reference += [row for _, row in observed]
    same = [metrics(a, b) for a, b in combinations(reference, 2) if a.fingerprint == b.fingerprint]
    a, b = pages[1][4], pages[2][1]
    return {
        "columns": ["title_max", "title_l2", "count_max", "count_l2", "bgr_max", "bgr_l2"],
        "009:5_to_011:2": np.round(metrics(a, b), 3).tolist(),
        "bit_deltas": [(int(x, 16) ^ int(y, 16)).bit_count()
                       for x, y in zip(a.fingerprint.split("-"), b.fingerprint.split("-"))],
        "reference_pairs": len(same), "reference_max": np.round(np.max(same, axis=0), 3).tolist(),
        "same": len(matched), "same_max": np.round(np.max(matched, axis=0), 3).tolist(),
        "different": len(different), "nearest_different": np.round(min(different, key=sum), 3).tolist(),
    }


# 逐屏核对 28～33 的标题、数量和奖励。同字母为同一款，保留同款实例的重数。
# a 金酒铃，b 瓶装，c 橙票，d 观光券，e 型录，f 陪练，g 金币，h 营养品，i 果冻。
REFRESH_PAGES = {
    "28-work-preview": {
        "abcde": (14, 16, 30, 36, 42, 48, 54, 60), "efgf": (18,), "gfhif": (20, 26, 82, 88),
        "ifhdf": (22, 24), "defgf": (28, 62, 68, 74, 80),
    },
    "30-work-rechecked": {
        "abcde": (15, 17, 31, 37, 43, 49, 55, 61), "efgf": (19,), "fhif": (21,),
        "ifhdf": (23, 25, 103, 109), "gfhif": (27, 83, 89, 95, 101, 111), "defgf": (29, 63, 69, 75, 81),
    },
    "32-work-five": {
        "abcde": (15, 17, 29, 35, 41, 47, 53, 55, 87, 89), "efgf": (19, 57),
        "gfhif": (21, 59, 93), "ifhdf": (23, 25, 61, 63, 95, 97), "fgfhi": (27, 65),
        "bcdef": (67, 73, 79, 85), "defgf": (91,),
    },
    "33-work-topup": {"bcdfg": (15, 17), "fgfhi": (19,)},
}


def measure_refresh():
    observed = []
    frames = {}
    for folder, labels in REFRESH_PAGES.items():
        directory = EVIDENCE / "routines-20261228" / (folder + "-frames")
        for code, indices in labels.items():
            for index in indices:
                rows = vision.read_rows(read(directory / f"{index:03d}-DispatchScan.png"))
                observed.extend(zip(code, rows, strict=True))
                frames[folder[:2], index] = rows
    matched, different = [], []
    for (u, left), (v, right) in combinations(observed, 2):
        values = metrics(left, right)
        assert left.sample.matches(right.sample) == (u == v), (u, v, values)
        (matched if u == v else different).append(values)
    return {
        "rows": len(observed), "pages": len(frames),
        "columns": ["title_max", "title_l2", "count_max", "count_l2", "bgr_max", "bgr_l2"],
        "same": len(matched), "same_max": np.round(np.max(matched, axis=0), 5).tolist(),
        "different": len(different), "nearest_different": np.round(min(different, key=sum), 5).tolist(),
        "last_read_tops": [[r.top for r in frames["32", i]] for i in (95, 97)],
        "coach_33": np.round(metrics(frames["33", 15][3], frames["33", 19][0]), 5).tolist(),
    }


def measure_last_scroll(*, recovered: bool = False):
    """第 45 组最后一次复读为模拟。第 46 组直接复读实机的六帧。"""
    from work.dispatch import Dispatch

    record = "46-extended-settled" if recovered else "45-extended-after-work"
    folder = EVIDENCE / "routines-20261228" / f"{record}-frames/07-WorkAuto"
    paths = sorted(folder.glob("*-DispatchScan.png"))
    if [p.name[:3] for p in paths] != [f"{i:03d}" for i in range(8, 20 if recovered else 18, 2)]:
        raise ValueError("缺少原始单次进页的扫描帧")
    notes, visits = [], []
    # 历史录像在扫描期间没有空队帧。用只读列表路径复核末屏，不插入预览动作。
    state = Dispatch(5, notes.append, quick=True)
    replay = paths if recovered else [*paths, paths[-1]]
    for i, path in enumerate(replay):
        image = read(path)
        rows = vision.read_rows(image)
        state.trailing_partial = vision.has_trailing_partial(image, rows)
        before = state.previous_tops
        target = state.scan(rows)
        tops = state.previous_tops
        visits.append({
            "frame": path.name, "simulated_repeat": i == len(paths), "tops": tops,
            "shift": [a - b for a, b in zip(before, tops)] if len(tops) == len(before) else None,
            "partial": state.trailing_partial, "pages": len(state.pages),
            "board": len(state.board), "next": target,
        })
    return {"record": folder.parent.name, "scans": visits, "running": state.running,
            "new": state.sent, "notes": notes}


def measure_tail(attempt: int = 35):
    """35 组末屏完整行存在 1/4 双重重叠。只用截断行给出的后继指纹消歧。"""
    from work.dispatch import Dispatch

    folder = EVIDENCE / f"guild-20261229/{attempt}-work-half-frames"
    state = Dispatch(6, lambda _: None, quick=True)
    result = []
    for path in sorted(folder.glob("*-DispatchScan.png")):
        pic = read(path)
        rows = vision.read_rows(pic)
        state.trailing_partial = vision.has_trailing_partial(pic, rows)
        state.tail = vision.trailing_sample(pic, rows)
        trace = {"frame": path.name, "tops": [row.top for row in rows], "hint": state.tail is not None}
        if state.tails and state.tails[-1]:
            trace["amount_visible"] = state.tails[-1].count is not None
            trace["next_matches"] = [i for i, row in enumerate(rows) if state.tails[-1].matches(row.sample)]
        trace["next"] = state.scan(rows)
        result.append(trace)
    return {"scans": result, "rows": len(state.board), "running": state.running}


def measure_leading():
    """#8 上缘残行与同机历史 750、当前末屏完整行的数量投影对照。"""
    image = read(OVERLAP)
    rows = vision.read_rows(image)
    count = rows[0].preceding_count
    if count is None:
        raise ValueError("未读到末屏首行上方的奖励数量")
    cases = {}
    for name, page in (("reference", vision.read_rows(read(REFERENCE))), ("last", rows)):
        cases[name] = []
        for row in page:
            delta = np.abs(np.subtract(row.sample.count, count))
            cases[name].append({"top": row.top, "peak": round(float(delta.max()), 4),
                                "l2": round(float(np.linalg.norm(delta)), 4),
                                "match": vision.counts_match(row.sample.count, count)})
    return {"edges": vision.row_edges(image), **cases}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--refresh", action="store_true", help="量取换日后 14 行清单的定位偏差")
    mode.add_argument("--last-scroll", action="store_true", help="复核末屏短距离移动和模拟复读")
    mode.add_argument("--settled", action="store_true", help="复核第 46 组末屏滑动后的真实复读")
    mode.add_argument("--tail", action="store_true", help="复核月卡列表末屏的重叠候选和残行指纹")
    mode.add_argument("--leading", action="store_true", help="核对上缘残行的奖励数量与完整行投影")
    args = parser.parse_args()
    if args.leading:
        result = measure_leading()
    elif args.tail:
        result = [measure_tail(i) for i in (35, 37)]
    elif args.last_scroll or args.settled:
        result = measure_last_scroll(recovered=args.settled)
    else:
        result = measure_refresh() if args.refresh else measure()
    print(json.dumps(result, ensure_ascii=False, indent=2))

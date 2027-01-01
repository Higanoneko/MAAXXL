"""复核单趟预读的边框回弹、候选翻排和只读意外入队。仅使用本地画面。

python -m tools.measure.work_survey DevDocs/evidence/optimization-20261231
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools.measure.work_dispatch import read, vision
from work.dispatch import Dispatch, same_window
from work.offers import Requirement
from work.picker import CANCEL, MORE, READ, Picker
from work.picker_vision import OFFSET, available, picker_page, seated


def measure(folder: Path):
    before, after = [vision.read_rows(read(folder / p)) for p in
                     ("13-preview-frames/026-DispatchScan.png", "13-preview.png")]
    state = Dispatch(6, print)
    a, b = [tuple(v.top for v in page) for page in (before, after)]
    if state._page(before) != state._page(after) or not same_window(a, b):
        raise ValueError("列表示例的内容或位移不符")
    rows = []
    for key in ("06-preview", "07-gap", "08-gap", "09-top"):
        image = read(folder / (key + ".png"))
        row = available(image)
        if not picker_page(image) or not seated(image, ()) or len(row) != 6:
            raise ValueError(f"未确认空队及六名候选 {key}")
        rows.append(row)
    first = rows[0]
    if [all(a.same(b) for a, b in zip(first, row)) for row in rows] != [True, False, False, True]:
        raise ValueError("实拍翻排或回顶未产生预期内容")
    failures = []
    for path in sorted(folder.glob("2026.12.31-16.54.*.png")):
        bad = read(path)
        # 旧错误帧缺少先前的空槽画面。用同标题的空槽实拍对齐同一条件栏，仅模拟初始状态。
        initial = read(folder / "06-preview.png")
        initial[920+OFFSET:975+OFFSET] = bad[920+OFFSET:975+OFFSET]
        previous = Picker(Requirement("support", 4), (), lambda _: None, survey=True, whole_shift=True)
        if previous.check(READ, bad, 0) or not previous.lost_window or previous.check(READ, initial, 1):
            raise ValueError(f"首次看到非空队伍时不能接管 {path.name}")
        picker = Picker(Requirement("support", 4), (), lambda _: None, survey=True, whole_shift=True)
        if (picker.check(READ, initial, 0) or not picker.check(READ, initial, 1)
                or not picker.check(MORE, initial, 2) or not picker.check(READ, bad, 3)
                or picker.route != CANCEL or not picker.check(CANCEL, bad, 4)
                or picker.check(CANCEL, bad, 5)):
            raise ValueError(f"意外成员取消判据异常 {path.name}")
        failures.append(path.name)
    if not failures:
        raise ValueError("缺少旧版选人失败帧")
    return {"row_delta": [x-y for x, y in zip(a, b)], "columns": [[c.x for c in row] for row in rows],
            "swipe_x": 358, "returned": True, "cancel_only": failures}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(measure(parser.parse_args().folder), ensure_ascii=False, indent=2))

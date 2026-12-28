"""按实机截图标定补给面板的数字与货币。只调用本地 MaaFramework 识别，不连接设备。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from tools.measure.startup import DEFAULT_RESOURCE, EVIDENCE, LoggingLevelEnum, Tasker, bind, load_bundle
from tools.device import _run_reco
from tools.probe_pipeline import read_frame

EVENT = EVIDENCE / "event-i18n-20261227"
PANELS = [EVIDENCE / "daily-20261227/91-event-refill-preview.png",
          EVENT / "64-cn-refill.png", EVENT / "65-cn-refill-other.png",
          EVENT / "68-cn-refill-small-tick.png", EVENT / "73-cn-after-confirm.png"]
READY = [EVENT / "63-cn-low.png", EVENT / "74-cn-dose-dismiss.png",
         EVIDENCE / "navigation-20261226/11-prepare.png",
         EVIDENCE / "navigation-20261226/26-event-prepare.png"]
DIGITS = {
    "StockBefore": [286, 613, 61, 32],
    "StockAfter": [308, 703, 39, 32],
    "EnergyBefore": [504, 613, 41, 32],
    "EnergyAfter": [482, 703, 63, 32],
}
BALANCE = [599, 86, 106, 36]


def inspect(tasker, image, roi):
    detail = _run_reco(tasker, "OCR", {"roi": roi, "only_rec": True, "threshold": .1,
                                       "expected": [".+"]}, image)
    return [(word.text, round(word.score, 4)) for word in detail.filtered_results]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path)
    parser.add_argument("--scan", action="store_true", help="逐步缩小数字左边距，比较 OCR 结果")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    controller, tasker = bind(resource, [read_frame(PANELS[0])])
    for path in args.paths or [*PANELS, *READY]:
        image = read_frame(path)
        hits = []
        for key in ["BattleLevelArrow", "BattleEventHeader", "BattlePreparePage", "BattleRefillCancel"]:
            reco = resource.get_node_data(key)["recognition"]
            if _run_reco(tasker, reco["type"], reco["param"], image).hit:
                hits.append(key)
        fields = DIGITS if "BattleRefillCancel" in hits else {"Balance": BALANCE}
        data = {}
        for name, (x, y, w, h) in fields.items():
            data[name] = {str(dx): inspect(tasker, image, [x + dx, y, w - dx, h])
                          for dx in ([0, 10, 18, 22, 26] if args.scan else [0])}
        print(json.dumps({"frame": path.name, "hits": hits, **data}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

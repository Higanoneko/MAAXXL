"""用生产识别器检查两份可选名单的截图覆盖；不连接设备、不购买。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import jsonc

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent"))
from market.art import match_cell_art
from market.infra.layout import detect_layout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", nargs="+", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    interface = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
    names = dict.fromkeys(case["name"] for key in ("打折商品", "金币商品")
                          for case in interface["option"][key]["cases"])
    coverage = {name: [] for name in names}
    for path in args.images:
        image = cv2.imread(str(path))
        if image is None:
            raise ValueError(f"读不到截图：{path}")
        layout = detect_layout(image)
        for index, cell in enumerate(layout.cells, 1):
            match = match_cell_art(image, layout, cell)
            if match.name in coverage:
                coverage[match.name].append({
                    "image": path.as_posix(), "cell": index,
                    "score": match.score, "margin": match.score - match.runner_up,
                    "box": list(match.box),
                })
    missing = [name for name, hits in coverage.items() if not hits]
    result = {"recognizer": "market.art.match_cell_art", "total": len(names),
              "covered": len(names) - len(missing), "missing": missing, "items": coverage,
              "note": "截图图像命中覆盖，不代表所有商品已完成实机购买。"}
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: result[key] for key in ("total", "covered", "missing")}, ensure_ascii=False))
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())

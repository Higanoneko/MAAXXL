"""秘境任务测量。复核三枚灰星、同一卡片亮边及准备页，不连接设备。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2

from tools.paths import EVIDENCE as EVIDENCE_DIR
from tools.measure.local import measure, rebuild
from tools.measure.quests import BASE, IMAGES, ROOT, read


EVIDENCE = EVIDENCE_DIR / "explore-20261227"
DIRECTORY = IMAGES / "expedition"
PIPELINE = BASE / "pipeline/battle/expedition.json"
CROPS = {
    "banner": ("00-challenge", (220, 208, 53, 38)),
    "clock": ("01-expedition", (34, 149, 35, 36)),
    "dim_clock": ("02-expedition-03", (34, 149, 35, 36)),
    "total_star": ("01-expedition", (117, 1091, 42, 41)),
    "new_stars": ("01-expedition", (495, 988, 86, 30)),
    "clear_stars": ("04-expedition-bottom", (495, 828, 86, 30)),
    "conditions": ("02-expedition-03", (91, 498, 35, 109)),
    "chest_lock": ("13-expedition-15-stars", (281, 1098, 28, 22)),
    "chest_earned": ("17-expedition-done20", (281, 1098, 28, 22)),
}


def verify_icons(write=False):
    rebuild(EVIDENCE, DIRECTORY, CROPS, write)


def measurements(image, nodes):
    """复算固定锚点与前一节点输出框上的动态子判据。"""
    if image.shape[:2] != (1280, 720):
        raise ValueError("需要短边 720 的竖屏截图")
    fixed, linked = {}, {}
    for key, node in nodes.items():
        params = node.get("recognition", {}).get("param", {})
        (linked if isinstance(params.get("roi"), str) else fixed)[key] = node
    result = measure(image, fixed)
    param = nodes["ExpeditionNewStars"]["recognition"]["param"]
    x, y, w, h = param["roi"]
    template = read(IMAGES / param["template"][0])
    scores = cv2.matchTemplate(image[y:y+h, x:x+w], template, cv2.TM_SQDIFF_NORMED)
    dx, dy = cv2.minMaxLoc(scores)[2]
    box = (x + dx, y + dy, template.shape[1], template.shape[0])
    result["star_box"] = box
    for name, node in linked.items():
        reco = node["recognition"]
        params = reco["param"]
        if params["roi"] != "ExpeditionLocate":
            continue
        roi = [a + b for a, b in zip(box, params.get("roi_offset", (0,) * 4), strict=True)]
        if min(roi) < 0 or roi[0] + roi[2] > 720 or roi[1] + roi[3] > 1280:
            continue
        result.update(measure(image, {name: {"recognition": {**reco, "param": {**params, "roi": roi}}}}))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="用实拍重建图标模板")
    parser.add_argument("images", nargs="*", type=Path)
    args = parser.parse_args()
    verify_icons(args.write)
    nodes = json.loads(PIPELINE.read_text(encoding="utf-8"))
    for path in args.images or sorted(EVIDENCE.glob("*-expedition*.png")):
        print(json.dumps({"image": path.name, **measurements(read(path), nodes)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

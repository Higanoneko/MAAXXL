"""量取弹框外轮廓、标题棋格、下沿、框内虹石及全屏取消按钮。只读本机实拍。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2

from agent.utils.dialog import inside_cancel_area
from tools.measure.quests import BASE, IMAGES, read
from tools.paths import EVIDENCE
from tools.pipeline_nodes import load_pipeline

SAMPLES = (
    "potion-20261231/05-refill.png",
    "event-i18n-20261227/64-cn-refill.png",
    "daily-20261227/50-play-add.png",
    "daily-20261227/52-ticket-success.png",
    "story-daily-20261227/57-hard-sweep-preview.png",
    "routines-20261228/57-gym-preview.png",
    "refresh-20261227/24-workshop-sweep.png",
    "market-20261230/03-daily-refresh.png",
    "market-20261230/09-essence-refresh.png",
    "market-20261230/07-essence-panel.png",
    "navigation-20261226/03-free-panel.png",
    "refresh-20261227/17-work-confirm-frames/002-WorkAutoConfirm.png",
    *(f"routines-20261228/66-{lang}-max-frames/022-SweepCancel.png" for lang in ("cn", "tw", "en", "ja", "ko")),
    *(f"languages-20261227/{item}-panel.png" for item in ("67-cn", "10-tw", "23-en", "35-ja", "55-ko")),
    "dispatch-20261226/23-board.png",
    "potion-20261231/03-home.png",
    "market-20261230/02-daily.png",
    "event-i18n-20261227/74-cn-dose-dismiss.png",
)


def _component(image, param):
    if not image.size:
        return [0] * 5
    colors = cv2.cvtColor(image, param["method"])
    mask = cv2.inRange(colors, tuple(param["lower"]), tuple(param["upper"]))
    stats = cv2.connectedComponentsWithStats(mask)[2][1:]
    # Maa 的 connected 决定候选框，count 统计框内全部命中色。挑战菜单首卡
    # 连通分量只有 13970 像素，框内实际有 24831，不能用前者提前排除。
    areas = ([x, y, w, h, cv2.countNonZero(mask[y:y+h, x:x+w])] for x, y, w, h, _ in stats.tolist())
    return max(areas, key=lambda row: row[-1], default=[0] * 5)


def _match(image, param):
    scores = []
    for name in param["template"]:
        tile = read(IMAGES / name)
        if any(a < b for a, b in zip(image.shape, tile.shape)):
            continue
        result = cv2.matchTemplate(image, tile, cv2.TM_SQDIFF_NORMED)
        score, _, pos, _ = cv2.minMaxLoc(result)
        scores.append((round(1 - score, 5), pos, name))
    return max(scores, default=None)


def _crop(image, frame, param):
    x, y, w, h = (v + delta for v, delta in zip(frame, param.get("roi_offset", (0,) * 4)))
    return image[max(0, y):y + h, max(0, x):x + w] if min(w, h) > 0 else image[:0, :0]


def measure(image, nodes):
    def params(name):
        return nodes[name]["recognition"]["param"]

    extent = _component(image, params("DialogOutline"))
    result = {"outline_xywh_area": extent, "cancel": _match(image, params("DialogCancelAnywhere"))}
    if extent[-1] < params("DialogOutline")["count"]:
        return result
    parts = {p["sub_name"]: p["recognition"]["param"] for p in params("DialogFrame")["all_of"][1:]}
    title, lower = parts["DialogHeading"], parts["DialogBottom"]
    gem = params("GemDialog")["all_of"][1]["recognition"]["param"]
    result["heading"] = _match(_crop(image, extent, title), title)
    result["bottom_xywh_area"] = _component(_crop(image, extent, lower), lower)
    result["gem"] = _match(_crop(image, extent, gem), gem)
    return result


def compare_scales(paths, nodes):
    """把 720 实拍等比放大后重新送入 Maa，复核实机短边换算对第一、二候选的影响。"""
    from tools.device import _run_reco
    from tools.measure.startup import LoggingLevelEnum, Tasker, bind, load_bundle

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(BASE)
    cancel = resource.get_node_data("DialogCancelAnywhere")["recognition"]["param"]
    # 探针降低门槛以显示按钮其余位置产生的次高匹配，运行时阈值取自资源。
    probe = {**cancel, "threshold": [0.89]}
    for width in (720, 1080):
        def frame(path, width=width):
            image = read(path)
            return image if width == 720 else cv2.resize(image, (1080, 1920))

        controller, tasker = bind(resource, [frame(paths[0])])
        for path in paths:
            controller.frame = frame(path)
            image = controller.post_screencap().wait().get()
            if image.shape != (1280, 720, 3):
                raise ValueError("Maa 缩放后的画面尺寸异常")
            result = _run_reco(tasker, "TemplateMatch", probe, image)
            metrics = measure(image, nodes)
            outline = metrics["outline_xywh_area"][:4]
            matches = [(round(item.score, 7), list(item.box)) for item in result.filtered_results
                       if inside_cancel_area(outline, item.box)]
            yield dict(source=path.as_posix(), width=width, **metrics,
                       candidates=sorted(matches, reverse=True)[:2])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", type=Path, nargs="*")
    parser.add_argument("--compare-scales", action="store_true", help="用 720 与模拟 1080 短边分别检查候选")
    args = parser.parse_args()
    nodes = load_pipeline(BASE / "pipeline/infra")
    paths = args.paths or [EVIDENCE / relative for relative in SAMPLES]
    if args.compare_scales:
        for row in compare_scales(paths, nodes):
            print(json.dumps(row, ensure_ascii=False))
    else:
        for path in paths:
            print(json.dumps({"source": path.as_posix(), **measure(read(path), nodes)}, ensure_ascii=False))


if __name__ == "__main__":
    main()

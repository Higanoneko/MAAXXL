"""用游戏原文、历史实拍和 #8 的失败帧复核 EVENT 登录页。只在内存中运行。"""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path

import cv2
import numpy as np
from maa.define import LoggingLevelEnum
from maa.tasker import Tasker
from PIL import Image, ImageDraw, ImageFont

from tools.device import DEFAULT_RESOURCE, _run_reco, load_bundle
from tools.measure.startup import IMAGES, bind
from tools.paths import EVIDENCE, ROOT
from tools.probe_pipeline import read_frame
from tools.probe_store_labels import FONTS

SAMPLES = EVIDENCE / "event-login-20261231"
LABELS = ROOT / "tests/fixtures/i18n/event-login.csv"
# 实拍 EVENT 字形在 x=208..458，y=15..55。下方文字随天数和语言变化，保留原时钟条的宽度。
HEADERS = ((190, 0, 290, 69), (196, 9, 276, 52), (202, 11, 264, 49), (208, 15, 251, 41))
COUNTS = ((242, 1055, 210, 64), (250, 1067, 220, 45), (324, 1072, 112, 36), (226, 1066, 268, 46))


def sources():
    return {
        **{p.stem: p for p in sorted(SAMPLES.glob("*.png"))},
        "september": IMAGES["event"],
        "september_later": IMAGES["event_after"],
    }


def scan(tasker, frame):
    result = {}
    for group, boxes in (("header", HEADERS), ("days", COUNTS)):
        for i, roi in enumerate(boxes):
            for only in (False, True):
                detail = _run_reco(tasker, "OCR", {
                    "roi": list(roi), "expected": [".+"], "threshold": 0.0, "only_rec": only,
                }, frame)
                result[f"{group}{i}_{int(only)}"] = detail.raw_detail["all"]
    return result


def cases():
    for name, source in sources().items():
        yield name, read_frame(source), True
    for key in ("signin", "signed", "home", "reward", "title", "empty", "market", "mall"):
        image = cv2.imread(str(IMAGES[key]))
        yield key, cv2.resize(image, (720, 1280), interpolation=cv2.INTER_AREA), False
    # 只留两行文本，完全移除插画、奖励行、底纹和已领图案。
    source = read_frame(SAMPLES / "01-mumu8-event.png")
    isolated = np.zeros_like(source)
    for x, y, w, h in (HEADERS[1], COUNTS[0]):
        isolated[y:y+h, x:x+w] = source[y:y+h, x:x+w]
    yield "two_lines", isolated, True
    for name, area in (("no_header", HEADERS[0]), ("no_days", COUNTS[-1])):
        x, y, w, h = area
        masked = source.copy()
        masked[y:y+h, x:x+w] = 0
        yield name, masked, False

    for name, color, ink in (("green", (45, 90, 4), (255, 255, 255)),
                             ("red", (38, 20, 180), (165, 255, 255)),
                             ("light", (243, 252, 255), (50, 10, 35))):
        frame = isolated.copy()
        header = frame[:70]
        header[:] = np.where((header[:, :, 1] > 128)[:, :, None], ink, color)
        yield name, frame, True

    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    with LABELS.open(encoding="utf-8", newline="") as stream:
        labels, = csv.DictReader(stream)

    def draw(line, column, heading="EVENT"):
        image = Image.new("RGB", (720, 1280), "#141426")
        pen = ImageDraw.Draw(image)
        for text, locale, size, anchor in ((heading, "en_US", 42, (334, 34)), (line, column, 21, (360, 1089))):
            font = ImageFont.truetype(str(fonts / FONTS[locale]), size)
            pen.text(anchor, text, anchor="mm", font=font, fill="#fffcf1")
        return np.array(image)[:, :, ::-1].copy()

    for locale in FONTS:
        for count in (1, 12, 103):
            yield f"{locale}-{count}", draw(labels[locale].format(count), locale), True
    for i, line in enumerate(("剩余 8 小时", "剩余 天", "第 2 天", "活动挑战剩余 4 天", "兑换期限剩余 3 天", "12 days ago")):
        yield f"unrelated-{i}", draw(line, "zh_CN"), False
    yield "not_event", draw("剩余 2 天", "zh_CN", "EVENTS"), False


def inspect(bundle, tasker, frame):
    results = {}
    for name in ("EventLoginHeader", "EventLoginDaysBase", "EventLoginDaysKorean", "EventLoginReward"):
        reco = bundle.get_node_data(name)["recognition"]
        detail = _run_reco(tasker, reco["type"], reco["param"], frame)
        results[name] = {"hit": bool(detail.hit)}
        if reco["type"] == "OCR":
            results[name]["all"] = detail.raw_detail["all"]
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, default=DEFAULT_RESOURCE)
    parser.add_argument("--sweep", action="store_true", help="记录实拍不同 ROI 和单行模式的得分")
    args = parser.parse_args()
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    bundle = load_bundle(args.bundle)
    controller, tasker = bind(bundle, [np.zeros((1280, 720, 3), dtype=np.uint8)])
    results = {}
    failed = []
    if args.sweep:
        results = {key: scan(tasker, read_frame(path)) for key, path in sources().items()}
    else:
        for key, frame, expected in cases():
            row = inspect(bundle, tasker, frame)
            results[key] = dict(expected=expected, **row)
            if row["EventLoginReward"]["hit"] != expected:
                failed.append(key)
    with args.out.open("x", encoding="utf-8") as out:
        json.dump(results, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print(f"{len(results)} cases, mismatches {failed}")
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())

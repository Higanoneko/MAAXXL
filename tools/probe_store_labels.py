"""用游戏五语原文做合成文字回放。只测 OCR 和取消条件，不声称已验证真实购票布局。"""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tests/fixtures/i18n/labels.csv"
PIPELINE = ROOT / "assets/resource/base/pipeline"
FONTS = dict(zh_CN="msyhbd.ttc", zh_TW="msjhbd.ttc", en_US="segoeuib.ttf",
             ja_JP="meiryob.ttc", ko_KR="malgunbd.ttf")
NODES = ("EventFarmDeclinePass", "PassUpperLabel", "PassLowerLabel")


def draw_label(pen, roi, label, font_path, size, background, ink):
    x, y, width, height = roi
    font = ImageFont.truetype(str(font_path), size)
    while font.getlength(label) > width - 6 and size > 12:
        size -= 1
        font = ImageFont.truetype(str(font_path), size)
    pen.rectangle((x, y, x + width - 1, y + height - 1), fill=background)
    pen.text((x + width // 2, y + height // 2), label, anchor="mm", fill=ink, font=font)


def render(directory: Path, font_dir: Path):
    with SOURCE.open(encoding="utf-8-sig", newline="") as stream:
        table = {r["key"]: r for r in csv.DictReader(stream)}
    definitions = {}
    for part in ("battle/event_farm.json", "rewards/month_pass.json"):
        definitions.update(json.loads((PIPELINE / part).read_text(encoding="utf8")))
    cases = {}
    for locale, file in FONTS.items():
        sizes = (20, 22, 24, 26, 28, 30) if locale == "ko_KR" else (26,)
        for case, button_size in ((c, s) for c in ("ok", "other_title", "confirm") for s in sizes):
            # 一张无游戏素材的测试图同时容纳互不重叠的四个文字区域。
            # 已领取与可领取交替出现在两个位置，防止子串“领取”造成误报。
            img = Image.new("RGB", (720, 1280), (36, 35, 44))
            pen = ImageDraw.Draw(img)

            upper = case == "ok"
            labels = (
                ("EventFarmBuyTitle", "MonthPass" if case == "other_title" else "EventFarmBuyTitle",
                 30, "#5e176f", "white"),
                ("EventFarmCancelLabel", "confirm" if case == "confirm" else "cancel",
                 25, "#ede5db", "#1b1915"),
                ("PassUpperLabel", "PassClaim" if upper else "PassClaimed", button_size, "#ffdc41", "#181410"),
                ("PassLowerLabel", "PassClaimed" if upper else "PassClaim", button_size, "#ffdc41", "#181410"),
            )
            for node, word, size, background, ink in labels:
                roi = definitions[node + "Base"]["recognition"]["param"]["roi"]
                draw_label(pen, roi, table[word][locale], font_dir / file, size, background, ink)
            path = directory / f"{locale}-{case}-{button_size}.png"
            img.save(path, compress_level=1)
            cases[path] = dict(zip(NODES, (case == "ok", upper, not upper)))
    return cases


def main():
    from probe_pipeline import probe

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font-dir", type=Path, default=Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    results = []
    with TemporaryDirectory(prefix="maaxxl-store-") as tmp:
        cases = render(Path(tmp), args.font_dir)
        for row in probe(list(NODES), list(cases)):
            path, node = Path(row["image"]), row["node"]
            results.append(dict(sample=path.stem, node=node, expected=cases[path][node], hit=row["hit"]))
    mismatches = [r for r in results if r["hit"] != r["expected"]]
    if args.output:
        data = dict(source="synthetic", labels=SOURCE.relative_to(ROOT).as_posix(), fonts=FONTS, checks=results)
        args.output.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    print(f"合成文字 {len(results)} 项，差异 {len(mismatches)} 项")
    for item in mismatches:
        print(item)
    if mismatches or len(results) != len(cases) * len(NODES):
        raise SystemExit(1)


if __name__ == "__main__":
    main()

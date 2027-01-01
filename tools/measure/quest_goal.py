"""仅用本机 9∶16 实拍复核打工与 PLAY 的任务行标题，生成的图像在内存中对照，不可作为实战记录。"""

from __future__ import annotations

import json
from pathlib import Path

from tools.measure.game_languages import EVIDENCE, ROOT, Probe, Tasker, read_frame
from tools.measure.progress.audit import normalize, titles
from tools.measure.progress.vision import bars, read_page
from utils.recognition import text_reader

WORK, PLAY = 10009, 10014
DAILY = EVIDENCE / "story-daily-20261227"
REFRESH = EVIDENCE / "refresh-20261227"


def frame(folder: str, number: int):
    path, = (REFRESH / (folder + "-frames")).glob(f"{number:03d}-*.png")
    return read_frame(path)


def pending_pages():
    """用 75 活跃的真实 0/1 行和实拍标题形成对照，两次上滑的末端取自量过的条带位置。"""
    top = read_frame(REFRESH / "02-morning-frames/10-QuestDaily/014-QuestDailyFinalLocked.png")
    before = frame("22-quest-after-work", 4)
    ys = [line.y for line in bars(top)]
    original = [line.y for line in bars(before)]
    assert original == ys == [456, 628, 799, 970]
    for dest, src in zip(ys[1:3], original[:2]):
        top[dest-39:dest-5, 111:519] = before[src-39:src-5, 111:519]
    # 进度判断要求重叠一致。仅将内存中的表格内容上移至实拍末行的高度。
    end = top.copy()
    distance = ys[-1] - 898
    end[395:1080-distance] = top[395+distance:1080]
    end[1080-distance:1080] = top[1040:1041]
    return top, end


def collect():
    readings = []
    pages = [json.loads(row) for row in (DAILY / "mission-pages.jsonl").read_text(encoding="utf8").splitlines()]
    for number, lang in [("38","zh_CN"), ("41","zh_TW"), ("43","en_US"), ("45","ja_JP"), ("48","ko_KR")]:
        rows = [p for p in pages if p["file"].startswith(number) and p["period"] == "Daily"]
        for key in (WORK, PLAY):
            positions = [i for i, p in enumerate(rows)
                         if any(normalize(o["text"]) == normalize(titles()[key][lang]) for o in p["ocr"])]
            assert any(a+1 == b for a, b in zip(positions, positions[1:])), (lang, key)
            readings.append({"source": "captured", "lang": lang, "key": key,
                             "files": [rows[i]["file"] for i in positions]})
    Tasker.set_stdout_level(0)
    Tasker.set_log_dir(str(ROOT / "debug/quest-goal-measure"))
    probe = Probe()
    for name, image in zip(("top","bottom"), pending_pages()):
        assert probe.node("QuestDailyFinalLocked", image).hit
        page = read_page(image, "Daily", text_reader(probe, image))
        assert page and {r.key for r in page.rows if r.exact_title and r.status == "pending" and
                         (r.current, r.goal) == (0, 1)} >= {WORK, PLAY}, page
        readings.append({"source": "composite", "position": name, "bars": page.bars,
                         "rows": [{**r.report(), "exact": r.exact_title} for r in page.rows]})
    return readings


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jsonl", type=Path)
    args = parser.parse_args()
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in collect())
    if args.jsonl:
        args.jsonl.write_text(data, encoding="utf8", newline="\n")
    else:
        print(data, end="")

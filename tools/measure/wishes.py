"""用 #7 原帧复核活动页签、商城金酒铃和会员卡。--write 只裁图标和数字。"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "assets/resource/base"
SAMPLES = ROOT / "DevDocs/evidence/wishes-20270101"
LOCKED = SAMPLES.parent / "discovery-20261226/17-activity-quests.png"
SOLD = SAMPLES.parent / "mall-gift-pack.png"


def shot(number):
    return next(SAMPLES.glob(f"{number:02}-*.png"))


def crops():
    yield "quests/event_lock", LOCKED, (527, 1117, 27, 31), "icon"
    for name, number, box in (
        ("gift", 18, (213, 1159, 52, 48)),
        ("selected", 19, (213, 1159, 52, 48)),
        ("next", 19, (466, 1051, 32, 42)),
        ("limited", 20, (274, 1029, 66, 68)),
        ("gem", 20, (26, 622, 26, 28)),
        ("reward", 21, (330, 500, 44, 44)),
        ("cancel", 21, (181, 757, 42, 51)),
        ("buy", 21, (382, 757, 43, 51)),
    ):
        yield "bells/" + name, shot(number), box, "icon"
    # 库存、价格向右对齐。保留数字两侧空白，阻止把 300 的尾数认成 0。
    yield "bells/remaining", shot(20), (128, 461, 28, 18), "digits"
    yield "bells/sold", SOLD, (128, 461, 28, 18), "digits"
    for price, dx, number in ((0, 0, 21), (300, 178, 23), (400, 357, 25)):
        yield f"bells/item_{price}", shot(20), (41+dx, 486, 102, 96), "icon"
        yield f"bells/quote_{price}", shot(20), (91+dx, 623, 71, 27), "digits"
        yield f"bells/pack_{price}", shot(number), (151, 541, 120, 109), "icon"
        yield f"bells/total_{price}", shot(number), (411, 726, 96, 29), "digits"
        yield f"bells/count_{price}", shot(number), (332, 545, 41, 13), "digits"


def read(path):
    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[:2] != (1280, 720):
        raise ValueError(path)
    return image


def verify(write=False):
    index = BASE / "i18n/visual.csv"
    header, *rows = index.read_text(encoding="utf8").splitlines()
    reviewed = {line.split(",")[0]: line for line in rows}
    for key, path, (x, y, w, h), kind in crops():
        data = read(path)[y:y+h, x:x+w]
        filename = key + ".png"
        target = BASE / "image" / filename
        if write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(cv2.imencode(".png", data)[1].tobytes())
        if not np.array_equal(cv2.imread(str(target)), data):
            raise ValueError(filename)
        record = f"{filename},{kind},{hashlib.sha256(target.read_bytes()).hexdigest()}"
        if not write and reviewed.get(filename) != record:
            raise ValueError(record)
        reviewed[filename] = record
    if write:
        index.write_text("\n".join([header, *sorted(reviewed.values()), ""]), encoding="utf8", newline="\n")
    for path in (LOCKED, shot(31), shot(32)):
        frame = read(path)
        print(path.name, "未选中可用底色", [
            cv2.countNonZero(cv2.inRange(frame[1111:1153, x:x+224], (29, 34, 32), (44, 48, 46)))
            for x in (68, 428)
        ])
    for path in (shot(20), SOLD):
        print(path.name, "售罄底色", [
            cv2.countNonZero(cv2.inRange(read(path)[618:654, x:x+142], (160, 205, 0), (216, 241, 45)))
            for x in (21, 199, 378)
        ])


def probe_pages():
    """按发布资源运行 MaaFW 原生识别，比较同一价位、跨价位与赠送预览。"""
    from tools.measure.game_languages import LoggingLevelEnum, Probe, Tasker
    from guild.vision import area
    from guild.wishes import list_end_visible, members, name_shape, preview, same_window, similarity, stock_counts
    from market.wallet import balance
    from utils.recognition import text_reader

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    probe = Probe()
    for current, path in enumerate((LOCKED, shot(31), shot(32))):
        image = read(path)
        assert [probe.hit(n, image) for n in ("QuestEventLock", "QuestEventSecondAvailable", "QuestEventFirstAvailable")] == [
            i == current for i in range(3)]
    shelf = read(shot(20))
    old = read(SOLD)
    prices = ("0", "300", "400")
    assert probe.hit("BellShelf", shelf) and probe.hit("BellShelf", old)
    assert not probe.hit("BellShelf", read(shot(19)))
    assert [probe.hit("BellSold" + price, old) for price in prices] == [True, False, True]
    for i, n in enumerate((21, 23, 25)):
        panel = read(shot(n))
        assert balance(panel, "diamond") == balance(shelf, "diamond") == 2054
        assert probe.hit("BellPanel", panel) and probe.hit("BellBuyFill", panel)
        for prefix in ("BellPack", "BellUnits", "BellTotal"):
            hits = [price for price in prices if probe.hit(prefix + price, panel)]
            assert hits == [prices[i]], (n, prefix, hits)
        delta = (0, 178, 357)[i]
        for j, price in enumerate(prices):
            candidate = shelf.copy()
            x = (0, 178, 357)[j]
            candidate[620:653, x+88:x+165] = shelf[620:653, delta+88:delta+165]
            assert probe.hit("BellQuote" + price, candidate) == (i == j), (n, price)
        print(shot(n).name, prices[i], "虹石，购买键亮色像素",
              area(panel, (383, 759, 153, 46), (232, 203, 45), (255, 242, 90)))
    windows = {}
    for n, available in ((1, 5), (8, 4), (13, 2), (14, 0), (15, 0), (16, 0)):
        f = read(shot(n))
        boxes = (r.box for r in probe.node("GuildGiftStars", f).filtered_results)
        cards = windows[n] = members(f, boxes)
        assert sum(c.available for c in cards) == available
        assert list_end_visible(f, cards) == (n in (15, 16))
        print(shot(n).name, "可赠", available, "会员卡（顶边、青框像素、按钮亮色像素）", [
            (c.y, area(f, (c.x-1, c.y+6, 6, 95), (0, 135, 138), (150, 255, 255)),
             area(f, c.button, (232, 203, 45), (255, 242, 90))) for c in cards])
    assert same_window(windows[15], windows[16])
    for a, b in ((1, 8), (8, 13), (14, 15)):
        assert any(c.same(d) for c in windows[a] for d in windows[b])
    for first, index, frames in ((1, 0, (2, 3)), (1, 3, (5, 6)), (8, 1, (9, 10, 11))):
        card = windows[first][index]
        for n in frames:
            panel = read(shot(n))
            text = text_reader(probe, panel, 0.9)
            assert stock_counts(panel, text) == (17, 8, 20)
            view = preview(panel, text)
            assert view and [c for c in windows[first] if c.in_panel(panel)] == [card]
            tile = cv2.resize(card.shard, (75, 75))
            name = name_shape(cv2.inRange(panel[357:401, 120:600], (176,)*3, (255,)*3))
            print(shot(n).name, view.pending, "碎片图", round(similarity(panel[409:501, 302:420], tile), 3),
                  "昵称", round(similarity(name_shape(card.label)[1], name[1]), 3))


def check_progress():
    """复核进度读框。保留原来会漏读 8/20 的框，供对照。"""
    from unicodedata import normalize

    from tools.measure.game_languages import LoggingLevelEnum, Probe, Tasker
    from guild.vision import ROWS
    from guild.wishes import PROGRESS_WINDOWS
    from utils.recognition import local_ocr

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    probe = Probe()
    samples = [
        (shot(2), ("20/20", "12/20", "20/20")),
        (shot(3), ("20/20", "12+6/20", "20/20")),
        (shot(5), ("19/20", "14/20", "20/20")),
        (shot(6), ("19+1/20", "14/20", "20/20")),
        (shot(9), ("6/20", "6/20", "0/20")),
        (shot(10), ("6/20", "6/20", "0+1/20")),
        (shot(11), ("6+5/20", "6/20", "0+1/20")),
    ]
    report = SAMPLES / "report-GuildGiftReview.png"
    if report.is_file():
        samples.append((report, ("9/20", "8/20", "20/20")))
    for x, h in ((174, 30), *PROGRESS_WINDOWS):
        scores = []
        for path, rows in samples:
            image = read(path)
            for y, expected in zip(ROWS, rows, strict=True):
                roi = (x, y - h//2, 298-x, h)
                result = local_ocr(probe, image, roi, only_rec=True)
                candidates = result.all_results if result else ()
                text, score = ("", 0) if len(candidates) != 1 else (candidates[0].text, candidates[0].score)
                scores.append(score)
                if path == report and expected == "8/20":
                    print(roi, text, round(score, 4))
                if (x, h) in PROGRESS_WINDOWS:
                    assert normalize("NFKC", text).replace(" ", "") == expected and score >= 0.9, (
                        path.name, roi, text, score)
        print((x, h), len(scores), "行，最低分", round(min(scores), 4))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--probe", action="store_true", help="用本机游戏画面核对各价位及会员卡")
    parser.add_argument("--sweep", action="store_true", help="对照会员三色进度框的原生 OCR 结果")
    args = parser.parse_args()
    verify(args.write)
    if args.probe:
        probe_pages()
    if args.sweep:
        check_progress()

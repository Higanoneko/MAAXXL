"""MuMu #8 密室探图、#7 入场及切层。--write 从本机原图裁出模板并登记。"""
from __future__ import annotations

import argparse
import hashlib
from functools import lru_cache
import json
import sys

import cv2
import numpy as np

from tools.paths import EVIDENCE, ROOT

sys.path.insert(0, str(ROOT / "agent"))
from utils.images import read_image
from utils.paths import IMAGE_DIR

SAMPLES = EVIDENCE / "guild-explore-20270102"
# 地图上喽啰会左右摇摆，房间面板为较小的独立图标。
CROPS = {
    "bolt": (0, (559, 83, 42, 42)),
    "tools": (0, (516, 142, 117, 53)),
    "left": (0, (0, 320, 10, 676)),
    "right": (10, (710, 320, 10, 676)),
    # 76、77 的右上角被「战术」悬浮球覆盖。顶边只比对到 x=607。
    "top": (15, (42, 208, 565, 46)),
    "bottom": (0, (42, 1141, 628, 33)),
    "frontier": (0, (279, 893, 108, 108)),
    "skull": (10, (461, 479, 108, 112)),
    "skull_left": (11, (461, 479, 108, 112)),
    "skull_right": (0, (536, 737, 108, 112)),
    "minion": (6, (313, 327, 94, 110)),
    "cost10": (6, (426, 861, 82, 35)),
    "attack": (6, (382, 897, 41, 50)),
    "cancel": (6, (182, 897, 41, 50)),
    "room": (6, (134, 243, 74, 72)),
    "prompt": (38, (135, 445, 70, 72)),
    "cost5": (38, (424, 664, 86, 34)),
    "quote5": (38, (350, 582, 44, 31)),
    "team": (42, (423, 833, 39, 49)),
    "cost10team": (42, (378, 1197, 55, 29)),
    "report": (45, (583, 951, 55, 54)),
    "medal": (45, (112, 1083, 52, 53)),
    "cleared": (47, (557, 761, 81, 85)),
    "bag": (53, (536, 478, 108, 112)),
    "empty_bag": (55, (536, 478, 108, 112)),
}


def shot(number):
    path, = SAMPLES.glob(f"{number:02}-*.png")
    return path


@lru_cache(maxsize=10)
def frame(number):
    data = read_image(shot(number))
    assert data.shape == (1280, 720, 3)
    return data


def recorded_sweep(name="60-final"):
    """按实机日志取每次输入后的首张命中图，保留原始动作顺序。"""
    lines = (SAMPLES / f"{name}.log").read_text(encoding="utf-8-sig").splitlines()
    report, = [json.loads(line) for line in lines if line.startswith("{")]
    trace = report["nodes"]
    assert report["entry"] == "GuildExplore" and report["status"] == "succeeded"
    assert trace[-1] == "EscapeDone" and not any(n.startswith("Flow") for n in trace)
    if name == "60-final":
        assert trace[:8] == ["GuildExplore", "EscapeMapLoaded", "EscapeScan", "EscapeRoom",
                             "EscapeOpen", "EscapeReward", "EscapeReceipt", "EscapeScan"]
        assert len(trace) == 39
    events = {"GuildExplore", "EscapeLobby", "EscapeEnter", "EscapeNextFloor", "EscapeRoom", "EscapeOpen",
              "EscapeReward", "EscapeRight", "EscapeLeft", "EscapeUp", "EscapeDown", "EscapeBag"}
    frames = [SAMPLES / f"{name}-frames" / f"{i+2:03}-{trace[i+1]}.png"
              for i, node in enumerate(trace) if node in events]
    assert all(p.is_file() for p in frames)
    if name == "60-final":
        assert len(frames) == 19
    return trace, frames


def seven_frames():
    """#7 的 76 号测试在顶边识别失败后中断。取逐节点原图，到首次扫完顶行为止。"""
    captures = sorted((SAMPLES / "76-seven-run-frames").rglob("*.png"))
    assert len(captures) == 83 and captures[55].stem == "300000874"
    return captures[:57]


def probe_waits():
    """核对等待区域能排除喽啰摇摆，又能看出过场和拖动。"""
    from tools.pipeline_nodes import load_pipeline
    nodes = load_pipeline(ROOT / "assets/resource/base/pipeline")
    entry = nodes["EscapeMapLoaded"]["post_wait_freezes"]
    assert entry == nodes["EscapeNextFloor"]["post_wait_freezes"]
    pan = nodes["EscapeLeft"]["post_wait_freezes"]
    assert all(pan == nodes["Escape" + d]["post_wait_freezes"] for d in ("Right", "Up", "Down"))

    def score(first, second, spec):
        x, y, w, h = spec["target"]
        crop = np.s_[y:y+h, x:x+w]
        return float(cv2.matchTemplate(first[crop], second[crop], spec["method"])[0, 0])

    still = [score(frame(i), frame(j), entry) for i, j in ((62, 63), (62, 69), (65, 68), (65, 74), (0, 37))]
    scene = []
    for folder, first, last in (("64-next", 8, 32), ("67-enter", 19, 31), ("70-next", 4, 14)):
        for i in range(first, last+1):
            scene.append(score(frame(65), read_image(SAMPLES / folder / f"{i:03}.png"), entry))
    assert max(scene) < entry["threshold"] <= min(still)
    print(f"入场及切层 {entry['target']} 过场最高 {max(scene):.3f}，稳定地图最低 {min(still):.3f}")

    eight = sorted((SAMPLES / "60-final-frames").glob("*.png"))
    seven = seven_frames()
    # 每组为拖动前、拖动后、同屏复核。#7 的最后一组三帧取自发生误判之前。
    # 八号的第一张原图是节点 002。按动作名称定位，避免把节点编号当成数组下标。
    slides = [i for i, path in enumerate(eight) if path.stem[4:] in ("EscapeUp", "EscapeLeft", "EscapeRight")]
    assert len(slides) == 15
    sets = ((eight, slides), (seven, (5, *range(22, 55, 2))))
    moved, resting = [], []
    for captures, numbers in sets:
        for n in numbers:
            a, b, c = map(read_image, captures[n:n+3])
            moved.append(score(a, b, pan))
            resting.append(score(b, c, pan))
    assert max(moved) < pan["threshold"] <= min(resting)
    print(f"拖动 {pan['target']} 共 {len(moved)} 组，移动最高 {max(moved):.3f}，稳定最低 {min(resting):.3f}")


def simulated_energy(number, value):
    """0 点直接使用 #8 实拍。5 和 150 点用本次相同字体拼接，其他部分原样保留。"""
    image = frame(number).copy()
    band = image[88:119]
    band[:, 605:687] = band[:, 607:608]
    if value == 0:
        band[:, 605:687] = frame(91)[88:119, 605:687]
    elif value == 5:
        band[:, 619:675] = frame(58)[88:119, 624:680]
    elif value == 150:
        band[:, 610:619] = frame(60)[88:119, 615:624]
        band[:, 619:684] = frame(37)[88:119, 614:679]
    else:
        raise ValueError(value)
    return image


def verify(write=False):
    index = IMAGE_DIR.parent / "i18n/visual.csv"
    header, *rows = index.read_text(encoding="utf8").splitlines()
    records = {line.split(",")[0]: line for line in rows}
    for key, (number, (x, y, w, h)) in CROPS.items():
        data = frame(number)[y:y+h, x:x+w]
        name = f"escape/{key}.png"
        target = IMAGE_DIR / name
        if write:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(cv2.imencode(".png", data)[1].tobytes())
        assert np.array_equal(data, read_image(target)), name
        # visual.csv 只登记 Pipeline 模板。动态地图匹配在 Agent 内部完成。
        if key in {"left", "right", "top", "bottom", "frontier", "skull", "skull_left", "skull_right",
                   "cleared", "bag", "empty_bag"}:
            records.pop(name, None)
            continue
        kind = "digits" if key.startswith(("cost", "quote")) else "icon"
        record = f"{name},{kind},{hashlib.sha256(target.read_bytes()).hexdigest()}"
        assert write or records.get(name) == record, record
        records[name] = record
    if write:
        index.write_text("\n".join([header, *sorted(records.values()), ""]), encoding="utf8", newline="\n")


def probe_pages():
    """核对页面互斥、数字、封锁旗、边界和原格回执。只读原图，不连接游戏。"""
    from tools.measure.game_languages import LoggingLevelEnum, Probe, Tasker
    from guild.escape_map import (
        ENERGY, OPEN_COST, ROOM_COST, TEAM_COST, board, cleared, energy, enemy_row, picked_up, revealed, same_enemies,
        floor_cells, transition, transition_signals,
    )
    from utils.recognition import text_reader

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    probe = Probe()
    for n in (1, 2, 3, 4, 6, 12, 20, 31, 33, 35, 38, 39, 41, 42, 43, 44, 45, 48, 49):
        assert not probe.hit("EscapeMap", frame(n)), n
    for n, node, amount, roi, price in (
        (6, "EscapeFee", 50, ROOM_COST, "10"), (38, "EscapePrice", 50, OPEN_COST, "5"),
        (41, "EscapeFee", 45, ROOM_COST, "10"), (42, "EscapeTeamFee", 45, TEAM_COST, "10"),
        (48, "EscapePrice", 35, OPEN_COST, "5"),
    ):
        image = frame(n)
        read = text_reader(probe, image, 0.95)
        assert [k for k in ("EscapeFee", "EscapePrice", "EscapeTeamFee") if probe.hit(k, image)] == [node], n
        assert energy(read) == amount and read(roi).strip() == price, n
        print(n, node, ENERGY, read(ENERGY), roi, read(roi))
    for amount in (0, 5, 150):
        assert energy(text_reader(probe, simulated_energy(53, amount), 0.95)) == amount
    for image in (frame(91), read_image(SAMPLES / "92-eight-empty-frames/007-EscapeDone.png")):
        assert probe.hit("EscapeMap", image)
        view = board(image, text_reader(probe, image, 0.95))
        assert view and view.energy == 0 and not any((view.rooms, view.minions, view.bags, view.forward))
    print("#8 余额 0/150，入口及结束实拍均无操作目标")
    for n, expected, sides, count in (
        (0, 50, "bl", (2, 1, 0)), (9, 50, "b", (0, 2, 0)), (10, 50, "br", (0, 2, 0)),
        (15, 50, "rt", (0, 0, 0)), (16, 50, "lt", (0, 0, 0)), (68, 40, "br", (0, 2, 0)),
        (77, 25, "t", (0, 0, 0)),
        (37, 50, "bl", (2, 1, 0)), (40, 45, "bl", (3, 1, 0)),
        (47, 35, "bl", (6, 0, 0)), (50, 30, "bl", (7, 0, 0)), (53, 25, "bl", (7, 0, 1)),
        (55, 25, "bl", (8, 0, 0)), (58, 15, "bl", (8, 0, 0)), (61, 10, "lt", (0, 0, 0)),
    ):
        image = frame(n)
        assert probe.hit("EscapeMap", image), n
        view = board(image, text_reader(probe, image, 0.95))
        assert view and expected == view.energy and "".join(sorted(k[0] for k in view.edges)) == sides, (n, view)
        assert tuple(map(len, (view.rooms, view.minions, view.bags))) == count, (n, view)
        print(n, sides, view.energy, "暗房", view.rooms, "喽啰", view.minions, "亮袋", view.bags)
    for n in (*range(22, 29), 62, 63, 69):
        view = board(frame(n), text_reader(probe, frame(n), 0.95))
        assert view and view.forward == (360, 1211) and not view.minions and not view.bags, n
    for n in (29, 65, 68):
        assert board(frame(n), text_reader(probe, frame(n), 0.95)).forward is None
    source = floor_cells(frame(62))
    for n in (62, 63, 69, 65, 68):
        diff = len(source ^ floor_cells(frame(n)))
        assert not transition(frame(n)) and (diff < 20 if n in (62, 63, 69) else diff >= 20)
        print(n, "相对 62 地砖差异", diff, "木门占比 %.3f，楼层字样像素 %d" % transition_signals(frame(n)))
    for folder, total, first, last in (("64-next", 32, 8, 32), ("67-enter", 100, 19, 31), ("70-next", 108, 4, 14)):
        signals = []
        for i in range(1, total + 1):
            image = read_image(SAMPLES / folder / f"{i:03}.png")
            assert transition(image) == (first <= i <= last), (folder, i)
            if first <= i <= last:
                assert board(image, lambda _: "40/150") is None, (folder, i)
                signals.append(transition_signals(image))
        doors, titles = zip(*signals)
        print(folder, first, last, f"过场木门占比 {min(doors):.3f}～{max(doors):.3f}，"
              f"楼层字样像素 {min(titles)}～{max(titles)}，全段 {total} 帧核对通过")
    assert not revealed(frame(37), (333, 947)) and not revealed(frame(37), (462, 818))
    assert revealed(frame(40), (333, 947)) and revealed(frame(58), (590, 304))
    assert not cleared(frame(40), (591, 820)) and not cleared(frame(46), (591, 820))
    assert cleared(frame(47), (591, 820))
    assert not picked_up(frame(53), (590, 559)) and picked_up(frame(55), (590, 559))
    assert same_enemies(frame(42), enemy_row(frame(41)))
    for n in (53, 55):
        tile = frame(n)[478:590, 536:644]
        print(n, "束口袋亮边像素", cv2.countNonZero(cv2.inRange(tile, (130, 210, 223), (255, 255, 255))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    verify(args.write)
    probe_pages()
    probe_waits()


if __name__ == "__main__":
    main()

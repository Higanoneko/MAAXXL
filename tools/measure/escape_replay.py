"""密室实拍 + 拒绝实机输入的内存控制器。每个输入恰好推进一帧。"""
from __future__ import annotations

import argparse
from collections import deque
import sys

from tools.measure.escape import ROOT, SAMPLES, frame, recorded_sweep, seven_frames, shot, simulated_energy
from tools.measure.market_replay import DEFAULT_RESOURCE, DelayedPopup, Replay, load_bundle
from tools.pipeline_nodes import load_pipeline, read_json
from tools.pi_input import input_patch
from tools.probe_pipeline import read_frame
from tests.native_agent import registered

NODES = load_pipeline(DEFAULT_RESOURCE / "pipeline")
LIMIT = read_json(ROOT / "assets/interface.json")["option"]["密室逃脱能量上限"]


def balance(index, source):
    image = frame(index).copy()
    image[84:125, 605:689] = frame(source)[84:125, 605:689]
    return image


def only_mob():
    # 保留实际喽啰，遮掉其他可以开的格子，模拟没有可开暗房。
    image = frame(40).copy()
    image[755:1140, 139:396] = frame(40)[241:626, 139:396]
    # 保留刚开的原格，才能在连续消费场景中复核这笔 5 点扣减。
    image[890:1005, 276:390] = frame(40)[890:1005, 276:390]
    return image


def search_before_fight():
    """从左下起，先经过右下、右上、左上。搜完才返回左下重新定位喽啰。"""
    return [*(balance(n, 40) for n in (10, 15, 16)), only_mob()]


def full_run(*, fifty=False):
    """还原本次 40 点的操作，插入全层找格。到 50 点的额外两格仅在内存里模拟。"""
    def opening(number):
        folder = SAMPLES / ("52-auto-frames" if number == 52 else "57-run-frames")
        return [folder / "005-EscapeOpen.png", folder / "006-EscapeReward.png"]

    saved = SAMPLES / "57-run-frames"
    _, last = recorded_sweep()
    # 为还原先拾袋的实测顺序，这一帧把袋子左侧的空格替换成未解锁区域。
    bag = frame(53).copy()
    bag[350:1140, 140:530] = frame(16)[350:1140, 140:530]
    sequence = [shot(38), shot(39), only_mob(), *search_before_fight(), shot(41), shot(42), shot(45), shot(47),
                shot(48), shot(49), shot(50), *opening(52), bag, shot(55), *opening(57),
                saved / "008-EscapeScan.png", saved / "010-EscapeOpen.png", saved / "011-EscapeReward.png",
                shot(58)]
    if not fifty:
        return [*sequence, *last[1:]]
    # 第七、八格使用 60 号实拍中的同一块已开地砖，模拟扣至 5 再到 0。
    source = read_frame(SAMPLES / "60-final-frames/008-EscapeScan.png")
    after = source.copy()
    # 007 是回执，亮框尚未全部出现。按 008 的真实下一次选格画面续接。
    sequence.extend([last[1], last[2], source])
    for x, y, remaining in ((462, 304, 5), (333, 433, 0)):
        prompt = frame(38).copy()
        prompt[88:119, 605:687] = after[88:119, 605:687]
        after[y-55:y+55, x-55:x+55] = source[378:488, 407:517]
        after[88:119, 605:687] = simulated_energy(53, remaining)[88:119, 605:687]
        sequence.extend([prompt, simulated_energy(39, remaining), after.copy()])
    return sequence


def cutscenes(player):
    """让地图先出现，再放过场。实录播放完以前发生第二个输入都会导致测试失败。"""
    control = player.player
    capture = control.screencap
    title = [read_frame(SAMPLES / f"67-enter/{n:03}.png") for n in (19, 23, 28, 31)]
    lock = [read_frame(SAMPLES / f"64-next/{n:03}.png") for n in (8, 11, 16, 22, 28, 32)]
    for label, start, sequence, expected in (
        ("enter-with-lock", 66, [frame(65), *lock, *title], "EscapeEnter"),
        ("next-with-lock", 62, [frame(63), frame(65), *lock, *title], "EscapeNextFloor"),
        ("next-with-title", 62, [frame(63), *title], "EscapeNextFloor"),
    ):
        pending = deque(sequence)

        def screencap():
            if len(control.inputs) == 1 and pending:
                return pending.popleft()
            return capture()

        # 保留进图与换层的实际稳态等待，仅缩短后续静态地图上的滑动等待。
        patches = input_patch(LIMIT, {"energy": "0"})
        for direction in ("Left", "Right", "Up", "Down"):
            patches["Escape" + direction] = {"post_wait_freezes": 0}
        control.screencap = screencap
        try:
            nodes = player.run(label, "GuildExplore", [shot(65), *(balance(n, 62) for n in (37, 16, 15))],
                               patches, start=shot(start))
        finally:
            control.screencap = capture
        assert not pending and nodes.count(expected) == 1 and nodes[-1] == "EscapeDone"
        assert not any(n.startswith("Flow") for n in nodes)
        assert [n for n in nodes if n in ("EscapeLeft", "EscapeRight", "EscapeUp", "EscapeDown")] == [
            "EscapeLeft", "EscapeUp", "EscapeRight"]


def exercise(player):
    def run(label, start, frames, limit, *, success=True, finish="EscapeDone"):
        patches = {key: {"timeout": 1600, "rate_limit": 50, "post_wait_freezes": 0}
                   for key in NODES if key.startswith(("Escape", "GuildExplore"))}
        for retry in ("FlowRetryFirst", "FlowRetrySecond"):
            patches[retry] = {"timeout": 600, "rate_limit": 65}
        if limit is not None:
            patches["GuildExplore"].update(input_patch(LIMIT, {"energy": str(limit)})["GuildExplore"])
        nodes = player.run(label, "GuildExplore", frames, patches, start=start, success=success)
        assert not {"GuildEscapeSubmit", "GuildPoolSubmit", "GuildGiftSubmit", "GuildOpenEscape"} & set(nodes)
        if success:
            assert nodes[-1] == finish
        else:
            assert nodes[-1] == "FlowTransitionFailed"
            assert nodes.count("FlowRetryFirst") == nodes.count("FlowRetrySecond") == 1
            assert not any(n.startswith("FlowReenter") for n in nodes)
        return nodes

    trace, pictures = recorded_sweep()
    cutscenes(player)
    assert run("last-room-full-floor", pictures[0], pictures[1:], 5) == trace
    # #7 实机一层进二层。原测试在战术悬浮球挡住顶边后手动停止。
    # 核对修复版能在第一次横穿顶行后结束，完全不需要多余的向上拖动。
    seven = seven_frames()
    order = (4, 7, 9, 10, 12, 14, 15, 17, 19, 20, 22, *range(24, 57, 2))
    nodes = run("seven-tactical-overlay", seven[0], [seven[i-1] for i in order], 15)
    assert nodes.count("EscapeNextFloor") == 1 and nodes.count("EscapeUp") == 3
    assert nodes.count("EscapeOpen") == nodes.count("EscapeReceipt") == 3 and "EscapeMob" not in nodes
    assert nodes[3:10] == ["EscapeNextFloor", "EscapeArrived", "EscapeScan", "EscapeLeft", "EscapeScan",
                           "EscapeRoom", "EscapeOpen"]
    zero, pictures = recorded_sweep("83-seven-zero")
    assert len(zero) == 37 and zero.count("EscapeUp") == 3 and "EscapeReceipt" not in zero
    assert run("seven-from-home", pictures[0], pictures[1:], 0) == zero
    forward, pictures = recorded_sweep("86-seven-final")
    assert len(forward) == 48 and forward.count("EscapeNextFloor") == forward.count("EscapeOpen") == 1
    assert forward.count("EscapeUp") == 3 and "EscapeMob" not in forward
    assert run("seven-floor-and-room", pictures[0], pictures[1:], 5) == forward
    sequence = run("limit-forty", shot(37), full_run(), 40)
    assert sequence.count("EscapeReceipt") == 8 and sequence.count("EscapeOpen") == 6
    assert sequence.count("EscapeFight") == sequence.count("EscapeBag") == 1
    end = len(trace) - trace.index("EscapeRight")
    assert sequence[-end:] == trace[-end:]
    # 起始有下一层和喽啰。下一层首屏只有喽啰，左侧还有暗房。默认 50 点。
    sequence = run("default-fifty", shot(22), [shot(21), shot(37), *full_run(fifty=True)], None)
    assert sequence[3:10] == ["EscapeNextFloor", "EscapeArrived", "EscapeScan", "EscapeLeft", "EscapeScan",
                             "EscapeRoom", "EscapeOpen"]
    assert sequence.count("EscapeOpen") == 8 and sequence.count("EscapeReceipt") == 10
    assert sequence.count("EscapeFight") == sequence.count("EscapeBag") == 1
    assert sequence[-3:] == ["EscapeReceipt", "EscapeScan", "EscapeDone"]
    assert player.records["default-fifty"]["inputs"][0] == (360, 1211)
    home, = (SAMPLES.parent / "wishes-20270101").glob("36-*.png")
    # 探图本身停在当前层。后续需要主页的任务仍可通过公用导航离开地图。
    nav = player.run("leave-map", "CheckHomepage_Template", [home], start=shot(61))
    assert nav == ["CheckHomepage_Template", "NavGoHome", "AtHomepage_Template"]
    lobby = SAMPLES.parent / "guild-20261229/16-return.png"
    nodes = run("preparation", home, [lobby], 40, finish="EscapeInactive")
    assert "EscapeEnter" not in nodes and "EscapeLobby" in nodes
    # 只替换后续扫描三张边界图的余额，原 37-40 为真实相邻帧。
    sweep = [balance(n, 40) for n in (10, 15, 16)]
    # 模拟公会成员在选格与点击之间解锁下一层。旧选择必须失效，新目标还需二次确认。
    unlocked = frame(37).copy()
    unlocked[1180:1245, 270:450] = frame(22)[1180:1245, 270:450]
    nodes = run("late-next-floor", shot(21), [
        DelayedPopup(shot(37), unlocked), shot(21), shot(37), shot(38), shot(39), shot(40), *sweep,
    ], 5)
    assert nodes[3:9] == ["EscapeLeft", "EscapeScan", "EscapeChanged", "EscapeScan", "EscapeNextFloor", "EscapeArrived"]
    assert nodes.count("EscapeNextFloor") == nodes.count("EscapeRoom") == 1
    nodes = run("reveal", shot(37), [shot(38), shot(39), shot(40), *sweep], 5)
    assert nodes.count("EscapeOpen") == nodes.count("EscapeReceipt") == 1
    assert player.records["reveal"]["inputs"][0] == (333, 947)
    sweep = [balance(n, 47) for n in (10, 15, 16)]
    mob = only_mob()
    nodes = run("fight", mob, [*search_before_fight(), shot(41), shot(42), shot(45), shot(47), *sweep], 10)
    assert nodes.count("EscapeFight") == nodes.count("EscapeReceipt") == 1
    assert player.records["fight"]["inputs"][4:8] == [(591, 820), (402, 922), (405, 1211), (29, 1212)]
    assert [n for n in nodes[3:12] if n != "EscapeScan"] == [
        "EscapeRight", "EscapeUp", "EscapeLeft", "EscapeDown", "EscapeMob"]
    # #8 从主页进图，实际能量为 0。地图上有可开格和喽啰也没有任何输入。
    empty, frames = recorded_sweep("92-eight-empty")
    assert empty[-3:] == ["EscapeMapLoaded", "EscapeScan", "EscapeDone"] and len(frames) == 3
    assert run("empty-from-home", frames[0], frames[1:], None) == empty
    for label, first in (("empty-map", shot(91)), ("empty-next-floor", simulated_energy(22, 0)),
                         ("empty-free-bag", simulated_energy(53, 0))):
        assert run(label, first, [], None) == ["GuildExplore", "EscapeMapLoaded", "EscapeScan", "EscapeDone"]
        assert not player.records[label]["inputs"]
    # 最后一格露出亮袋、最后一战解锁暗房，都须先核对回执，随后直接收尾。
    saved = SAMPLES / "52-auto-frames"
    prompt = simulated_energy(38, 5)
    reward = simulated_energy(39, 0)
    nodes = run("zero-after-opening", simulated_energy(51, 5), [prompt, reward, simulated_energy(53, 0)], 50)
    assert nodes[-5:] == ["EscapeOpen", "EscapeReward", "EscapeReceipt", "EscapeScan", "EscapeDone"]
    assert not {"EscapeBag", "EscapeMob"} & set(nodes)
    approach = [only_mob(), *search_before_fight()]
    for picture in approach:
        picture[84:125, 605:689] = frame(60)[84:125, 605:689]
    nodes = run("zero-after-fight", approach[0], [
        *approach[1:], balance(41, 60), balance(42, 60), simulated_energy(45, 0), simulated_energy(47, 0),
    ], 50)
    assert nodes[-5:] == ["EscapeFight", "EscapeVictory", "EscapeReceipt", "EscapeScan", "EscapeDone"]
    nodes = run("free-only", home, [shot(20), shot(21), shot(37), shot(16), shot(15)], 0)
    assert not {"EscapeOpen", "EscapePreview", "EscapeFight"} & set(nodes)
    sweep = [balance(n, 55) for n in (10, 15, 16)]
    nodes = run("bag-with-zero-limit", shot(53), [shot(55), *sweep], 0)
    assert nodes.count("EscapeBag") == 1 and "EscapeOpen" not in nodes
    nodes = run("room-then-bag", shot(51), [
        saved / "005-EscapeOpen.png", saved / "006-EscapeReward.png",
        shot(53), shot(55), *sweep,
    ], 5)
    assert nodes.count("EscapeBag") == nodes.count("EscapeOpen") == 1
    assert nodes.count("EscapeReceipt") == 2
    # 57 实机在第二格变石壁后停下。沿用其点击后截图和 58 号地图，验证能收尾。
    saved = SAMPLES / "57-run-frames"
    sweep = [balance(n, 58) for n in (10, 15, 16)]
    nodes = run("altar-then-wall", shot(56), [
        saved / "005-EscapeOpen.png", saved / "006-EscapeReward.png", saved / "008-EscapeScan.png",
        saved / "010-EscapeOpen.png", saved / "011-EscapeReward.png", shot(58), *sweep,
    ], 10)
    assert nodes.count("EscapeOpen") == nodes.count("EscapeReceipt") == 2
    assert "EscapeBag" not in nodes and "EscapePreview" not in nodes
    rejected(run, mob)


def rejected(run, mob):
    """在实拍上只替换要核对的区域。每次失败都要复查后继，输入数不能增加。"""
    def mask(number, y, x):
        image = frame(number).copy()
        image[slice(*y), slice(*x)] = 0
        return image

    for n in (38, 41, 42, 71):
        nodes = run(f"orphan-panel-{n}", shot(n), [], 40, success=False)
        assert not {"EscapeOpen", "EscapePreview", "EscapeFight"} & set(nodes)

    for label, path in (("lock", "64-next/016.png"), ("title", "67-enter/023.png")):
        run(label + "-on-entry", SAMPLES / path, [], 50, success=False)
        nodes = run(label + "-on-change", shot(62), [SAMPLES / path], 50, success=False)
        assert nodes.count("EscapeNextFloor") == 1 and "EscapeArrived" not in nodes
    for label, stale in (("same-layer", shot(63)), ("debit-on-switch", shot(21))):
        nodes = run(label, shot(62), [stale], 50, success=False)
        assert nodes.count("EscapeNextFloor") == 1 and "EscapeArrived" not in nodes

    for label, prompt in (
        ("wrong-quote", mask(38, (580, 616), (378, 394))),
        ("wrong-open-price", mask(38, (666, 694), (465, 488))),
        ("stale-balance", balance(38, 40)),
    ):
        nodes = run(label, shot(37), [prompt], 5, success=False)
        assert "EscapeOpen" not in nodes
    for label, frames in (
        ("lost-open", [shot(38), shot(38)]),
        ("wrong-debit", [shot(38), shot(39), balance(40, 47)]),
        ("unexpected-zero", [shot(38), shot(39), simulated_energy(40, 0)]),
        ("unopened", [shot(38), shot(39), balance(37, 40)]),
    ):
        nodes = run(label, shot(37), frames, 5, success=False)
        assert nodes.count("EscapeOpen") == 1 and "EscapeReceipt" not in nodes
    for label, after in (("unclaimed", shot(53)), ("charged", balance(55, 58))):
        nodes = run(label, shot(53), [after], 0, success=False)
        assert nodes.count("EscapeBag") == 1 and "EscapeReceipt" not in nodes
    # 头目形状取自游戏内规则页，替换掉唯一授权的喽啰图。
    impostor = frame(41).copy()
    impostor[327:437, 313:407] = frame(2)[538:648, 152:246]
    for label, panel in (("not-a-minion", impostor), ("wrong-mob-price", mask(41, (867, 892), (461, 493)))):
        nodes = run(label, mob, [*search_before_fight(), panel], 10, success=False)
        assert "EscapePreview" not in nodes
    other = frame(42).copy()
    other[491:604, 80:193] = frame(42)[491:604, 192:305]
    for label, team in (("enemy-changed", other), ("wrong-team-price", mask(42, (1200, 1222), (400, 428)))):
        nodes = run(label, mob, [*search_before_fight(), shot(41), team], 10, success=False)
        assert nodes.count("EscapePreview") == 1 and "EscapeFight" not in nodes
    nodes = run("lost-fight", mob, [*search_before_fight(), shot(41), shot(42), shot(42)], 10, success=False)
    assert nodes.count("EscapeFight") == 1 and "EscapeVictory" not in nodes
    for label, returned in (("flag-falling", shot(46)), ("same-mob", balance(40, 47))):
        nodes = run(label, mob, [*search_before_fight(), shot(41), shot(42), shot(45), returned], 10, success=False)
        assert nodes.count("EscapeFight") == 1 and "EscapeReceipt" not in nodes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / "tools"))
    resource = load_bundle(DEFAULT_RESOURCE)
    with registered(resource, args.agent):
        exercise(Replay(resource=resource, initial=shot(37)))

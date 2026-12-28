"""在内存里复核不同在岗数、翻页重排和一键部分成功后的总量。无游戏连接及账号写入。"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

from work.dispatch import Dispatch
from work.offers import Prize, Requirement, STICKER, TICKETS
from work.planner import plan
from work.vision import TeamInfo, WorkRow


def exercise(total: int, running: int, limit: int, *, quick: bool, partial: bool = False,
             spread: bool = False) -> dict:
    """所有轮次由生产 Dispatch 规划。模拟器只负责滑动、编队和提交后列表的变动。"""
    if not 0 <= running <= total or total < 1:
        raise ValueError("输入的在岗数或总数无效")
    notes = []
    state = Dispatch(limit, notes.append, quick=quick)
    # 靠后的条目优先，迫使逐项模式向下找。每次提交后让剩余任务移位。
    rewards = (*TICKETS, STICKER, "金铃铛", "银铃铛", None, None)

    def reward(i):
        return rewards[(i if spread else -i-1) % len(rewards)]

    board = [WorkRow(str(i), 0, "running" if i < running else "available",
                     reward(i), (552, 0), 226) for i in range(total)]
    starts = list(range(0, max(0, total - 5), 3)) + [max(0, total - 5)]
    index = 0
    count: Counter[str] = Counter()
    full_previews = 0
    selected_keys = []

    def quote(item):
        key = int(item.fingerprint)
        cond = "four" if spread else ("wood", "healer", "four", "any")[key % 4]
        grade = "gold" if item.reward == "金铃铛" else "purple" if item.reward else "blue"
        return TeamInfo(Requirement(cond, 4), 0, None, None, 0, (
            Prize(STICKER, "blue", 100, 1500), Prize(item.reward, grade, 44, 1)))

    observed = set()

    def send(selected):
        nonlocal index
        assert selected and all(board[i].status == "available" for i in selected)
        for i in selected:
            board[i] = replace(board[i], status="running")
        # 重排后由下一轮真实状态判断已派出的数量。
        board.reverse()
        index = 0
        assert sum(item.status == "running" for item in board) <= limit

    for _ in range(500):
        offset = starts[index]
        visible = tuple(replace(r, top=226 + pos * 164, click=(552, 297 + pos * 164))
                        for pos, r in enumerate(board[offset:offset+5]))
        node = state.scan(visible)
        count[node] += 1
        if node == "DispatchUp":
            index = max(0, index - 1)
        elif node == "DispatchDown":
            index = min(len(starts) - 1, index + 1)
        elif node == "WorkAutoMatch":
            candidates = [i for i, row in enumerate(board) if row.status == "available"]
            assert quick and count[node] == 1 and len(candidates) <= limit - state.running
            send(candidates[:1] if partial else candidates)
        elif node == "DispatchOpenRow":
            row = state.row_for_click(visible)
            assert row and row.fingerprint == board[state.target].fingerprint
            key = int(row.fingerprint)
            empty = quote(row)
            observed.add(key)
            route = state.review(empty)
            if route == "DispatchForm":
                count[route] += 1
                full = replace(empty, members=5, base=4 + key % 2, extra=(key + state.sent) % 6, matched=4)
                target = state.review(full)
                count[target] += 1
                assert target == "DispatchSubmit"
                # 仅用空队基础报价、独立重建所有候选，不依赖 Dispatch 的跨轮缓存。
                available = {i: quote(item) for i, item in enumerate(board) if item.status == "available"}
                expected = plan(available, state.limit - state.running)[0]
                assert state.target == expected, (board, state.target, expected)
                selected_keys.append(row.fingerprint)
                full_previews += len(available)
                assert state.arm_receipt(full) and not state.arm_receipt(full)
                send([state.target])
            else:
                assert route == "DispatchLeaveTeam"
                count[route] += 1
        else:
            assert node == ("DispatchFinish" if total >= limit else "DispatchShortfall"), notes
            assert state.running == max(running, min(total, limit))
            assert state.sent == state.running - running and not state.confirming
            assert count["WorkAutoMatch"] == int(quick and running < total <= limit)
            break
    else:
        raise AssertionError("打工规划未收敛")
    return {"total": total, "initial": running, "target": limit, "quick": quick, "partial": partial,
            "running": state.running, "new": state.sent, "exit": node, "operations": dict(count),
            "picked": selected_keys, "exhaustive_previews": full_previews,
            "verified_previews": len(observed), "formations": count["DispatchForm"]}


def scenarios():
    for limit in range(1, 6):
        for active in (0, 2, 5, 6):
            for quick in (False, True):
                yield exercise(10, active, limit, quick=quick)
    for active in (0, 2, 4):
        for partial in (False, True):
            yield exercise(5, active, 5, quick=True, partial=partial)
    for quick in (False, True):
        yield exercise(3, 1, 5, quick=quick)
        yield exercise(13, 0, 5, quick=quick)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spread", action="store_true", help="模拟 13 个四星条件任务，优先奖励分散于首尾")
    args = parser.parse_args()
    for case in ([exercise(13, 0, 5, quick=False, spread=True)] if args.spread else scenarios()):
        print(json.dumps(case))

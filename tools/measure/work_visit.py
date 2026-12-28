"""离线复查自动打工的单次进出、领取顺序、全表在岗数及每笔派遣回执。

输入为 tools/device.py run WorkAuto --frames 的成功报告和同名 -frames 目录。
只读节点命中时保存的帧，不能据此推断两次命中间的动画或等待时长。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools.replay_preset import WORK_NODES, require, work_visits

# 内存控制器只在输入后前进一帧。按一次连续实录分段，不依赖列表长度、顺序和滑动次数。
_LOGIN = {"TapToStart", "RecommendationCheckbox", "RecommendationBack"}
_INPUTS = _LOGIN | {"WorkAutoOpen", "WorkAutoClaim", "QuestCloseReward", "DispatchUp", "DispatchDown",
           "DispatchOpenRow", "DispatchForm", "DispatchLeaveTeam", "DispatchSubmit", "NavReturn"}
_REPLAY_NODES = WORK_NODES | _LOGIN | {"Main", "TaskStartHome", "CheckHomepage_Template", "AtHomepage_Template",
                             "QuestCloseReward", "NavReturn"}


def _record(report: Path):
    data = json.loads(report.read_text(encoding="utf-8-sig"))
    require(data.get("entry") == "WorkAuto" and data["status"] == "succeeded", "仅核对成功打工实录")
    nodes = data["nodes"]
    starts = work_visits(nodes)
    folder = report.with_name(report.stem + "-frames")
    saved = set(data["frames"])

    def path(i):
        name = f"{i+1:03d}-{nodes[i]}.png"
        require(name in saved and "/" not in name and "\\" not in name and (folder / name).is_file(),
                f"未收录 {name}")
        return folder / name

    return data, starts, path


def replay_frames(report: Path) -> tuple[list[str], list[Path]]:
    """生成从主页开始的逐项打工回放。拒绝重试、补帧或缺失记录，保证和实机路径可逐节点比对。"""
    data, _, path = _record(report)
    nodes = data["nodes"]
    require(not data.get("frame_warning") and set(nodes) <= _REPLAY_NODES, "仅支持无缺帧的逐项打工实录")
    require(nodes.count("NavReturn") == 1 and nodes.count("AtHomepage_Template") == 2, "进出打工只允许一次返回")
    require(not set(nodes[nodes.index("WorkAutoOpen"):]).intersection(_LOGIN | {"Main"}),
            "派遣途中不能重进登录分支")
    frames = []
    begin = 0
    for i, name in enumerate(nodes):
        if name not in _INPUTS:
            continue
        # 取决策时看到的稳定行或编队，而非下一次滑动、离队时已经变化的画面。
        observed = [k for k in range(begin, i) if nodes[k] in ("DispatchScan", "DispatchEmpty", "DispatchFilled")]
        require(len(observed) <= 1, f"{name} 前有多次决策，无法还原输入")
        frames.append(path(observed[0] if observed else i))
        begin = i + 1
    frames.append(path(len(nodes) - 1))
    return nodes, frames


def measure_visit(report: Path, target: int = 5) -> dict:
    # 解压包回放只读取帧路径，不能顺便把源码 Agent 加入它的导入路径。
    from tools.measure.work_dispatch import read, vision
    from work.dispatch import Dispatch, batch_receipt, verify_receipt
    from work.offers import STICKER, TICKETS, expected

    data, starts, path = _record(report)
    nodes = data["nodes"]

    def frame(i):
        return read(path(i))

    # 每次提交前后的第一轮全表独立重读。对照首次保存的内容样本，不能让计时或重排改变身份。
    rounds = []
    first = None
    previous = ()
    for start, stop in zip(starts, [*starts[1:], nodes.index("DispatchFinish")]):
        scan = Dispatch(target, lambda _: None)
        if first is not None:
            scan.samples, scan.aliases = first.samples.copy(), first.aliases.copy()
        else:
            first = scan
        for i in range(start + 1, stop):
            if nodes[i] != "DispatchScan":
                continue
            image = frame(i)
            rows = vision.read_rows(image)
            scan.trailing_partial = vision.has_trailing_partial(image, rows)
            scan.scan(rows)
            if scan.board:
                break
        current = scan.board
        require(current, "缺少从顶部到底部的完整列表")
        item = {"rows": len(current), "running": scan.running, "after": nodes[start]}
        if nodes[start] == "DispatchSubmit":
            team = vision.read_team(frame(start))
            require(team is not None and team.eligible, "派遣时无法确认队员或加成")
            before = vision.read_team(frame(start - 3)) if nodes[start-3:start] == [
                "DispatchEmpty", "DispatchForm", "DispatchFilled"] else None
            require(before is not None and team.matches_empty(before), "提交内容与空队不符")
            require(vision.read_team(frame(start-1)) == team, "编队与提交复核内容不符")
            require(any(row.reward == team.reward and verify_receipt(previous, current, index)
                        for index, row in enumerate(previous)), "没有对应的单笔派遣回执")
            item.update(reward=team.reward, base=team.base, extra=team.extra, members=team.members,
                        condition=team.need.kind, matched=team.matched, needed=team.need.count,
                        grade=team.prizes[1].grade, amount=team.prizes[1].amount,
                        initial_chance=before.prizes[1].chance, final_chance=team.prizes[1].chance,
                        visible_expected_hundredths={k: expected(team.prizes, k) for k in (*TICKETS, STICKER)})
        elif nodes[start] == "WorkAutoConfirm":
            item["batch"] = batch_receipt(previous, current, target - rounds[-1]["running"])
        rounds.append(item)
        previous = current
    if rounds:
        require(rounds[-1]["running"] == max(target, rounds[0]["running"]), "最终在岗数不符")
    return {"record": report.name, "elapsed": data.get("elapsed"), "visits": nodes.count("WorkAutoOpen"),
            "claim": "WorkAutoClaim" in nodes, "empty_views": nodes.count("DispatchEmpty"),
            "formations": nodes.count("DispatchForm"), "target": target, "rounds": rounds,
            "new": rounds[-1]["running"] - rounds[0]["running"] if rounds else 0,
            "cleared": not rounds, "submitted": len(starts[1:])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--target", type=int, choices=range(1, 6), default=5)
    args = parser.parse_args()
    print(json.dumps(measure_visit(args.report, args.target), ensure_ascii=False, indent=2))

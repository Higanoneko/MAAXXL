"""离线复查自动打工的单次进出、领取顺序、全表在岗数及每笔派遣回执。

输入为 tools/device.py run WorkAuto --frames 的成功报告和同名 -frames 目录。
只读节点命中时保存的帧，不能据此推断两次命中间的动画或等待时长。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools.paths import EVIDENCE
from tools.replay.policy import WORK_NODES, require
from tools.replay.reports import work_visits

# 内存控制器只在输入后前进一帧。按一次连续实录分段，不依赖列表长度、顺序和滑动次数。
_LOGIN = {"TapToStart", "RecommendationCheckbox", "RecommendationBack"}
_RETIRED = ("WorkQuotaLevel", "WorkQuotaClose")
_QUOTA_INPUTS = {"WorkQuotaMall", "WorkQuotaTab", "WorkQuotaBack", *_RETIRED}
_INPUTS = _LOGIN | _QUOTA_INPUTS | {"WorkAutoOpen", "WorkAutoClaim", "QuestCloseReward", "DispatchUp", "DispatchDown",
           "DispatchOpenRow", "DispatchForm", "DispatchLeaveTeam", "DispatchSubmit", "NavReturn",
           "DispatchPickOpen", "DispatchPickMore", "DispatchPickTop", "DispatchPickMember",
           "DispatchPickConfirm", "DispatchPickCancel"}
_REPLAY_NODES = WORK_NODES | set(_RETIRED) | _LOGIN | {"Main", "TaskStartHome", "CheckHomepage_Template", "AtHomepage_Template",
                             "QuestCloseReward", "NavReturn"}


def _record(report: Path):
    data = json.loads(report.read_text(encoding="utf-8-sig"))
    require(data.get("entry") == "WorkAuto" and data["status"] == "succeeded", "仅核对成功打工实录")
    nodes = data["nodes"]
    # 历史录制可包含等级弹窗。仅归档读取器允许该对动作，正式 Pipeline 和验收规则不接受。
    indices = list(range(len(nodes)))
    if set(_RETIRED).intersection(nodes):
        pos = nodes.index("WorkAutoOpen") + 1
        require(tuple(nodes[pos:pos+2]) == _RETIRED and nodes[pos+2] == "WorkAutoInspect"
                and nodes.count("WorkQuotaBack") == 1, "旧版额度动作顺序不符")
        del indices[pos:pos+2]
    starts = [indices[i] for i in work_visits([nodes[i] for i in indices])]
    folder = report.with_name(report.stem + "-frames")
    saved = set(data["frames"])

    def path(i):
        name = f"{i+1:03d}-{nodes[i]}.png"
        require(name in saved and "/" not in name and "\\" not in name and (folder / name).is_file(),
                f"未收录 {name}")
        return folder / name

    return data, starts, path


def replay_frames(report: Path) -> tuple[list[str], list[Path]]:
    """生成包含起点回家和可选额度识别的逐项打工回放。拒绝重试、补帧或缺失记录，保证和实机路径可逐节点比对。"""
    data, _, path = _record(report)
    nodes = data["nodes"]
    require(not data.get("frame_warning") and set(nodes) <= _REPLAY_NODES, "仅支持无缺帧的逐项打工实录")
    require(nodes[nodes.index("WorkAutoOpen"):].count("NavReturn") == 1
            and nodes.count("AtHomepage_Template") == 2, "进入打工后只允许一次返回")
    require(not set(nodes[nodes.index("WorkAutoOpen"):]).intersection(_LOGIN | {"Main"}),
            "派遣途中不能重进登录分支")
    frames = []
    begin = 0
    for i, name in enumerate(nodes):
        if name not in _INPUTS:
            continue
        # 取决策时看到的稳定行或编队，而非下一次滑动、离队时已经变化的画面。
        observed = [k for k in range(begin, i) if nodes[k] in ("DispatchScan", "DispatchEmpty", "DispatchFilled", "DispatchPickRead")]
        require(len(observed) <= 1, f"{name} 前有多次决策，无法还原输入")
        frames.append(path(observed[0] if observed else i))
        begin = i + 1
    frames.append(path(len(nodes) - 1))
    return nodes, frames


def with_empty_visits(frames, visits):
    """按实录中的行顺序插入只读详情和原窗口，列表帧不会因这次返回被当作判底。"""
    out = []
    for i, page in enumerate(frames):
        out.append(page)
        for detail in visits.get(i, ()):
            out.extend((detail, page))
    return out


def empty_frames(directory, *ids):
    return [directory / f"{n:03}-DispatchEmpty.png" for n in ids]


def current_frames(report: Path) -> tuple[list[str], list[Path], bool]:
    """把旧入口录像投影到当前路径。已满额旧录像按同批次的空队证据补齐前几屏的预读。"""
    names, frames = replay_frames(report)
    removed = [i for i, name in enumerate(n for n in names if n in _INPUTS) if name in _RETIRED]
    if removed:
        require(len(removed) == 2, "历史等级点击缺失")
        names = [name for name in names if name not in _RETIRED]
        frames = [frame for i, frame in enumerate(frames) if i not in removed]
    visits = {}
    if report.name == "81-readonly-six.json":
        folder = EVIDENCE / "guild-20261229/38-work-half-frames"
        visits = {5: empty_frames(folder, 72, 76, 58, 50, 32)}
    elif report.name == "43-work-single-visit.json":
        folder = report.parent / "44-work-claim-and-fill-frames"
        visits = {2: empty_frames(folder, 29, 35, 41, 47, 53), 3: empty_frames(folder, 61, 67, 73),
                  4: empty_frames(folder, 81)}
    for i in sorted(visits, reverse=True):
        require("DispatchScan" in frames[i].stem, "投影缺少原始列表")
        at = [k for k, n in enumerate(names) if n in _INPUTS][i]
        require(names[at] == "DispatchDown", "只能在首次扫描下滑前访问详情")
        names[at:at] = ["DispatchOpenRow", "DispatchEmpty", "DispatchLeaveTeam", "DispatchScan"] * len(visits[i])
    return names, with_empty_visits(frames, visits), bool(removed or visits)


def basic_quota_frames() -> list[Path]:
    """未开通商务护照的实拍。按商城、月卡、返回三个输入分段，使用等待后落位的一帧。"""
    visit = EVIDENCE / "stability-20261230/27-pass-read-only-frames"
    return [visit / name for name in ("002-WorkQuotaMall.png", "003-WorkQuotaTab.png", "005-WorkQuotaBack.png")]


def basic_handover_frames() -> list[Path]:
    """未开通月卡，领两份报酬后仍有三项在岗。保留首轮扫表，省略旧版本的补派过程。"""
    _, frames, retired = current_frames(EVIDENCE / "routines-20261228/44-work-claim-and-fill.json")
    require(not retired and frames[0].stem == "005-WorkAutoOpen" and frames[8].stem == "021-DispatchScan",
            "领取实录帧序已变化")
    folder = frames[0].parent
    visits = {4: empty_frames(folder, 29, 35, 41, 47, 53), 5: empty_frames(folder, 61, 67, 73)}
    return [*basic_quota_frames(), *with_empty_visits(frames[:9], visits), frames[-1]]


def measure_visit(report: Path, target: int = 5) -> dict:
    # 解压包回放只读取帧路径，不能顺便把源码 Agent 加入它的导入路径。
    from tools.measure.work_dispatch import read, vision
    from work.dispatch import Dispatch, batch_receipt, local_receipt, verify_receipt

    data, starts, path = _record(report)
    nodes = data["nodes"]

    def frame(i):
        return read(path(i))

    def empty_index(step):
        return next((i for i in range(step - 1, -1, -1)
                     if nodes[i] in ("DispatchEmpty", "DispatchScan", "DispatchSubmit")), -1)

    def receipt(scan, board, step):
        # 从独立保存的前后两帧反推唯一变更行，不依赖执行器日志声明的行号。
        empty = empty_index(step)
        if (empty < 2 or nodes[empty-2:empty+1] != ["DispatchScan", "DispatchOpenRow", "DispatchEmpty"]
                or nodes[step-1:step+2] != ["DispatchFilled", "DispatchSubmit", "DispatchScan"]):
            return None
        before = vision.read_rows(frame(empty - 2))
        after = vision.read_rows(frame(step + 1))
        if not before or len(before) != len(after) or any(
                abs(a.top - b.top) > 3 for a, b in zip(before, after, strict=True)):
            return None
        scan.board = board
        try:
            old, new = scan._page(before), scan._page(after)
        finally:
            scan.board = ()
        changes = [(i, updated) for i in range(len(board))
                   if (updated := local_receipt(board, old, new, i)) is not None]
        return changes[0] if len(changes) == 1 else None

    # 初次建表或同窗无法核实时，独立重读完整列表。所有窗口只使用首次记录的内容参照。
    rounds = []
    first = None
    previous = ()
    for start, stop in zip(starts, [*starts[1:], nodes.index("DispatchFinish")]):
        # 独立复核列表时不触发空队预读。详情返回帧不是翻页证据。
        scan = Dispatch(target, lambda _: None, quick=True)
        if first is not None:
            scan.samples, scan.aliases = first.samples.copy(), first.aliases.copy()
        else:
            first = scan
        local = receipt(scan, previous, start) if nodes[start] == "DispatchSubmit" else None
        if local:
            index, scan.board = local
        else:
            for i in range(start + 1, stop):
                if nodes[i] != "DispatchScan" or nodes[i-1] == "DispatchLeaveTeam":
                    continue
                image = frame(i)
                rows = vision.read_rows(image)
                scan.trailing_partial = vision.has_trailing_partial(image, rows)
                scan.tail = vision.trailing_sample(image, rows)
                scan.scan(rows)
                if scan.board:
                    break
        current = scan.board
        require(current, "缺少从顶部到底部的完整列表")
        item = {"rows": len(current), "running": scan.running, "after": nodes[start]}
        if nodes[start] == "DispatchSubmit":
            team = vision.read_team(frame(start))
            require(team is not None and team.eligible, "派遣时无法确认队员或加成")
            empty = empty_index(start)
            require(empty >= 2 and nodes[empty] == "DispatchEmpty", "缺少派遣前的空队证明")
            before = vision.read_team(frame(empty))
            steps = nodes[empty:start]
            if "DispatchPickConfirm" in steps:
                from work.picker_vision import available, picker_page, seated
                from work.readouts import condition_color

                selected = []
                require(steps.count("DispatchPickOpen") == steps.count("DispatchPickConfirm") == 1
                        and steps[-2:] == ["DispatchPickConfirm", "DispatchFilled"]
                        and "DispatchForm" not in steps, "选人确认不得与系统编队混用")
                for i in range(empty + 1, start - 1):
                    if nodes[i] != "DispatchPickMember":
                        continue
                    prior, after = frame(i), frame(i+1)
                    require(picker_page(prior) and picker_page(after) and seated(prior, tuple(selected)),
                            "选人动作前后不是同一编队")
                    additions = [c for c in available(prior) if seated(after, (*selected, c))]
                    if not additions and seated(after, tuple(selected)):
                        continue  # 点击未送达，不计为入队
                    require(len(additions) == 1, "无法唯一确定选入的卡")
                    selected.append(additions[0])
                require(len(selected) == team.members and seated(frame(start), tuple(selected), detail=True)
                        and condition_color(frame(start-2), -315) is True,
                        "选人名单、绿字或最终回执不一致")
                item.update(mode="picker", member_clicks=steps.count("DispatchPickMember"),
                            scrolls=steps.count("DispatchPickMore") + steps.count("DispatchPickTop"))
            else:
                require(steps[-2:] == ["DispatchForm", "DispatchFilled"], "缺少编队复核")
                item["mode"] = "system"
            require(before is not None and team.matches_empty(before), "提交内容与空队不符")
            require(vision.read_team(frame(start-1)) == team, "编队与提交复核内容不符")
            possible = [index] if local else list(range(len(previous)))
            require(any(previous[i].reward == team.reward and verify_receipt(previous, current, i)
                        for i in possible), "没有对应的单笔派遣回执")
            if local:
                item["verified_row"] = index + 1
            item.update(reward=team.reward, base=team.base, extra=team.extra, members=team.members,
                        green=team.green, paired=team.paired,
                        condition=team.need.kind, matched=team.matched, needed=team.need.count,
                        grade=team.prizes[1].grade, amount=team.prizes[1].amount,
                        initial_chance=before.prizes[1].chance, final_chance=team.prizes[1].chance)
        elif nodes[start] == "WorkAutoConfirm":
            item["batch"] = batch_receipt(previous, current, target - rounds[-1]["running"])
        rounds.append(item)
        previous = current
    if rounds:
        require(rounds[-1]["running"] == max(target, rounds[0]["running"]), "最终在岗数不符")
    return {"record": report.name, "elapsed": data.get("elapsed"), "visits": nodes.count("WorkAutoOpen"),
            "claim": "WorkAutoClaim" in nodes, "empty_views": nodes.count("DispatchEmpty"),
            "formations": nodes.count("DispatchForm") + nodes.count("DispatchPickConfirm"),
            "target": target, "rounds": rounds,
            "new": rounds[-1]["running"] - rounds[0]["running"] if rounds else 0,
            "cleared": not rounds, "submitted": len(starts[1:])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--target", type=int, choices=range(1, 7), default=5)
    args = parser.parse_args()
    print(json.dumps(measure_visit(args.report, args.target), ensure_ascii=False, indent=2))

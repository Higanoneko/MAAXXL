r"""开发专用的三套受限回放，与客户端首次启动的四个队列相互独立。默认离线打印计划，不发现设备。

    .venv\Scripts\python.exe -X utf8 tools/replay_preset.py 免费日常
    .venv\Scripts\python.exe -X utf8 tools/replay_preset.py 扩展日常
    .venv\Scripts\python.exe -X utf8 tools/replay_preset.py 市集仅领免费 --execute --address 127.0.0.1:16384

实跑前请核对设备与当前账号。默认在 debug/ 下新建 JSON 报告，可用 --report 指定新文件。
每项使用独立 device.py run 进程。仅支持当前 PI 的选项形态，不接受外部覆盖。
--frames <新目录> 可选，按任务保存命中节点的识别帧及结束截图，默认不留图。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))

from tools.check_interface_i18n import LANGUAGE_FILES
from tools.pipeline_nodes import load_pipeline, read_json, unique
from tools.replay.guards import check_actions
from tools.replay.policy import BLOCKED_NODES, EXTRA_ENTRIES, SESSION_CLAIMS, WORK_NODES, fields, require
from tools.replay.reports import reward_summary, work_visits

ASSETS = ROOT / "assets"
MARKET = "每日市集购物"
ENERGY = "体力领取方式"
SESSION = "培欲处理"
SESSION_ROOMS = {"只领取": None, **{label + "抽一次": slot for slot, label in
                                 enumerate(("自动选舱", "第一间", "第二间", "第三间"))}}
MODES = {"掷骰 20～180": True, "固定 50": False}
SWITCHES = {"购买打折商品": "buy_discount", "购买金币商品": "buy_coin"}
LISTS = {"打折商品": "discount", "金币商品": "coin"}
ENTRIES = {
    "启动与登录": "Startup",
    "领取邮件": "CheckHomepage_Mail",
    "领取体力": "CheckHomepage_Energy",
    "每日免费单抽": "CheckHomepage_Gacha",
    MARKET: "DailyMarket",
    "日常培欲": "SessionDaily",
    "领取奖励": "QuestRewards",
}
AFTER_MARKET = list(ENTRIES).index(MARKET) + 1
PRESETS = {
    "免费日常": list(ENTRIES),
    "市集仅领免费": [MARKET],
    "扩展日常": [*list(ENTRIES)[:AFTER_MARKET], *EXTRA_ENTRIES, *list(ENTRIES)[AFTER_MARKET:]],
}
OPTIONS = {"领取体力": {ENERGY}, "日常培欲": {SESSION},
           "自动打工": {"派遣数量"}, MARKET: {*SWITCHES, *LISTS}}


def replay_presets() -> list[dict]:
    """不从用户队列继承消费、派遣、关机或刷新动作。扩展回放仍会捐赠和派遣。"""
    restricted = {
        "领取体力": {ENERGY: "掷骰 20～180"},
        MARKET: {key: "No" for key in SWITCHES},
        "日常培欲": {SESSION: "只领取"},
    }
    return [
        {"name": name, "task": [
            {"name": key, "option": dict(restricted[key])} if key in restricted else {"name": key}
            for key in steps
        ]}
        for name, steps in PRESETS.items()
    ]


def expected_patch(option: str, case: str, pool: list[str]) -> dict:
    if option == SESSION:
        require(case in SESSION_ROOMS, f"未知培欲选项 {case}")
        room = SESSION_ROOMS[case]
        if room is None:
            return {"SessionPlanBegin": {"enabled": False, "attach": {"room": 0}},
                    "SessionDailyExchange": {"enabled": False}}
        return {"SessionPlanBegin": {"enabled": True, "attach": {"room": room}}}
    if option == "计算最优打工方案":
        require(case in ("Yes", "No"), "未知派遣方式")
        return {"WorkAuto": {"attach": {"quick": case == "No"}}, "WorkAutoMatch": {"enabled": False},
                "WorkAutoConfirm": {"enabled": False}}
    if option == "派遣数量":
        if case == "打工列表上限的一半":
            return {"WorkQuotaStart": {"enabled": True},
                    "WorkDispatch": {"attach": {"limit": "half"}}}
        require(case == "全打工" or bool(re.fullmatch(r"在岗 [1-6] 项", case)), "在岗目标无效")
        return {"WorkQuotaStart": {"enabled": False},
                "WorkDispatch": {"attach": {"limit": "all" if case == "全打工" else int(case.split()[1])}}}
    if option == ENERGY:
        require(case in MODES, f"未知体力选项 {case}")
        return {name: {"enabled": MODES[case] == is_roll} for name, is_roll in (
            ("RollSausageEnergy", True), ("ClickGetEnergy", False),
        )}
    if option in SWITCHES:
        require(case in ("Yes", "No"), f"未知购买选项 {case}")
        attach = {SWITCHES[option]: case == "Yes"}
    else:
        require(case in pool, f"未知商品 {case}")
        attach = {f"pick_{LISTS[option]}_{case}": True}
    return {"DailyMarketConfig": {"attach": attach}}


def resolve_option(key: str, definition: dict, explicit: dict, pool: list[str]) -> tuple:
    fields(definition, {"type", "label", "description", "default_case", "cases"}, key)
    kind = "checkbox" if key in LISTS else "switch" if key in SWITCHES or key == "计算最优打工方案" else "select"
    require(definition["type"] == kind, f"{key} 类型不符")
    cases = unique((case["name"], case) for case in definition["cases"])
    for name, case in cases.items():
        allowed = {"name", "label", "pipeline_override"}
        if key in LISTS:
            allowed.add("icon")
        if key == "派遣数量":
            allowed.add("option")
            switch = "全打工一键派遣" if name == "全打工" else "计算最优打工方案"
            require(case.get("option") == [switch], "打工策略选项绑定错误")
        if key == SESSION and name != "只领取":
            allowed.add("option")
            require(case.get("option") == ["日常用券兑换"], "用券选项改变")
        fields(case, allowed, f"{key}/{name}")
        expected = expected_patch(key, name, pool)
        # JSON 里 0/1 和 false/true 是不同类型，不能用 Python 的字典相等代替。
        require(json.dumps(case["pipeline_override"], sort_keys=True) == json.dumps(expected, sort_keys=True),
                f"{key}/{name} 含未知覆盖")
    default = definition["default_case"]
    selected = explicit.get(key, default)
    for value in (default, selected):
        values = value if kind == "checkbox" else [value]
        require(isinstance(values, list) and all(isinstance(v, str) and v in cases for v in values)
                and len(set(values)) == len(values), f"{key} 选项值无效")
    if key in ("计算最优打工方案", "派遣数量"):
        expected = "Yes" if key == "计算最优打工方案" else "打工列表上限的一半"
        require(selected == default == expected, "扩展日常默认按两班优化，逐项核实打工")
    if key in SWITCHES:
        require(explicit.get(key) == "No", f"{key} 未明确关闭，拒绝回放")
    if key == SESSION:
        require(explicit.get(key) == "只领取", "免费预设必须明确选择只领取，不使用 XP 卡机会")
    chosen = selected if kind == "checkbox" else [selected]
    return selected, [c["pipeline_override"] for n, c in cases.items() if n in chosen]


def plan_step(item: dict, task: dict, options: dict, pool: list[str]) -> dict:
    name = item["name"]
    fields(item, {"name", "enabled", "option"}, name)
    allowed = {"name", "entry", "doc", "label", "description", "default_check", "option", "group"}
    fields(task, allowed, name)
    require(task["entry"] == (ENTRIES | EXTRA_ENTRIES)[name], f"{name} 入口不符")
    keys = task.get("option", [])
    require(isinstance(keys, list) and len(keys) == len(set(keys)) and set(keys) == OPTIONS.get(name, set()),
            f"{name} 绑定了未知选项或缺少选项")
    if name == "自动打工":
        # 只有默认半数分支可用于扩展日常。下方校验会同时验证父项和一键开关。
        keys = [*keys, "计算最优打工方案"]
    explicit = item.get("option", {})
    fields(explicit, set(keys), name)
    selected, override, attach = {}, {}, {}
    for key in keys:
        selected[key], patches = resolve_option(key, options[key], explicit, pool)
        for patch in patches:
            if key in (ENERGY, SESSION, "派遣数量", "计算最优打工方案"):
                override.update(patch)
            else:
                attach.update(patch["DailyMarketConfig"]["attach"])
    # 即使当前任务无市集选项，也无条件关闭付费购买。
    override["DailyMarketConfig"] = {"attach": {**attach, "buy_discount": False, "buy_coin": False}}
    return {"name": name, "entry": task["entry"], "options": selected, "override": override}


def build_plan(pi: dict, name: str, nodes: dict) -> list[dict]:
    require(pi["interface_version"] == 2 and name in PRESETS, "仅支持本项目的免费预设")
    fields(pi, {"interface_version", "languages", "name", "description", "contact", "license", "welcome", "version", "icon",
                "controller", "resource", "agent", "group", "task", "preset", "option"}, "PI")
    require(pi.get("icon") == "./MAAXXL.png", "仅支持本地 MAAXXL 图标")
    require(pi.get("languages") == LANGUAGE_FILES, "仅支持本地五语文件")
    require(pi["resource"] and all(r["path"] == ["./resource/base"] and set(r) == {"name", "label", "path"}
                                   for r in pi["resource"]), "仅支持 base 资源")
    require(pi["controller"] == [{"name": "安卓端", "label": "$controller.android",
                                  "type": "Adb", "display_short_side": 720}],
            "仅支持短边 720 的安卓控制器")
    preset = unique((p["name"], p) for p in replay_presets())[name]
    fields(preset, {"name", "description", "label", "task"}, name)
    require([t["name"] for t in preset["task"]] == PRESETS[name], f"{name} 任务或顺序已变化")
    tasks = unique((t["name"], t) for t in pi["task"])
    pool = nodes["DailyMarketConfig"]["attach"]["pool"]
    plan = []
    for item in preset["task"]:
        enabled = item.get("enabled", True)
        require(type(enabled) is bool, f"{item['name']} 的 enabled 必须是布尔值")
        step = plan_step(item, tasks[item["name"]], pi["option"], pool)
        if enabled:
            # 同时拦住动态跳转。只覆盖当前资源中存在的节点，避免创建空节点。
            blocked = BLOCKED_NODES if step["entry"] == "WorkAuto" else BLOCKED_NODES | WORK_NODES
            for key in sorted(blocked.intersection(nodes)):
                step["override"][key] = {"enabled": False}
            if "WorkMarketConfig" in nodes:
                step["override"]["WorkMarketConfig"] = {"attach": {"buy_work": False}}
            plan.append(step)
    require(bool(plan), "没有启用的任务")
    check_actions(nodes, [s["entry"] for s in plan])
    return plan


def load_plan(name: str, *, assets: Path = ASSETS) -> list[dict]:
    pipeline = assets / "resource/base/pipeline"
    defaults = read_json(pipeline.parent / "default_pipeline.json")
    require(defaults["Default"].get("on_error") == ["FlowRetryFirst"], "默认的错误处理入口已变化")
    require("action" not in defaults["Default"] and defaults["Click"]["action"] ==
            {"type": "Click", "param": {"target": True}}, "默认动作已变化")
    nodes = load_pipeline(pipeline, reader=read_json)
    return build_plan(read_json(assets / "interface.json"), name, nodes)


def device_report(stdout: str) -> dict:
    """设备驱动和 Custom 的日志可出现在报告两侧。只有唯一一份结构完整的报告才可继续。"""
    reports = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{") or not ('"address"' in line or '"entry"' in line):
            continue
        data = json.loads(line, object_pairs_hook=unique)
        if isinstance(data, dict) and ("address" in data or "entry" in data):
            reports.append(data)
    require(len(reports) == 1, f"设备报告数量异常，期望 1 份，实际 {len(reports)} 份")
    return reports[0]


def run_step(step: dict, address: str, frames: Path | None = None) -> dict:
    entry = step["entry"]
    # 参数数组直接交给 Python，不经过 PowerShell 的字符串转义或命令拼接。
    cmd = [sys.executable, "-X", "utf8", str(ROOT / "tools/device.py"), "--address", address,
           "run", entry, "--override", json.dumps(step["override"], ensure_ascii=False)]
    # 长列表可能需要多轮试编队及全表回读。增加整项时限，任何单步卡住仍按原规则停止。
    task_timeout = 900 if entry == "WorkAuto" else 360
    if entry == "WorkAuto":
        cmd.extend(["--timeout", str(task_timeout)])
    if frames is not None:
        cmd.extend(["--frames", str(frames), "--save", str(frames.with_suffix(".png"))])
    try:
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=task_timeout + 60)
    except subprocess.TimeoutExpired:
        return {"status": "failed", "error": "设备进程超时，需人工核对设备", "stop_confirmed": False}
    except OSError as exc:
        return {"status": "failed", "error": type(exc).__name__}
    result = {"status": "failed", "exit_code": proc.returncode}
    try:
        data = device_report(proc.stdout)
        require(data["entry"] == entry and data["address"] == address, "回放入口或设备地址不符")
        nodes = data["nodes"]
        result.update(nodes=nodes, elapsed=data.get("elapsed"), device_status=data["status"])
        for key in ("transition", "session", "activity", "month_pass", "frames", "frame_warning", "notices", "timing"):
            if key in data:
                result[key] = data[key]
        if frames is not None:
            result["frame_dir"] = frames.name
        if "stop_confirmed" in data:
            result["stop_confirmed"] = data["stop_confirmed"]
        require(isinstance(nodes, list) and nodes and nodes[0] == entry, "缺少入口执行记录")
        terminal = "Main" if entry == "Startup" else "AtHomepage_Template"
        require(not BLOCKED_NODES.intersection(nodes), "付费保护异常")
        require(all(isinstance(n, str) and (not n.startswith("Session")
                    or (entry == "SessionDaily" and n in SESSION_CLAIMS)) for n in nodes),
                "出现培欲非领取节点")
        require(all(isinstance(n, str) and (not n.startswith(("Work", "Dispatch"))
                    or (entry == "WorkAuto" and n in WORK_NODES)) for n in nodes),
                "打工节点出现在未授权任务中")
        if entry == "WorkAuto":
            require(nodes.count("WorkAutoOpen") <= 1 and nodes.count("WorkDispatch") <= 1
                    and nodes.count("WorkAutoClaim") <= 1, "打工重复进入、初始化或领取")
            require(nodes.count("DispatchSubmit") <= 5, "派遣提交次数超过目标")
            if "DispatchSubmit" in nodes:
                require("WorkDispatch" in nodes and nodes.index("WorkDispatch") < nodes.index("DispatchSubmit"),
                        "打工未先核实领取状态")
        # 进程正常收到了当前任务的失败终态才允许下一项接手。失联、错设备或停止未确认必须中断。
        if proc.returncode == 1 and (
            (data["status"] == "failed" and nodes[-1] in ("FlowTransitionFailed", "DispatchShortfall"))
            or (data["status"] == "timeout" and data.get("stop_confirmed") is True)
        ):
            last = next((n for n in reversed(nodes) if n and not n.startswith("Flow")), entry)
            result.update(status="skipped", error=f"{entry} 在 {last} 后未进入下一步，已跳过当前任务")
            if entry in ("WorkAuto", "QuestRewards"):
                # 后续页停滞不能抹掉已核实的报酬或奖励。
                result["rewards"] = reward_summary(entry, nodes)
                if last == "DispatchShortfall":
                    result["error"] = "自动打工未补足目标数量，已跳过当前任务"
            return result
        require(proc.returncode == 0 and data["status"] == "succeeded",
                f"device.py {data['status']} (退出码 {proc.returncode})")
        require(nodes[-1] == terminal and "FlowTransitionFailed" not in nodes, "结束节点异常")
        if entry == "WorkAuto":
            work_visits(nodes)
        result["rewards"] = reward_summary(entry, nodes)
        result["status"] = "succeeded"
    except (ValueError, IndexError, KeyError, TypeError) as exc:
        result["error"] = str(exc)
        if proc.stderr:
            result["stderr"] = proc.stderr.strip()[-500:]
    return result


def execute(name: str, plan: list[dict], address: str, path: Path, frames_root: Path | None = None) -> int:
    report = {"preset": name, "address": address, "total": len(plan), "steps": [], "skipped": []}
    if frames_root is not None:
        require(not path.exists(), f"报告已存在 {path}")
        require(path.resolve() != frames_root.resolve(), "报告与截图目录不能重名")
        frames_root.mkdir(parents=True, exist_ok=False)
        report["frames_root"] = str(frames_root)
    path.parent.mkdir(exist_ok=True, parents=True)
    # 执行前先确保报告可写。保留已完成的部分，不覆盖已有证据。
    with path.open("x", encoding="utf-8") as output:
        print(f"报告 {path}", file=sys.stderr, flush=True)
        for index, step in enumerate(plan, 1):
            print(f"回放 {step['name']} ({step['entry']})", file=sys.stderr, flush=True)
            frames = frames_root / f"{index:02d}-{step['entry']}" if frames_root is not None else None
            result = run_step(step, address, frames)
            if rewards := result.get("rewards"):
                received = "、".join(rewards["confirmed"])
                if received:
                    print(f"已确认 {received}", file=sys.stderr, flush=True)
                for status in rewards["observations"]:
                    print(status, file=sys.stderr, flush=True)
            report["steps"].append({"entry": step["entry"], "options": step["options"], **result})
            if result["status"] == "skipped":
                report["skipped"].append(step["entry"])
                print(result["error"], file=sys.stderr, flush=True)
            report["status"] = result["status"]
            if result["status"] != "failed":
                report["status"] = "partial" if report["skipped"] else "succeeded"
                if len(report["steps"]) < len(plan):
                    report["status"] = "running"
            output.seek(0)
            json.dump(report, output, ensure_ascii=False, indent=2)
            output.truncate()
            output.flush()
            if result["status"] == "failed":
                break
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["status"] == "succeeded" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MAAXXL 日常回放，扩展日常含许愿星捐赠和派遣，默认只打印计划", allow_abbrev=False)
    parser.add_argument("preset", choices=PRESETS, nargs="?", default="免费日常")
    parser.add_argument("--execute", action="store_true", help="逐项执行，转场重试耗尽后跳过该项，失联或保护异常则停止")
    parser.add_argument("--address", help="ADB 设备地址，执行时必填")
    parser.add_argument("--report", type=Path, help="新建 JSON 报告文件，默认写入 debug/")
    parser.add_argument("--frames", type=Path, help="新建目录，按任务保存识别帧及结束截图，仅用于短程诊断")
    args = parser.parse_args(argv)
    if args.execute and (not args.address or not args.address.strip() or args.address.startswith("-")):
        parser.error("--execute 必须提供 --address")
    try:
        plan = load_plan(args.preset)
        if args.execute and args.preset == "扩展日常":
            print("扩展日常会消耗许愿星进行公会捐赠，并按半数目标派遣打工。", file=sys.stderr)
        if not args.execute:
            print(json.dumps({"preset": args.preset, "execute": False, "steps": plan}, ensure_ascii=False, indent=2))
            return 0
        path = args.report or ROOT / "debug" / f"preset-{datetime.now():%Y%m%d-%H%M%S-%f}.json"
        return execute(args.preset, plan, args.address, path, args.frames)
    except (ValueError, KeyError, OSError, TypeError, AttributeError) as exc:
        parser.error(f"停止回放，{exc}")


if __name__ == "__main__":
    raise SystemExit(main())

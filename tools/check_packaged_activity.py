"""用便携版实机核实日周进度、已领后的单抽跳过或打工预览。不会提交领取或派遣。"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

# --inside 由便携版的隔离解释器运行，此处只依赖标准库。设备连接前独立核对允许的资源。
OFFICIAL_RESOURCE = {"name": "官服", "label": "$resource.official", "path": ["./resource/base"]}
ENTRIES = {"progress": "QuestAudit", "quick": "CheckHomepage_Gacha", "repeat": "CheckHomepage_Gacha", "work": "WorkAuto"}
CLAIMS = ("ClickGetEnergy", "RollSausageEnergy", "ClickFreeGacha")


def pi_environment(folder: Path, manifest: dict, language: str) -> dict[str, str]:
    """按 PI V2 发送已翻译的控制器与唯一官服资源的完整对象。"""
    labels = json.loads((folder / manifest["languages"][language]).read_text(encoding="utf8"))

    def resolved(item):
        label = item["label"]
        if not label.startswith("$") or not labels.get(label[1:]):
            raise RuntimeError("控制器或资源名称缺少翻译")
        return json.dumps({**item, "label": labels[label[1:]]}, ensure_ascii=False, separators=(",", ":"))

    return {"PI_CLIENT_LANGUAGE": language, "PI_VERSION": manifest["version"],
            "PI_CONTROLLER": resolved(manifest["controller"][0]), "PI_RESOURCE": resolved(manifest["resource"][0])}


def check_plan(manifest: dict, mode: str) -> list[dict]:
    """只接受已知的 PI 选项。快捷检查在游戏当天单抽已领后使用。"""
    if manifest.get("resource") != [OFFICIAL_RESOURCE]:
        raise RuntimeError("实机验收要求唯一的官服资源")
    if mode == "progress":
        if "QuestAudit" in {t["entry"] for t in manifest["task"]}:
            raise RuntimeError("活跃度诊断不得公开")
        return [{"QuestAuditDailySummary": {"next": ["QuestAuditWeeklySwitch"]},
                 "QuestAuditWeeklySummary": {"next": ["CheckHomepage_Template"]}}]
    entry, = [t for t in manifest["task"] if t["entry"] == ENTRIES[mode]]
    if entry.get("pipeline_override"):
        raise RuntimeError("入口存在额外覆盖，先复查 PI")

    def validate_case(option, which, expected, parent=entry):
        if option not in parent.get("option", []):
            raise RuntimeError("缺少入口选项")
        settings = manifest["option"][option]
        case, = [c for c in settings["cases"] if c["name"] == which]
        if json.dumps(case["pipeline_override"], sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise RuntimeError(f"{option}/{which} 与安全预览路径不符")
        return case

    if mode in ("quick", "repeat"):
        if entry.get("option"):
            raise RuntimeError("免费单抽不应有额外选项")
        return [{n: {"enabled": False} for n in CLAIMS} for _ in range(2 if mode == "quick" else 1)]
    manual = {"WorkAuto": {"attach": {"quick": False}}, "WorkAutoMatch": {"enabled": False},
              "WorkAutoConfirm": {"enabled": False}}
    for key, default, patch in (("一键打工", "No", manual), ("派遣数量", "在岗 5 项", {"WorkDispatch": {"attach": {"limit": 5}}})):
        if manifest["option"][key]["default_case"] != default:
            raise RuntimeError("默认打工模式不符")
        validate_case(key, default, patch)
    # 诊断只检查首页和列表，独立于真实派遣流程，不开放只领取任务。
    return [{**manual, "WorkAutoInspect": {"next": ["CheckHomepage_Template"]},
             **{n: {"enabled": False} for n in ("WorkAutoClaim", "DispatchSubmit", "WorkDispatch")}}]


def confirmed(mode, trace, summary, patch):
    if (not trace or trace[0] != ENTRIES[mode] or trace[-1] != "AtHomepage_Template"
            or set(trace).intersection((*CLAIMS, "DispatchSubmit", "WorkAutoConfirm", "FlowTransitionFailed"))):
        return False
    if mode == "progress":
        return set(summary) == {"Daily", "Weekly"} and not any("Claim" in n or "Scan" in n for n in trace)
    if mode == "work":
        return ("WorkAutoInspect" in trace and "TaskStartHome" in trace
                and not set(trace).intersection(("WorkClaim", "WorkAutoClaim", "WorkAutoMatch", "WorkDispatch"))
                and not any(n.startswith("Dispatch") for n in trace))
    return (trace.count("CheckHomepage_Gacha") == trace.count("IntoGacha") == 1
            and trace.count("GachaInspect") == trace.count("GachaTicketOnly") == 1
            and trace.index("IntoGacha") < trace.index("GachaInspect") < trace.index("GachaTicketOnly")
            and not any(name.startswith("Once") for name in trace)
            and not {"GachaReveal", "CloseGachaResult", "GachaDrawConfirmed"}.intersection(trace))


def launch(args):
    folder = args.package.resolve()
    python = folder / "python/python.exe"
    if not python.is_file() or not (folder / "interface.json").is_file():
        raise SystemExit("请先构建本地便携版")
    destination = args.out.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if any(destination.with_suffix(ext).exists() for ext in (".json", ".png")):
        raise SystemExit("取证路径已存在，不能覆盖旧记录")
    env = dict(os.environ, MAAFW_BINARY_PATH=str(folder / "maafw"), PYTHONUTF8="1")
    script = Path(__file__).resolve()
    run = subprocess.run([str(python), "-IB", "-X", "utf8", str(script), "--inside",
                          "--address", args.address, "--out", str(destination), "--mode", args.mode,
                          "--language", args.language], env=env, cwd=folder)
    return run.returncode


def check(args):
    from maa import Library
    from maa.agent_client import AgentClient
    from maa.controller import AdbController
    from maa.resource import Resource
    from maa.tasker import Tasker
    from maa.toolkit import Toolkit
    from PIL import Image

    manifest = json.loads(Path("interface.json").read_text(encoding="utf-8"))
    entry = ENTRIES[args.mode]
    plan = check_plan(manifest, args.mode)
    for lang, filename in manifest["languages"].items():
        texts = json.loads(Path(filename).read_text(encoding="utf8"))
        if not all(texts.get(t["label"][1:]) and texts.get(t["description"][1:]) for t in manifest["task"]):
            raise RuntimeError(f"任务文案缺失 {lang}")
    Toolkit.init_option(str(Path.cwd()))
    Tasker.set_stdout_level(2)
    Tasker.set_log_dir(str(Path("debug").resolve()))
    device, = [d for d in Toolkit.find_adb_devices() if d.address == args.address and "XXL" in d.name]
    ctrl = AdbController(adb_path=device.adb_path, address=device.address, screencap_methods=device.screencap_methods,
                         input_methods=device.input_methods, config=device.config)
    if not ctrl.post_connection().wait().succeeded or ctrl.post_screencap().wait().get().shape != (1280, 720, 3):
        raise RuntimeError("设备未连接或画面规格不符")
    resource = Resource()
    for folder in manifest["resource"][0]["path"]:
        if not resource.post_bundle(str(Path(folder).resolve())).wait().succeeded:
            raise RuntimeError(f"加载资源失败 {folder}")
    client = AgentClient()
    if not client.bind(resource) or not client.set_timeout(15000):
        raise RuntimeError("无法绑定 AgentClient")
    agent = manifest["agent"]
    env = dict(os.environ, **pi_environment(Path.cwd(), manifest, args.language))
    env.pop("MAAFW_BINARY_PATH", None)
    process = subprocess.Popen([str(Path(agent["child_exec"]).resolve()), *agent["child_args"], client.identifier],
                               env=env, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        tasker = Tasker()
        if not client.connect() or not tasker.bind(resource, ctrl):
            raise RuntimeError("Agent 或控制器绑定失败")
        names = client.custom_action_list + client.custom_recognition_list
        if not {"Quest.Read", "Quest.Route", "Expedition.Record", "Story.View", "Story.Route",
                "Battle.StandardCost", "Battle.MaterialCost", "Battle.SweepPlan", "Battle.SweepRoute",
                "Work.View", "Work.Route", "Rooms.View", "Rooms.Route",
                "Battle.PotionCost", "Battle.PotionReceived", "Market.PaymentGuard"}.issubset(names):
            raise RuntimeError("未加载本轮新增的自定义识别与动作")
        summary = {}
        runs = []
        for patch in plan:
            start = time.monotonic()
            task = tasker.post_task(entry, patch)
            while not task.done and time.monotonic() < start + 145:
                time.sleep(0.2)
            if not task.done:
                tasker.post_stop().wait()
                raise RuntimeError("实机核对超时，已请求停止")
            nodes = task.get().nodes
            trace = [node.name for node in nodes]
            for node in nodes:
                if node.name in ("QuestAuditDailyActivity", "QuestAuditWeeklyActivity") and node.completed:
                    data = node.recognition.best_result.detail
                    if isinstance(data, str):
                        data = json.loads(data)
                    summary[data["period"]] = data["activity"]
            passed = task.succeeded and confirmed(args.mode, trace, summary, patch)
            runs.append(dict(override=patch, nodes=trace, succeeded=passed, elapsed=round(time.monotonic()-start, 2)))
            if not passed:
                break
        frame = ctrl.post_screencap().wait().get()
        Image.fromarray(frame[:, :, ::-1]).save(args.out.with_suffix(".png"))
        report = dict(framework=Library.version(), runtime=sys.version.split()[0], customs=names,
                      resource=manifest["resource"][0]["name"], language=args.language,
                      locales=list(manifest["languages"]), entry=entry, succeeded=passed)
        if len(plan) == 1:
            report.update(runs[0])
        else:
            report["runs"] = runs
        if summary:
            report["activity"] = summary
        args.out.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))
        return int(not passed)
    finally:
        client.disconnect()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, default=Path("debug/MAAXXL-local"))
    parser.add_argument("--mode", choices=tuple(ENTRIES), default="progress",
                        help="progress 读活跃度，quick 进常驻池核价两次，repeat 只核价一次，work 只看打工列表。仅用于官服")
    parser.add_argument("--language", default="zh_cn", choices=("zh_cn", "zh_tw", "en_us", "ja_jp", "ko_kr"),
                        help="只影响传给 Agent 的客户端语言，不改变设备上的游戏语言")
    parser.add_argument("--address", required=True, help="指定一个已启动的 XXL 模拟器，不自动选设备")
    parser.add_argument("--out", type=Path, required=True, help="实机 JSON 和 PNG 的共同文件名")
    parser.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    raise SystemExit(check(args) if args.inside else launch(args))

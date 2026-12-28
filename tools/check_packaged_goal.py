"""把本机 ZIP 解到临时目录，按包内 PI 启动 Agent，在内存中验收仅领奖、免费日常及扩展日常。绝不调用 ADB。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import zipfile

from package_local_mxu import MANIFEST, OUTPUT, ROOT, fingerprint, require
from maafw_release import check_runtime
from check_packaged_activity import pi_environment
from probe_pipeline import read_frame
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.replay.rewards import rewards
from tools.replay.refresh import run_queue, verify_recheck
from tools.measure.startup import LoginSlides
from device import activity_summary, session_summary
from maa import Library
from maa.agent_client import AgentClient
from maa.resource import Resource
from maa.tasker import Tasker


class Slides(LoginSlides):
    def swipe(self, x1, y1, x2, y2, duration):
        self.inputs.append(["swipe", x1, y1, x2, y2])
        self.frame = next(self.frames, self.frame)
        return True


def extract(root: Path, source: Path = OUTPUT) -> tuple[Path, str]:
    archive = source.parent / "MAAXXL-win-x64-local.zip"
    expected = json.loads((source / MANIFEST).read_text(encoding="utf8"))
    require(expected == fingerprint(source), "生成目录与原始清单不符")
    with archive.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
        checksum = archive.with_suffix(".zip.sha256").read_text(encoding="ascii")
        require(checksum == f"{sha}  {archive.name}\n", "ZIP 校验文件不匹配")
        stream.seek(0)
        with zipfile.ZipFile(stream) as z:
            names = {"MAAXXL/" + f for f in expected}
            require(len(z.namelist()) == len(names) and set(z.namelist()) == names, "ZIP 内容与清单不符")
            for member in z.infolist():
                require((root / member.filename).resolve().is_relative_to(root), "ZIP 路径越界")
                z.extract(member, root)
    package = root / "MAAXXL"
    require(fingerprint(package) == expected, "解压后内容与本机构建结果不符")
    return package, sha


def scenario():
    return list(map(read_frame, rewards("final")))


def exercise(folder: Path, manifest: dict, client: AgentClient, resource: Resource,
             mxu: dict | None, *, session_store: bool = False, all_entries: bool = False,
             work_visit: Path | None = None) -> dict:
    entry, = [task for task in manifest["task"] if task["entry"] == "QuestRewards"]
    require(not entry.get("option") and not entry.get("pipeline_override"), "领取任务不应包含额外派遣或 PLAY 选项")
    patch = {}
    presets = mxu["presets"] if mxu else None
    if presets:
        for name in ("免费日常", "扩展日常"):
            step, = [s for s in presets[name] if s["entry"] == entry["entry"]]
            require(not step["patches"], "MXU 覆盖了领取奖励分支")
    require(client.connect() and client.connected, "Agent 连接失败")
    names = set(client.custom_action_list + client.custom_recognition_list)
    require({"Story.View", "Story.Route", "Expedition.Record", "Work.View", "Work.Route",
             "Battle.SweepPlan", "Battle.SweepRoute"} <= names, "缺自定义节点")
    pictures = scenario()
    ctrl = Slides(pictures)
    ctrl.set_screenshot_target_short_side(720)
    tasker = Tasker()
    require(ctrl.post_connection().wait().succeeded and tasker.bind(resource, ctrl), "离线控制器连接失败")
    job = tasker.post_task(entry["entry"], patch)
    limit = time.monotonic() + 240
    while not job.done and time.monotonic() < limit:
        time.sleep(0.2)
    if not job.done:
        tasker.post_stop().wait()
        raise RuntimeError("离线回放超时")
    result = job.get()
    trace = [node.name for node in result.nodes]
    session = session_summary(entry["entry"], result.nodes)
    activity = activity_summary(result.nodes)
    require(result.status.succeeded and trace[-1] == "AtHomepage_Template", f"未返回主页 {trace}")
    require(trace.count("QuestOpenRegular") == 1 and "WorkAuto" not in trace, "领取后不得额外派遣")
    require("SessionDailyPlay" not in trace and session is None, "日活领奖不允许用卡")
    require(not set(trace).intersection({"DispatchSubmit", "WorkAutoMatch", "WorkAutoConfirm", "SessionDailyVoucher",
                                        "SessionDailyExchange", "SessionXP", "StoryPotionConfirm"}), "发生额外操作")
    # 此处验的是一键领取、领取 100 档、返回后的勾选。只有 QuestAudit 读取活跃数值。
    checkpoints = ("TaskStartHome", "QuestDailyClaim", "QuestCloseReward", "QuestDailyChest100",
                   "QuestDailyChest100Confirmed", "QuestDailyFinalClaimed", "QuestWeeklyFinalClaimed",
                   "QuestMilestonesDone", "PassBothDone", "QuestEventDone")
    require(tuple(n for n in trace if n in checkpoints) == checkpoints, f"领奖关键步骤缺失或重复 {trace}")
    require(activity == {period: {"goal": goal, "completed": True, "chest": "claimed"}
                         for period, goal in (("Daily", 100), ("Weekly", 1000))},
            f"末档未确认或读出了无来源的活跃值 {activity}")
    require(len(ctrl.inputs) == len(pictures) - 1, "输入次数和取证帧不符")
    # 仍用同一个 Agent 与 Tasker。独立领奖的运行状态不能影响后续日常任务。
    first_inputs = len(ctrl.inputs)
    daily = run_queue(folder, ctrl, tasker, presets)
    recheck = verify_recheck(ctrl, tasker, mxu) if mxu else None
    require(not any((folder / "userdata/daily").glob("*.json")), "体力或单抽仍在写入本机完成记录")
    extra = {}
    if session_store:
        from tools.replay.session_store import replay
        require(mxu and {"Rooms.Route", "Rooms.View"} <= names, "缺少 MXU 客户端参数或培欲自定义节点")
        extra["session_store"] = replay(tasker, ctrl, mxu)
    if all_entries:
        from tools.replay.entry_suite import replay as complete
        # 原始设备报告以简中保存，用包内同一语言复核每条通知。
        texts = json.loads((folder / manifest["languages"]["zh_cn"]).read_text(encoding="utf8"))
        extra["other_entries"] = complete(tasker, ctrl, mxu, work_visit=work_visit, texts=texts)
        # 体力、单抽与打工全部根据当前画面判断。全新包的离线回放不应生成任何账号档案。
        require(not any(p.is_file() for p in (folder / "userdata").rglob("*")),
                "离线回放不应产生任何账号记录")
        extra["userdata_files"] = 0
        seen = {row["entry"] for plan in daily.values() for row in plan}
        seen.update(row["entry"] for row in recheck.values())
        for group in ("session_store", "other_entries"):
            seen.update(row["entry"] for row in extra[group].values())
        required = {t["entry"] for t in manifest["task"]}
        require(seen == required, f"公开入口回放与清单不符 {seen ^ required}")
        extra["entries"] = sorted(seen)
    return {"mode": "offline-composite", "adb": False, "package": folder.name, "framework": Library.version(),
            "entry": entry["entry"], "option": {},
            "customs": sorted(names), "nodes": trace, "inputs": first_inputs,
            "session": session, "activity": activity, "daily_presets": daily, "recheck": recheck,
            "succeeded": True, **extra}


def main(out: Path, mxu_source: Path | None = None, *, session_store: bool = False, all_entries: bool = False,
         work_visit: Path | None = None, source: Path = OUTPUT) -> None:
    if work_visit is not None:
        work_visit = work_visit.resolve()
        require(all_entries and work_visit.is_file() and work_visit.is_relative_to(ROOT / "DevDocs/evidence")
                and work_visit.suffix == ".json", "--work-visit 需要 --all-entries 和证据目录内的实录 JSON")
    session_store = session_store or all_entries
    require(not session_store or mxu_source, "附加回放需要 --mxu-source")
    require(not out.exists(), "验收报告已存在")
    version = json.loads((source / "maafw/version.json").read_text(encoding="utf8"))
    check_runtime(tag=version["framework"])
    Tasker.set_log_dir(str(ROOT / "debug/zip-goal"))
    Tasker.set_stdout_level(0)
    with tempfile.TemporaryDirectory(prefix="goal-", dir=source.parent) as staging:
        folder, sha = extract(Path(staging).resolve(), source)
        pi = json.loads((folder / "interface.json").read_text(encoding="utf8"))
        mxu = None
        variables = pi_environment(folder, pi, "en_us")
        if mxu_source:
            from check_mxu_options import audit, options_from_mxu
            mxu, stats = options_from_mxu(mxu_source, folder, pi)
            checks = audit(folder, pi, mxu, stats)
            variables, = [v for v in mxu["environments"] if v["PI_CLIENT_LANGUAGE"] == "en_us"
                          and v["PI_RESOURCE"] == variables["PI_RESOURCE"]]
        resource = Resource()
        for path in pi["resource"][0]["path"]:
            require(resource.post_bundle(str((folder / path).resolve())).wait().succeeded, "读取压缩包资源失败")
        client = AgentClient()
        require(client.bind(resource) and client.set_timeout(20000), "AgentClient 初始化失败")
        agent = pi["agent"]
        child = (folder / agent["child_exec"]).resolve()
        require(child == folder / "python/python.exe", "Agent 必须使用包内解释器")
        env = dict(os.environ, PYTHONUTF8="1", **variables)
        env.pop("MAAFW_BINARY_PATH", None)
        process = subprocess.Popen([str(child), *agent["child_args"], client.identifier],
                                   cwd=folder, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            report = exercise(folder, pi, client, resource, mxu, session_store=session_store, all_entries=all_entries,
                              work_visit=work_visit)
        finally:
            client.disconnect()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        require(process.returncode == 0, "打包 Agent 退出异常")
        report["sha256"] = sha
        report["language"] = env["PI_CLIENT_LANGUAGE"]
        report["resource"] = json.loads(env["PI_RESOURCE"])
        if mxu:
            report["mxu"] = checks
        out.parent.mkdir(exist_ok=True, parents=True)
        with out.open("x", encoding="utf8", newline="\n") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(out, sha, report["activity"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--package", type=Path, default=OUTPUT, help="用于核对同级 ZIP 的本机构建目录，须包含生成清单")
    parser.add_argument("--mxu-source", type=Path, help="可选。使用本地 MXU v2.5.3 源码生成实际的环境变量和覆盖数组")
    parser.add_argument("--session-store", action="store_true",
                        help="用同一个包内 Agent 回放活动、月卡与三舱。需 --mxu-source 和本机原图")
    parser.add_argument("--all-entries", action="store_true",
                        help="包含 --session-store，并用客户端选项回放其余全部公开入口，需 --mxu-source 和本机原图")
    parser.add_argument("--work-visit", type=Path,
                        help="追加从主页开始的默认逐项打工实录，与原始节点顺序对照。仅适用于 --all-entries")
    args = parser.parse_args()
    main(args.out.resolve(), args.mxu_source, session_store=args.session_store, all_entries=args.all_entries,
         work_visit=args.work_visit, source=args.package.resolve())

#!/usr/bin/env python3
"""设备探索与回放工具（开发期，不经 Client）。

实机探索要求「截图 / OCR / 识别 / 回放」都走同一套 Controller 与 Resource 语义，
这样采到的几何才会与 Pipeline 基线（短边 720）一致。maafw-cli 的数据目录固定在
`%LOCALAPPDATA%\\MaaXYZ\\maafw-cli`，在受限环境下无法写入；本脚本用 maafw 的 Python
binding 完成同样的事，并把产物写进工作区。

用法（环境由 uv 按 pyproject.toml 建立）：

    uv run python tools/device.py adb
    uv run python tools/device.py shot DevDocs/evidence/market/current.png
    uv run python tools/device.py ocr --save DevDocs/evidence/market/current.png
    uv run python tools/device.py ocr --roi 0,400,720,600 --expected 限购
    uv run python tools/device.py reco TemplateMatch --param '{"template":["MainPageTarget.png"]}'
    uv run python tools/device.py click 360 690
    uv run python tools/device.py swipe 360 1000 360 500 --duration 400
    uv run python tools/device.py key 4
    uv run python tools/device.py nodes
    uv run python tools/device.py run DailyMarket --override-file DevDocs/evidence/navigation-20261226/preview.json

`ocr`、`reco` 和 `run` 默认加载 `assets/resource/base` 作为一个 Bundle，并把 `agent/custom` 注册成
Custom 识别与动作，因此 `run` 走的就是最终形态的资源加载路径（等价于 Client 的
「AgentServer + Bundle」组合，只是把 Agent 换成了同进程注册）。
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from tempfile import TemporaryDirectory
import importlib
import json
import re
import sys
import time
from pathlib import Path

from maa.context import ContextEventSink
from maa.event_sink import NotificationType
from maa.controller import AdbController
from maa.define import NodeDetail
from maa.resource import Resource
from maa.tasker import Tasker
from maa.toolkit import Toolkit

if __package__:
    from . import node_reports
    from .paths import ROOT as PROJECT_ROOT
    from .pipeline_timing import NodeTimes
else:
    import node_reports
    from paths import ROOT as PROJECT_ROOT
    from pipeline_timing import NodeTimes

DEFAULT_RESOURCE = PROJECT_ROOT / "assets" / "resource" / "base"
TARGET_PACKAGE = "com.nightfun.xxlwoofia"
# MaaFramework 输出的受支持基线是 9:16 竖屏的 720×1280。
TARGET_SHORT_SIDE = 720
STANDARD_RESOLUTION = (720, 1280)
STOP_GRACE_SECONDS = 5


def wait_for_task(tasker, job, timeout: int) -> tuple[str, bool | None]:
    """任务超时后只请求停止一次，给控制器有限的收尾时间。"""
    deadline = time.monotonic() + timeout
    while not job.done:
        if time.monotonic() >= deadline:
            stop = tasker.post_stop()
            limit = time.monotonic() + STOP_GRACE_SECONDS
            while not (stop.done and job.done) and time.monotonic() < limit:
                time.sleep(0.1)
            return "timeout", job.done and stop.succeeded
        time.sleep(0.1)
    if job.status.cancelled:
        return "cancelled", None
    return ("succeeded" if job.succeeded else "failed"), None


def pick_device(address: str | None = None, name_filter: str | None = None):
    """挑设备。同机多开时（MuMu 常见）必须显式指定：默认取名字里含 XXL 的那台。

    曾经因为默认取第一台而连到了另一款游戏，截出来的是横屏画面——所以这里宁可
    报错也不「随便选一台」。
    """
    devices = Toolkit.find_adb_devices()
    if not devices:
        raise SystemExit("未发现任何 ADB 设备。请先启动模拟器。")
    if address:
        for device in devices:
            if device.address == address:
                return device
        known = ", ".join(f"{d.name}@{d.address}" for d in devices)
        raise SystemExit(f"未找到地址为 {address} 的设备。当前可用：{known}")
    if name_filter:
        matched = [d for d in devices if name_filter.lower() in d.name.lower()]
        if not matched:
            known = ", ".join(f"{d.name}@{d.address}" for d in devices)
            raise SystemExit(f"没有名字含「{name_filter}」的设备。当前可用：{known}")
        devices = matched
    if len(devices) > 1:
        known = ", ".join(f"{d.name}@{d.address}" for d in devices)
        raise SystemExit(f"发现多台匹配设备，请用 --address 指定（当前可用：{known}）")
    return devices[0]


def check_target(controller: AdbController, image) -> None:
    """仅校验截图基线，无法由尺寸确定前台应用或账号。

    **只支持 9:16（720×1280）基线。** 横屏或其他竖屏比例都会直接拒绝，继续运行会让
    网格行数与已标定的点击/识别证据不一致，不能把这种状态当作一次可接受的验证。
    """
    height, width = image.shape[:2]
    if width > height:
        raise SystemExit(
            f"截图是横屏 {width}x{height}，请确认设备和前台应用。"
        )
    if min(width, height) != TARGET_SHORT_SIDE:
        raise SystemExit(
            f"截图短边是 {min(width, height)}，与基线 {TARGET_SHORT_SIDE} 不符："
            "检查是否连到了同机的另一台模拟器/另一个游戏。"
        )
    if (width, height) != STANDARD_RESOLUTION:
        raise SystemExit(
            f"截图是 {width}x{height}，本项目只支持 "
            f"{STANDARD_RESOLUTION[0]}x{STANDARD_RESOLUTION[1]}（9:16）竖屏基线，请使用 9:16 竖屏。"
        )


def connect(address: str | None = None, name_filter: str | None = None):
    Toolkit.init_option(str(PROJECT_ROOT))
    device = pick_device(address, name_filter)
    controller = AdbController(
        adb_path=device.adb_path,
        address=device.address,
        screencap_methods=device.screencap_methods,
        input_methods=device.input_methods,
        config=device.config,
    )
    if not controller.post_connection().wait().succeeded:
        raise SystemExit(f"连接 {device.address} 失败")
    return controller, device.address


def capture(controller: AdbController):
    """截图。`Job.wait()` 返回 Job 本身，图像要再取一层 `.get()`。"""
    job = controller.post_screencap().wait()
    if not job.succeeded:
        raise SystemExit("截图失败，拒绝使用缓存帧")
    frame = job.get()
    if frame is None or not frame.size:
        raise SystemExit("控制器返回空帧")
    return frame


def save_image(image, path: Path, *, compress_level: int = 6) -> None:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(image[:, :, ::-1]).save(path, compress_level=compress_level)


class WaitEvents(ContextEventSink):
    """记录顶层节点及稳定等待。离线测时无需打开原图缓存。"""

    def __init__(self):
        self.waits: list[dict] = []
        self.times = NodeTimes()
        self._actions: dict[int, str] = {}

    @contextmanager
    def monitor(self, tasker):
        sink_id = tasker.add_context_sink(self)
        if sink_id is None:
            raise SystemExit("注册识别帧监听失败，未开始任务")
        try:
            yield self
        finally:
            tasker.remove_context_sink(sink_id)
            self._actions.clear()

    def on_node_action(self, context, noti_type, detail):
        # context.wait_freezes 的通知没有节点名，只带发起等待的动作 ID。
        if noti_type == NotificationType.Starting:
            self._actions[detail.action_id] = detail.name
        else:
            self._actions.pop(detail.action_id, None)

    def on_node_pipeline_node(self, context, noti_type, detail):
        if detail.parent_task_id:
            return
        if noti_type == NotificationType.Starting:
            self.times.start(detail.node_id, detail.name)
        else:
            result = "completed" if noti_type == NotificationType.Succeeded else detail.reason or "failed"
            self.times.end(detail.node_id, result)

    def on_node_recognition(self, context, noti_type, detail):
        if noti_type == NotificationType.Starting:
            self.times.recognition(detail)

    def on_node_recognition_node(self, context, noti_type, detail):
        if noti_type == NotificationType.Starting and detail.name == "GemDialog" and detail.parent_task_id:
            self.times.nested(detail)

    def on_node_wait_freezes(self, context, noti_type, detail):
        if noti_type not in (NotificationType.Succeeded, NotificationType.Failed):
            return
        parent = detail.parent or {}
        name = detail.name
        if not name and parent.get("kind") == "action":
            name = self._actions.get(parent.get("id"), "")
        self.waits.append({
            "node": name, "phase": detail.phase, "roi": list(detail.roi),
            "time_ms": detail.param["time"], "elapsed_ms": detail.elapsed,
            "samples": len(detail.reco_ids), "ok": noti_type == NotificationType.Succeeded,
        })


class RecognitionFrames(WaitEvents):
    """在节点结束时取框架原图，按节点 ID 暂存，任务结束后按实际执行顺序命名。"""

    CACHE_COUNT = 8
    DEFAULT_COUNT = 4096  # 当前锁定版本 Tasker.set_reco_image_cache_limit 的默认值

    def __init__(self, directory: Path):
        super().__init__()
        self.directory = directory
        self.staged: dict[int, Path] = {}
        self.warning = ""

    @contextmanager
    def recording(self, tasker):
        # 独立 CLI 进程只采集原图，不打开调试模式或保留整场标注图。
        with TemporaryDirectory(prefix=".record-", dir=self.directory) as folder:
            self.folder = Path(folder)
            try:
                if not Tasker.set_reco_image_cache_limit(self.CACHE_COUNT) or not Tasker.set_reco_image_raw(True):
                    raise SystemExit("开启识别帧缓存失败，未开始任务")
                with self.monitor(tasker):
                    yield
            finally:
                Tasker.set_reco_image_raw(False)
                Tasker.set_reco_image_cache_limit(self.DEFAULT_COUNT)

    def on_node_pipeline_node(self, context, noti_type, detail):
        super().on_node_pipeline_node(context, noti_type, detail)
        if noti_type == NotificationType.Starting or self.warning or detail.node_id in self.staged:
            return
        try:
            node = context.tasker.get_node_detail(detail.node_id)
            reco = node and node.recognition
            if not node or not node.name or not reco or not reco.hit:
                return
            image = reco.raw_image
            if image is None or not image.size:
                return
            path = self.folder / f"{detail.node_id}.png"
            save_image(image, path, compress_level=1)
            self.staged[detail.node_id] = path
        except Exception as exc:
            # 取证失败不能触发再次购买或出击，也不能在 ctypes 回调里抛异常。
            self.warning = f"节点 {detail.node_id} 保存截图失败，{type(exc).__name__}"

    def export(self, nodes: list[NodeDetail]) -> list[str]:
        saved = []
        for index, node in enumerate(nodes, 1):
            reco = node.recognition
            if not node.name or not reco or not reco.hit:
                continue
            slug = re.sub(r"[^\w.-]", "_", node.name)[:96]
            name = f"{index:03d}-{slug}.png"
            path = self.directory / name
            staged = self.staged.get(getattr(node, "node_id", None))
            try:
                if staged:
                    staged.rename(path)
                else:
                    # 没有收到通知时仅使用原识别缓存。DirectHit 通常无图。
                    frame = reco.raw_image
                    if frame is None or not frame.size:
                        if reco.algorithm != "DirectHit" and not self.warning:
                            self.warning = f"节点 {index} 缺少原始识别帧"
                        continue
                    save_image(frame, path, compress_level=1)
                saved.append(name)
            except OSError as exc:
                self.warning = f"节点 {index} 导出截图失败，{type(exc).__name__}"
                break
        return saved


def load_bundle(resource_path: Path) -> Resource:
    resource = Resource()
    if not resource.post_bundle(str(resource_path)).wait().succeeded:
        raise SystemExit(f"资源加载失败：{resource_path}")
    return resource


def register_agent_customs(resource: Resource) -> list[str]:
    """把 agent/custom 的显式注册表挂到 Resource 上（等价于 AgentServer 的注册）。"""
    agent_dir = PROJECT_ROOT / "agent"
    if str(agent_dir) not in sys.path:
        sys.path.insert(0, str(agent_dir))
    custom = importlib.import_module("custom")
    custom.register_all(resource)
    return custom.registered_names()


def make_tasker(address: str | None, resource_path: Path, name_filter: str | None = None):
    controller, address = connect(address, name_filter)
    check_target(controller, capture(controller))
    resource = load_bundle(resource_path)
    names = register_agent_customs(resource)
    tasker = Tasker()
    lifecycle = importlib.import_module("custom.lifecycle")
    lifecycle.register_lifecycle(tasker.add_sink, tasker.add_context_sink, controller.add_sink)
    if not tasker.bind(resource, controller):
        raise SystemExit("Tasker 绑定失败")
    # 回放要能看到节点级日志：框架默认把日志丢进 resources 的 debug 目录，
    # 这里显式指到工作区，便于事后核对每个节点的识别结论。
    log_dir = PROJECT_ROOT / "debug" / "maa"
    log_dir.mkdir(parents=True, exist_ok=True)
    Tasker.set_log_dir(str(log_dir))
    Tasker.set_stdout_level(2)  # Error，避免框架信息日志混入 JSON 输出
    return controller, tasker, address, names


def _run_reco(tasker: Tasker, reco_type: str, param: dict, image):
    """按框架的 post_recognition(类型, 参数, 图像) 语义执行一次识别，返回识别详情。"""
    from maa.pipeline import (
        JAnd,
        JColorMatch,
        JCustomRecognition,
        JDirectHit,
        JFeatureMatch,
        JOCR,
        JOr,
        JTemplateMatch,
    )

    builders = {
        "DirectHit": JDirectHit,
        "TemplateMatch": JTemplateMatch,
        "FeatureMatch": JFeatureMatch,
        "ColorMatch": JColorMatch,
        "OCR": JOCR,
        "And": JAnd,
        "Or": JOr,
        "Custom": JCustomRecognition,
    }
    if reco_type not in builders:
        raise SystemExit(f"不支持的识别类型：{reco_type}")
    job = tasker.post_recognition(reco_type, builders[reco_type](**param), image)
    task_detail = job.wait().get()
    if task_detail is None or not task_detail.nodes:
        return None
    return task_detail.nodes[0].recognition


def detail_to_dict(detail) -> dict:
    if detail is None:
        return {"hit": False, "reason": "识别流程未能启动"}
    best = detail.best_result
    return {
        "node": detail.name,
        "algorithm": str(detail.algorithm),
        "hit": detail.hit,
        "box": list(best.box) if best is not None and getattr(best, "box", None) else None,
        "text": getattr(best, "text", None),
        "score": getattr(best, "score", None),
        "all": [
            {
                "box": list(r.box) if getattr(r, "box", None) else None,
                "text": getattr(r, "text", None),
                "score": getattr(r, "score", None),
            }
            for r in detail.filtered_results
        ],
        "raw": detail.raw_detail,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="MAAXXL 设备探索工具")
    parser.add_argument("--address", default=None, help="ADB 地址")
    parser.add_argument(
        "--device",
        default="XXL",
        help="设备名关键字（默认 XXL）。多台匹配时用 --address 指定地址。",
    )
    parser.add_argument("--resource", default=str(DEFAULT_RESOURCE), help="Bundle 目录")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("adb", help="列出发现的 ADB 设备")

    shot = sub.add_parser("shot", help="截图并保存")
    shot.add_argument("path", nargs="?", default=None)

    ocr = sub.add_parser("ocr", help="对当前画面执行 OCR")
    ocr.add_argument("--roi", default=None, help="x,y,w,h")
    ocr.add_argument("--expected", default=None, help="正则，默认全部")
    ocr.add_argument("--threshold", type=float, default=0.3)
    ocr.add_argument("--only-rec", action="store_true")
    ocr.add_argument("--save", default=None)

    reco = sub.add_parser("reco", help="对当前画面直接执行一次识别（不经过节点）")
    reco.add_argument("reco_type", help="识别类型：OCR / TemplateMatch / ColorMatch / Custom …")
    reco.add_argument("--param", default=None, help="该类型的 JSON 参数")
    reco.add_argument("--save", default=None)

    click = sub.add_parser("click", help="点击坐标")
    click.add_argument("x", type=int)
    click.add_argument("y", type=int)

    swipe = sub.add_parser("swipe", help="滑动")
    swipe.add_argument("x1", type=int)
    swipe.add_argument("y1", type=int)
    swipe.add_argument("x2", type=int)
    swipe.add_argument("y2", type=int)
    swipe.add_argument("--duration", type=int, default=500)

    key = sub.add_parser("key", help="按键")
    key.add_argument("code", type=int)

    sub.add_parser("nodes", help="列出 Bundle 里的全部节点名")

    run = sub.add_parser("run", help="回放一个入口节点")
    run.add_argument("entry")
    run.add_argument("--timeout", type=int, default=360, help="任务最长秒数，超时请求停止并报告失败")
    run.add_argument("--override", default=None, help="JSON 覆盖")
    run.add_argument(
        "--override-file",
        default=None,
        help="从文件读 JSON 覆盖（PowerShell 传内嵌双引号的参数会把首尾引号吃掉，长覆盖用这个）",
    )
    run.add_argument("--save", default=None)
    run.add_argument("--frames", type=Path, help="新建目录，逐节点保存命中时的原始识别截图，可能包含账号信息")

    args = parser.parse_args()

    if args.command == "adb":
        for device in Toolkit.find_adb_devices():
            print(json.dumps({
                "name": device.name,
                "adb_path": str(device.adb_path),
                "address": device.address,
            }, ensure_ascii=False))
        return 0

    resource_path = Path(args.resource)

    if args.command == "nodes":
        resource = load_bundle(resource_path)
        print(json.dumps(sorted(resource.node_list), ensure_ascii=False, indent=2))
        return 0

    if args.command == "ocr":
        controller, tasker, address, _ = make_tasker(args.address, resource_path, args.device)
        param: dict = {"expected": [args.expected] if args.expected else [".+"], "threshold": args.threshold}
        if args.roi:
            param["roi"] = [int(v) for v in args.roi.split(",")]
        if args.only_rec:
            param["only_rec"] = True
        image = capture(controller)
        print(json.dumps(
            {"address": address, **detail_to_dict(_run_reco(tasker, "OCR", param, image))},
            ensure_ascii=False, indent=2,
        ))
        if args.save:
            save_image(image, Path(args.save))
        return 0

    if args.command == "reco":
        controller, tasker, address, _ = make_tasker(args.address, resource_path, args.device)
        param = json.loads(args.param) if args.param else {}
        image = capture(controller)
        print(json.dumps(
            {"address": address, **detail_to_dict(_run_reco(tasker, args.reco_type, param, image))},
            ensure_ascii=False, indent=2,
        ))
        if args.save:
            save_image(image, Path(args.save))
        return 0

    if args.command == "run":
        if args.timeout <= 0:
            parser.error("--timeout 必须为正数")
        raw_override = args.override
        if args.override_file:
            raw_override = Path(args.override_file).read_text(encoding="utf-8-sig")
        override = json.loads(raw_override) if raw_override else None
        if args.frames:
            args.frames.mkdir(parents=True, exist_ok=False)
        started = time.monotonic()
        controller, tasker, address, names = make_tasker(args.address, resource_path, args.device)
        recorder = RecognitionFrames(args.frames) if args.frames else None
        timing = recorder or WaitEvents()
        with recorder.recording(tasker) if recorder else timing.monitor(tasker):
            job = tasker.post_task(args.entry, override)
            status, stopped = wait_for_task(tasker, job, args.timeout)
            detail = job.get() if job.done else None
            nodes = detail.nodes if detail else []
            if recorder:
                saved = recorder.export(nodes)
        report = {
            "address": address,
            "entry": args.entry,
            "registered_customs": names,
            "status": status,
            "nodes": [node.name for node in nodes],
            "elapsed": round(time.monotonic() - started, 2),
            "timing": timing.times.report(
                nodes, timing.waits, status, battle=node_reports.is_battle(args.entry),
                starts=node_reports.BATTLE_STARTS, stops=node_reports.BATTLE_STOPS,
            ),
        }
        if stopped is not None:
            report["stop_confirmed"] = stopped
        if detail:
            report.update(node_reports.summarize(args.entry, nodes, tasker.resource))
        if recorder:
            report["frames"] = saved
            if recorder.waits:
                report["waits"] = recorder.waits
            if recorder.warning:
                report["frame_warning"] = recorder.warning
        if args.save and stopped is not False:
            save_image(capture(controller), Path(args.save))
        print(json.dumps(report, ensure_ascii=False), flush=True)
        return 0 if status == "succeeded" else 1

    controller, address = connect(args.address, args.device)
    if args.command == "shot":
        target = Path(args.path) if args.path else PROJECT_ROOT / "debug" / "current.png"
        image = capture(controller)
        check_target(controller, image)
        save_image(image, target)
        print(json.dumps({"address": address, "shape": list(image.shape), "path": str(target)}))
    elif args.command == "click":
        check_target(controller, capture(controller))
        job = controller.post_click(args.x, args.y).wait()
        print(json.dumps({"address": address, "clicked": [args.x, args.y], "succeeded": job.succeeded}))
    elif args.command == "swipe":
        check_target(controller, capture(controller))
        job = controller.post_swipe(args.x1, args.y1, args.x2, args.y2, args.duration).wait()
        print(json.dumps({
            "address": address,
            "swipe": [args.x1, args.y1, args.x2, args.y2],
            "succeeded": job.succeeded,
        }))
    elif args.command == "key":
        check_target(controller, capture(controller))
        job = controller.post_click_key(args.code).wait()
        print(json.dumps({"address": address, "key": args.code, "succeeded": job.succeeded}))
    if args.command in {"click", "swipe", "key"} and not job.succeeded:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

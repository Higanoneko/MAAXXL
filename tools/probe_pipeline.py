"""用本项目的 MaaFramework 批量复测原生识别。只读 PNG，不启动 Agent 或设备。

示例：.venv/Scripts/python.exe tools/probe_pipeline.py DailyMarketCheckedBox DailyMarketPageReady \
    --image DevDocs/evidence/daily-market/checkbox-checked.png DevDocs/evidence/daily-market/checkbox-unchecked.png
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from maa.controller import CustomController
from maa.define import LoggingLevelEnum
from maa.library import Library
from maa.tasker import Tasker
from PIL import Image

if __package__:
    from .device import DEFAULT_RESOURCE, STANDARD_RESOLUTION, _run_reco, load_bundle
else:
    from device import DEFAULT_RESOURCE, STANDARD_RESOLUTION, _run_reco, load_bundle


class OfflineController(CustomController):
    """不依赖独立的 MaaDbgControlUnit。仅提供内存中的当前图，拒绝输入。"""

    def connect(self):
        return True

    def request_uuid(self):
        return "maaxxl-offline"

    def screencap(self):
        return self.frame

    def _deny(self, *args):
        return False

    start_app = stop_app = click = swipe = touch_down = touch_move = touch_up = _deny
    click_key = input_text = key_down = key_up = _deny


def read_frame(path: Path) -> np.ndarray:
    with Image.open(path) as image:
        if image.format != "PNG" or image.size != STANDARD_RESOLUTION:
            raise ValueError(f"{path} 需使用 720×1280 PNG，实际为 {image.format} {image.size}")
        return np.asarray(image.convert("RGB"))[:, :, ::-1].copy()  # MaaFW 的图像输入是 BGR


def _native_recognition(resource, name, reco, parents, aliases):
    kind, param = reco["type"], reco["param"]
    if kind in ("And", "Or"):
        # 同一个 And 可把前一项的节点名或 sub_name 作为 ROI，不继承别的独立探测。
        local = set()
        for child in param["all_of" if kind == "And" else "any_of"]:
            if isinstance(child, str):
                native_node(resource, child, parents, local)
                if kind == "And":
                    local.add(child)
            elif isinstance(child, dict) and isinstance(child.get("recognition"), dict):
                _native_recognition(resource, name, child["recognition"], parents, local)
                if kind == "And" and child.get("sub_name"):
                    local.add(child["sub_name"])
            else:
                raise ValueError(f"{name} 缺少原生子识别")
    elif kind not in ("TemplateMatch", "FeatureMatch", "ColorMatch", "OCR"):
        raise ValueError(f"{name} 的 {kind} 无法用此工具验证")
    roi = param.get("roi")
    if isinstance(roi, str) and roi not in aliases:
        raise ValueError(f"{name} 的 ROI 依赖前序节点，需回放流程")


def native_node(resource, name: str, parents=(), aliases=()) -> dict:
    if name in parents:
        raise ValueError(f"组合识别循环引用 {name}")
    node = resource.get_node_data(name)
    if not node:
        raise ValueError(f"找不到节点 {name}")
    _native_recognition(resource, name, node["recognition"], (*parents, name), aliases)
    return node


def attach_readouts(resource, source: Path) -> None:
    """只添加量取用的原生识别，不能重写现有节点或引入动作与跳转。"""
    nodes = json.loads(source.read_text(encoding="utf-8"))
    if not nodes or set(nodes).intersection(resource.node_list):
        raise ValueError(f"离线识别为空或与正式节点重名 {source}")
    for name, node in nodes.items():
        if not node.get("recognition") or node.keys() - {"recognition", "timeout", "desc"}:
            raise ValueError(f"只允许离线识别 {name}")
    if not resource.override_pipeline(nodes):
        raise RuntimeError(f"无法载入离线识别 {source}")
    for name in nodes:
        native_node(resource, name)


def probe(names: list[str], images: list[Path], *, readouts: Path | None = None):
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    if readouts is not None:
        attach_readouts(resource, readouts)
    nodes = {name: native_node(resource, name) for name in names}
    controller = OfflineController()
    tasker = Tasker()
    runtime = Library.version()
    for index, path in enumerate(images):
        controller.frame = read_frame(path)
        if index == 0:
            if not controller.post_connection().wait().succeeded or not tasker.bind(resource, controller):
                raise RuntimeError("无法绑定离线控制器")
        for name, node in nodes.items():
            reco = node["recognition"]
            detail = _run_reco(tasker, reco["type"], reco["param"], controller.frame)
            if detail is None:
                raise RuntimeError(f"{name} 未取得识别详情")
            # post_recognition 只调用识别算法，节点级取反、禁用和流程分支均不参与。
            yield {
                "image": path.as_posix(), "node": name, "maafw": runtime,
                "recognition": reco, "enabled": node["enabled"], "inverse": node["inverse"],
                "hit": detail.hit, "detail": detail.raw_detail,
            }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nodes", nargs="+", help="要测的原生识别节点名")
    parser.add_argument("--image", type=Path, nargs="+", required=True, help="720×1280 PNG，可多张")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        for result in probe(args.nodes, args.image):
            print(json.dumps(result, ensure_ascii=False))
    except (ValueError, OSError, RuntimeError, TypeError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

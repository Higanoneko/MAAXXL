"""把 MXU v2.5.3 给出的覆盖数组交给实际 MFW 解释，仅读取上下文，不运行任何游戏节点。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from maa import Library
from maa.custom_action import CustomAction
from maa.define import LoggingLevelEnum
from maa.resource import Resource
from maa.tasker import Tasker

from check_packaged_activity import pi_environment
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.measure.startup import bind
from package_local_mxu import ROOT, require

PROBE = "MAAXXLReadClientOptions"


def options_from_mxu(checkout: Path, package: Path, pi: dict) -> tuple[dict, dict]:
    """上游 JS 从固定 Git 提交读取，不依赖工作树变动或 node_modules。"""
    script = ROOT / "tools/check_mxu_options.mjs"
    with tempfile.TemporaryDirectory(prefix="maaxxl-pi-") as tmp:
        output = Path(tmp) / "client.json"
        run = subprocess.run(["node", "--experimental-vm-modules", str(script), str(checkout.resolve()),
                              str(package.resolve()), str(output), Library.version()], timeout=60, check=True, stdout=subprocess.PIPE,
                             encoding="utf8")
        data = json.loads(output.read_text(encoding="utf8"))
        stats = json.loads(run.stdout)
    digest = hashlib.sha256((package / "interface.json").read_bytes()).hexdigest()
    require(data["interfaceSha256"] == digest == stats["interfaceSha256"], "MXU 读取了不同的 PI")
    require(len(pi["resource"]) == stats["resources"] == 1 and pi["resource"][0]["name"] == "官服",
            "XXL 必须只有官服资源")
    expected = set(pi["languages"])
    for env in data["environments"]:
        key = env["PI_CLIENT_LANGUAGE"]
        for name, value in pi_environment(package, pi, key).items():
            require(env[name] == value, f"MXU 传给 Agent 的 {name} 与本机验收器不一致")
        expected.remove(key)
    require(not expected, "缺少官服语言环境")
    return data, stats


def fields(patches: list[dict]) -> dict:
    """本 PI 只对 attach 的第一层键作累加，其余选项字段由最后一条覆盖决定。"""
    expected = {}
    for patch in patches:
        for name, values in patch.items():
            item = expected.setdefault(name, {})
            for key, value in values.items():
                if key == "attach":
                    item.setdefault(key, {}).update(value)
                elif key == "next":
                    item[key] = [{"name": n.removeprefix("[JumpBack]").removeprefix("[Anchor]"),
                                  "anchor": "[Anchor]" in n, "jump_back": "[JumpBack]" in n}
                                 for n in value]
                else:
                    item[key] = value
    return expected


def compare(want, got, field: str) -> None:
    if isinstance(want, dict):
        require(isinstance(got, dict) and want.keys() <= got.keys(), f"{field} 缺少预期字段")
        for name, value in want.items():
            compare(value, got[name], f"{field}.{name}")
    else:
        require(type(got) is type(want) and want == got, f"{field} 需要 {want!r}，读到 {got!r}")


class Inspect(CustomAction):
    def __init__(self):
        super().__init__()
        self.targets = ()
        self.observed = {}

    def run(self, context, argv):
        if argv.node_name != PROBE:
            return False
        self.observed = {name: context.get_node_data(name) for name in self.targets}
        return True


def audit(package: Path, pi: dict, data: dict, stats: dict) -> dict:
    """在官服资源上逐项检查客户端传入的覆盖参数。"""
    resource = Resource()
    source = pi["resource"][0]["path"]
    require(source == ["./resource/base"], "官服资源路径不符")
    for path in source:
        require(resource.post_bundle(str((package / path).resolve())).wait().succeeded, "读取资源失败")
    probe = Inspect()
    require(PROBE not in resource.node_list and resource.register_custom_action(PROBE, probe), "探针注册失败")
    require(resource.override_pipeline({PROBE: {"action": {"type": "Custom", "param": {"custom_action": PROBE}},
                                                "next": [], "timeout": 2000}}), "探针初始化失败")
    ctrl, tasker = bind(resource, [np.zeros((1280, 720, 3), dtype=np.uint8)])
    steps = [*data["defaults"], *(t for plan in data["presets"].values() for t in plan), *data["variants"]]
    require(len(steps) == stats["totalCases"], "缺少待测步骤")
    field_count = 0
    for step in steps:
        expected = fields(step["patches"])
        require(step["entry"] in resource.node_list and PROBE not in expected, "测试目标不符")
        probe.targets = tuple(expected)
        probe.observed = {}
        job = tasker.post_task(PROBE, step["patches"]).wait()
        require(job.succeeded and [n.name for n in job.get().nodes] == [PROBE] and not ctrl.inputs, "选项探针异常")
        compare(expected, probe.observed, step["entry"])
        field_count += sum(len(item) for item in expected.values())
    return {**stats, "native": len(steps), "node_fields": field_count, "inputs": len(ctrl.inputs)}


if __name__ == "__main__":
    import argparse
    from package_local_mxu import OUTPUT

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="包含 MXU v2.5.3 提交的 Git 仓库")
    parser.add_argument("--package", type=Path, default=OUTPUT, help="已组装的便携版目录")
    args = parser.parse_args()
    package = args.package.resolve()
    Tasker.set_log_dir(str(ROOT / "debug/mxu-probe"))
    Tasker.set_stdout_level(LoggingLevelEnum.Error)
    pi = json.loads((package / "interface.json").read_text(encoding="utf8"))
    report, summary = options_from_mxu(args.checkout, package, pi)
    print(json.dumps(audit(package, pi, report, summary)))

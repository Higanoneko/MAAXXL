"""组装 MaaFwApp 的 PI、原生库与项目专用配置。签名由独立作业完成。"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

from tools import maafw_release as fw

from . import ABIS, HOST_REV, VARIANTS, abis
from .project import payload, write


def configure(host: Path, inputs: Path, folder: Path, agent: Path, tag: str, variant: str) -> None:
    if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=host, text=True).strip() != HOST_REV:
        raise ValueError("MaaFwApp 版本不符")
    release = fw.load_build(inputs)
    folder.mkdir(parents=True, exist_ok=False)
    payload(fw.ROOT, folder, tag)
    licenses = folder / "licenses"
    shutil.copyfile(host / "LICENSE", licenses / "MaaFwApp.txt")
    for patch in ("maafwapp.patch", "opencv.patch"):
        shutil.copyfile(Path(__file__).with_name(patch), licenses / patch)
    info = {"framework": release.tag, "maafw": release.python, "host": HOST_REV, "sdk": {}}
    targets = abis(variant)
    if {d.name for d in agent.iterdir() if d.is_dir()} != set(targets):
        raise ValueError("Agent 运行时与 APK 架构不匹配")
    for abi in targets:
        bundle = agent / abi / "bundle"
        runtime = json.loads((bundle / "agent-core.json").read_text(encoding="utf-8"))
        if runtime["abi"] != abi or runtime["provides"]["maafw"] != release.python:
            raise ValueError("Agent 与 Android SDK 不配套")
        archive = fw.download_sdk(release, "android", ABIS[abi], host / ".maa-cache")
        info["sdk"][abi] = release.digests[archive.name]
        if abi == targets[0]:
            with ZipFile(archive) as sdk:
                for name in sdk.namelist():
                    if name == "LICENSE.md":
                        (licenses / "MaaFramework.md").write_bytes(sdk.read(name))
                    elif name.startswith("share/licenses/") and not name.endswith("/"):
                        target = licenses / "sdk" / name.removeprefix("share/licenses/")
                        if not target.resolve().is_relative_to(licenses.resolve()):
                            raise ValueError(f"无效的许可文件 {name}")
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(sdk.read(name))
    write(folder / "maafw-version.json", info)
    subprocess.run([sys.executable, "scripts/setup_maa_framework.py", "--skip-download", "--tag", release.tag,
                    "--abi", "all" if variant == "universal" else variant], cwd=host, check=True)
    for abi in targets:
        if not (host / "app/src/main/jniLibs" / abi / "libMaaAgentServer.so").is_file():
            raise ValueError(f"缺少 Android AgentServer {abi}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for option in ("host", "inputs", "folder", "agent"):
        cli.add_argument("--" + option, type=Path, required=True)
    cli.add_argument("--tag", required=True)
    cli.add_argument("--variant", choices=VARIANTS, required=True)
    configure(**vars(cli.parse_args()))

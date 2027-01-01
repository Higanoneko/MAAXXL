"""按一个构建清单组装跨平台安装包，全程不访问本机账号或设备。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import tempfile
import time

if __package__:
    from . import maafw_release as fw
    from .package_guide import write_install_readme
    from .project_payload import copy_project
    from .release import install_target, windows, write_zip
else:
    import maafw_release as fw
    from package_guide import write_install_readme
    from project_payload import copy_project
    from release import install_target, windows, write_zip

ROOT = Path(__file__).resolve().parents[1]
DOTNET_OS = {"win": "win", "macos": "osx", "linux": "linux"}
DOTNET_ARCH = {"aarch64": "arm64", "x86_64": "x64"}


def install_runtime(sdk: Path, dest: Path, os_name: str, arch: str, frontend: Path | None) -> None:
    agents = sdk / "share" / "MaaAgentBinary"
    if os_name == "android":
        shutil.copytree(sdk / "bin", dest, dirs_exist_ok=True)
        shutil.copytree(agents, dest / "MaaAgentBinary")
        return

    rid = f"{DOTNET_OS[os_name]}-{DOTNET_ARCH[arch]}"
    if frontend is not None:
        exe = install_target(os_name, arch).launcher
        if not exe or not (frontend / exe).is_file():
            raise ValueError(f"桌面客户端缺少 {exe}")
        # 客户端自带另一份框架、插件及两套 ADB 工具，均改用本次 SDK。
        excluded = ["runtimes", "plugins", "MaaAgentBinary"]
        if os_name == "win":
            excluded.append(exe)
        shutil.copytree(frontend, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*excluded))
        if os_name == "win":
            windows.brand_launcher(frontend / exe, dest / exe)
        shutil.copytree(agents, dest / "MaaAgentBinary")
    shutil.copytree(sdk / "bin", dest / "runtimes" / rid / "native",
                    ignore=shutil.ignore_patterns("*MaaDbgControlUnit*", "*MaaThriftControlUnit*",
                                                 "*MaaRpc*", "*MaaHttp*", "plugins", "*.node", "*MaaPiCli*"))
    shutil.copytree(agents, dest / "libs" / "MaaAgentBinary")
    if (sdk / "bin/plugins").is_dir():
        shutil.copytree(sdk / "bin/plugins", dest / "plugins" / rid)


def agent_command(os_name: str, arch: str, lock: Path) -> list[str]:
    args = ["run", "--locked", "--no-dev", "--project", "."]
    if (os_name, arch) == ("win", "aarch64"):
        # Windows 11 on Arm 可运行 x64 Python。仅在 OpenCV 未提供 ARM64 wheel 时启用。
        packages = fw.tomllib.loads(lock.read_text(encoding="utf-8"))["package"]
        for package in packages:
            if package["name"] == "opencv-python" and not any(
                wheel["url"].endswith("-win_arm64.whl") for wheel in package.get("wheels", [])
            ):
                args.extend(["--python", "cpython-3.12-windows-x86_64-none"])
                break
    return [*args, "python", "agent/main.py"]


def install_project(root: Path, dest: Path, version: str, lock: Path, os_name: str, arch: str) -> None:
    agent = {"child_exec": "uv", "child_args": agent_command(os_name, arch, lock)}
    copy_project(root, dest, agent=agent, version=version)
    write_install_readme(dest, os_name, version)
    shutil.copyfile(root / "pyproject.toml", dest / "pyproject.toml")
    shutil.copyfile(lock, dest / "uv.lock")


def publish_folder(stage: Path, dest: Path) -> None:
    """Windows 有时会短暂占用刚解压的文件。只重试同一目录的改名，不覆盖已有产物。"""
    delays = iter((0.2, 0.5, 1.0, 2.0))
    while True:
        if dest.exists() or dest.is_symlink():
            raise FileExistsError(f"输出目录已存在 {dest}")
        try:
            stage.rename(dest)
            return
        except PermissionError as error:
            delay = next(delays, None)
            if getattr(error, "winerror", None) not in (5, 32, 33) or delay is None:
                raise
            print(f"目录暂时无法改名，将在 {delay} 秒后重试 {dest}")
            time.sleep(delay)


def build(version: str, os_name: str, arch: str, inputs: Path, dest: Path, cache: Path,
          frontend: Path | None = None, expected: str | None = None) -> None:
    release = fw.load_build(inputs)
    if expected and expected != release.tag:
        raise ValueError(f"期望 {expected}，但清单选择了 {release.tag}")
    if dest.exists():
        raise FileExistsError(f"请指定新的输出目录，避免混入其他版本的文件 {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".assemble-") as tmp:
        sdk, stage = Path(tmp) / "sdk", Path(tmp) / "install"
        fw.stage_sdk(release, os_name, arch, sdk, cache)
        install_runtime(sdk, stage, os_name, arch, frontend)
        install_project(ROOT, stage, version, inputs / "uv.lock", os_name, arch)
        licenses = stage / "licenses"
        if (sdk / "LICENSE.md").is_file():
            shutil.copyfile(sdk / "LICENSE.md", licenses / "MaaFramework.md")
        if (sdk / "share/licenses").is_dir():
            shutil.copytree(sdk / "share/licenses", licenses / "sdk")
        name = release.archive(os_name, arch)
        info = {"framework": release.tag, "maafw": release.python, "archive": name,
                "digest": release.digests[name], "lock": fw.digest(stage / "uv.lock")}
        if info["lock"] != fw.digest(inputs / "uv.lock") or str(fw.locked_version(stage)) != release.python:
            raise ValueError("安装目录中的 Python 依赖不匹配")
        (stage / "maafw-version.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf8")
        publish_folder(stage, dest)
    print(f"{dest} · {version} · {release.tag} · maafw {release.python}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("os", choices=fw.TARGETS)
    parser.add_argument("arch", choices=fw.ARCHES)
    parser.add_argument("--build", type=Path, help="复用同次 CI 的构建清单和 uv.lock，默认先查询并同步上游")
    parser.add_argument("--framework", help="与上游检查任务的输出交叉核对")
    parser.add_argument("--frontend", type=Path, help="解压后的 MFAAvalonia 目录")
    parser.add_argument("--output", type=Path, default=ROOT / "install")
    archives = parser.add_mutually_exclusive_group()
    archives.add_argument("--archive", type=Path, help="指定本地 ZIP 文件路径")
    archives.add_argument("--archive-dir", type=Path, help="按平台、架构、版本和客户端生成发行包")
    parser.add_argument("--cache", type=Path, default=ROOT / "debug/maafw-downloads")
    args = parser.parse_args()
    archive = args.archive
    if args.archive_dir is not None:
        target = install_target(args.os, args.arch)
        if target.client == "MFA" and args.frontend is None:
            parser.error("MFA 发行包需要 --frontend 指向解压后的 MFAAvalonia")
        archive = args.archive_dir / target.archive_name(args.version)
    with tempfile.TemporaryDirectory() as tmp:
        inputs = args.build
        if inputs is None:
            release = fw.upstream()
            fw.sync(release)
            inputs = Path(tmp)
            fw.export_build(release, inputs)
        build(args.version, args.os, args.arch, inputs, args.output, args.cache, args.frontend, args.framework)
    if archive:
        files = (p.relative_to(args.output).as_posix() for p in args.output.rglob("*") if p.is_file())
        write_zip(args.output, archive, files)


if __name__ == "__main__":
    main()

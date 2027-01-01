"""逐包核对分发内容及跨平台一致性，全部通过后才输出 SHA256SUMS。"""

from __future__ import annotations

import argparse
import hashlib
import json
import stat
import zipfile
from pathlib import Path, PurePosixPath

from tools import maafw_release as fw
from tools.android import VARIANTS, apk_name
from tools.android import verify as android
from tools.release import MXU, Target, install_target, runtime, vision, windows
from tools.release import client as mxu

PRIVATE = {"config", "userdata", "debug", "cache", ".git", ".env", ".venv", "__pycache__", "devdocs",
           "test", "tests", ".pytest_cache", "node_modules"}
MXU_FILES = {"MAAXXL.exe", "MXU-LICENSE", "python/python.exe", "maafw/MaaFramework.dll",
                  "python/Lib/site-packages/cv2.pyd", "run_agent.py", "licenses/mxu.patch",
                  *(f"licenses/{name}" for name in vision.LICENSES)}
MIB = 1024 * 1024
COMMON = ("resource/", "agent/", "i18n/")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def archive_names(tag: str) -> dict[str, Target]:
    targets = (install_target(platform, arch, client) for platform in ("win", "linux", "macos")
               for arch in fw.ARCHES for client in ("MXU", "MFA"))
    return {target.archive_name(tag): target for target in targets}


def framework_file(target: Target) -> str:
    name = {"win": "MaaFramework.dll", "linux": "libMaaFramework.so", "macos": "libMaaFramework.dylib"}
    return f"{target.native_dir}/{name[target.platform]}"


def check_machine(header: bytes, target: Target, name: str) -> None:
    """识别 PE、ELF64 与 Mach-O 64 的 CPU 字段，防止交叉编译或打包时混用架构。"""
    if target.platform == "win":
        offset = int.from_bytes(header[60:64], "little")
        valid = header.startswith(b"MZ") and header[offset:offset + 4] == b"PE\0\0"
        machine = int.from_bytes(header[offset + 4:offset + 6], "little")
        expected = {"x86_64": 0x8664, "aarch64": 0xAA64}
    elif target.platform == "linux":
        valid = header.startswith(b"\x7fELF\x02\x01")
        machine = int.from_bytes(header[18:20], "little")
        expected = {"x86_64": 62, "aarch64": 183}
    else:
        valid = header.startswith(b"\xcf\xfa\xed\xfe")
        machine = int.from_bytes(header[4:8], "little")
        expected = {"x86_64": 0x1000007, "aarch64": 0x100000C}
    check(valid and machine == expected[target.arch], f"二进制架构不符 {name} / {target}")


def members(package: zipfile.ZipFile, prefix: str) -> dict[str, str]:
    result = {}
    seen = set()
    for row in package.infolist():
        name = row.filename
        if row.is_dir() and name == prefix:
            continue
        check(name.startswith(prefix), f"归档布局错误 {name}")
        rel = name.removeprefix(prefix).removesuffix("/")
        path = PurePosixPath(rel)
        check(path.parts and path.as_posix() == rel and not path.is_absolute() and ".." not in path.parts
              and ":" not in rel and "\\" not in rel, f"不安全的路径 {name}")
        check(PRIVATE.isdisjoint(part.casefold() for part in path.parts)
              and path.suffix.casefold() not in {".log", ".bak", ".pyc", ".pdb", ".tmp", ".env"}
              and not stat.S_ISLNK(row.external_attr >> 16)
              and rel.casefold() not in seen, f"非发行文件或重复文件 {name}")
        seen.add(rel.casefold())
        if not row.is_dir():
            result[rel] = name
    return result


def inspect(archive: Path, target: Target, tag: str, release: fw.Release, lock_hash: str):
    is_mxu = target.client == "MXU"
    embedded = target == MXU
    with zipfile.ZipFile(archive) as package:
        files = members(package, "MAAXXL/" if is_mxu else "")
        expanded = sum(row.file_size for row in package.infolist())
        print(f"{target} · ZIP {archive.stat().st_size / MIB:.1f} MiB · 解压 {expanded / MIB:.1f} MiB")
        check(not is_mxu or expanded < 300 * MIB, "MXU 包超过 300 MiB，请检查重复依赖")
        check(package.testzip() is None, f"压缩包损坏 {target}")

        def read(name):
            return package.read(files[name])

        pi = json.loads(read("interface.json"))
        check(pi["version"] == tag and pi["name"] == "MAAXXL" and pi["icon"] == "./MAAXXL.png",
              f"项目标识不符 {target}")
        icon = read("MAAXXL.png")
        check(icon.startswith(b"\x89PNG\r\n\x1a\n") and icon == (fw.ROOT / "assets/MAAXXL.png").read_bytes(),
              f"应用图标与项目文件不一致 {target}")
        check(b'id="catalog"' in read("PIPELINES.html"), "离线手册不完整")
        check("EndSession" in {task["entry"] for task in pi["task"]}, "缺少队尾任务")
        info = json.loads(read("maafw/version.json" if embedded else "maafw-version.json"))
        check(info["framework"] == release.tag and info["maafw"] == release.python, f"框架不一致 {target}")
        guide = "使用说明.txt" if embedded else "README.md"
        check(guide in files, f"缺少安装说明 {target}")
        instructions = read(guide).decode("utf-8-sig")
        title = instructions.partition("\n")[0].removeprefix("# ")
        project, _, edition = title.partition(" · ")
        check(project == f"MAAXXL {tag}", f"安装说明与版本不一致 {target}")
        exe = target.launcher
        clients = {"MAAXXL", "MAAXXL.exe", "mxu.exe", "mxu", "MFAAvalonia", "MFAAvalonia.exe"} & files.keys()
        check(exe and clients == {exe}, f"{target} 客户端入口不符 {sorted(clients)}")
        check(edition.partition(" ")[0] == target.client and exe in instructions,
              f"安装说明的客户端或启动文件不符 {target}")
        for name in (exe, framework_file(target)):
            check(name in files, f"缺少二进制文件 {name}")
            with package.open(files[name]) as binary:
                check_machine(binary.read(4096), target, name)
        if target.platform == "win":
            launcher = read(exe)
            check(windows.has_author(launcher), f"启动器作者不符 {target}")
            if is_mxu:
                check(icon in launcher and "MAAXXL.exe".encode("utf-16-le") in launcher,
                      "MXU 版缺少灰猫图标或 MAAXXL 文件属性")
        else:
            check(package.getinfo(files[exe]).external_attr >> 16 & 0o111, f"{target} 客户端丢失可执行权限")
        if is_mxu:
            check({"MXU-LICENSE", "licenses/mxu.patch"} <= files.keys()
                  and read("licenses/mxu.patch") == mxu.PATCH.read_bytes(), "MXU 许可或源码补丁不符")
            check("maafw/MaaAgentBinary/maatouch/universal/maatouch" in files, "MXU 缺少 MaaAgentBinary")
        if embedded:
            check(pi["agent"] == {"child_exec": "./python/python.exe", "child_args": ["-IB", "run_agent.py"]}
                  and MXU_FILES <= files.keys(), f"MXU 包不完整 {MXU_FILES - files.keys()}")
            site = "python/Lib/site-packages/"
            extra = [path for path in files if path.startswith(site)
                     and not runtime.runtime_file(PurePosixPath(path.removeprefix(site)))]
            check(not extra, f"MXU 包包含开发文件 {extra[:4]}")
            check(not any("opencv_videoio" in path.casefold() or path.startswith(
                ("python/Lib/site-packages/PIL/", "python/Lib/site-packages/cv2/")) for path in files),
                "混入了开发环境的完整图像依赖")
            check([p for p in files if "/" not in p and p.lower().endswith(".exe")] == ["MAAXXL.exe"],
                  "MXU 包应只有一个启动入口 MAAXXL.exe")
        else:
            sdk = release.archive(target.platform, target.arch)
            check(info["archive"] == sdk and info["digest"] == release.digests[sdk]
                  and info["lock"] == lock_hash == "sha256:" + hashlib.sha256(read("uv.lock")).hexdigest(),
                  f"SDK 或 Python 快照不符 {target}")
            check(pi["agent"]["child_exec"] == "uv" and "--locked" in pi["agent"]["child_args"],
                  f"{target} 未使用依赖快照")
        shared = {name: hashlib.sha256(read(name)).hexdigest() for name in files
                  if name.startswith(COMMON) or name in ("MAAXXL.png", "PIPELINES.html")}
        check(all(any(key.startswith(part) for key in shared) for part in COMMON), "缺少共享组件")
        return {key: value for key, value in pi.items() if key != "agent"}, shared


def verify(folder: Path, tag: str, inputs: Path, tools: Path) -> None:
    release = fw.load_build(inputs)
    lock_hash = fw.digest(inputs / "uv.lock")
    expected = archive_names(tag)
    mobile = {apk_name(tag, variant): variant for variant in VARIANTS}
    packages = expected.keys() | mobile.keys()
    actual = {p.name for p in folder.iterdir() if p.suffix.lower() in {".zip", ".apk"}}
    check(actual == packages, f"缺少或多出发行包 {actual ^ packages}")
    reference = None
    for name, target in sorted(expected.items()):
        archive = folder / name
        payload = inspect(archive, target, tag, release, lock_hash)
        if reference is None:
            reference = payload
        if payload != reference:
            changed = []
            for group, before, after in zip(("interface.json", "文件"), reference, payload):
                keys = [k for k in before.keys() | after.keys()
                        if k not in before or k not in after or before[k] != after[k]]
                if keys:
                    changed.append(f"{group} {len(keys)} 项 {sorted(keys)[:8]}")
            raise ValueError(f"{name} 与其他包不同，" + "，".join(changed))
        print(f"{target} / {tag} / {release.tag} / {len(payload[0]['task'])} tasks")
    codes = {android.verify(folder / name, tag, variant, release, tools) for name, variant in mobile.items()}
    check(len(codes) == 1, "Android 各架构版本号不一致")
    lines = [f"{fw.digest(folder / name).removeprefix('sha256:')}  {name}\n" for name in sorted(packages)]
    (folder / "SHA256SUMS").write_text("".join(lines), encoding="ascii", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("tag")
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--tools", type=Path, required=True, help="Android SDK build-tools 目录")
    args = parser.parse_args()
    verify(args.folder, args.tag, args.build, args.tools)

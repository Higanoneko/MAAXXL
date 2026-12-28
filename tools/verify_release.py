"""逐包核对分发内容及跨平台一致性，全部通过后才输出 SHA256SUMS。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import zipfile

if __package__:
    from . import maafw_release as fw
else:
    import maafw_release as fw


PORTABLE = "win-x86_64-portable"
PRIVATE = {"config", "userdata", "debug", "cache", ".git", ".env", ".venv", "__pycache__", "devdocs"}
COMMON = ("resource/", "agent/", "i18n/")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def archive_names(tag: str) -> dict[str, str]:
    targets = [f"{os_name}-{arch}" for os_name in fw.TARGETS for arch in fw.ARCHES]
    return {f"MAAXXL-{target}-{tag}.zip": target for target in (*targets, PORTABLE)}


def members(package: zipfile.ZipFile, prefix: str) -> dict[str, str]:
    result = {}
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
              and path.suffix.casefold() not in {".log", ".bak", ".pyc"}
              and rel not in result, f"非发行文件或重复文件 {name}")
        if not row.is_dir():
            result[rel] = name
    return result


def inspect(archive: Path, target: str, tag: str, release: fw.Release, lock_hash: str):
    portable = target == PORTABLE
    with zipfile.ZipFile(archive) as package:
        files = members(package, "MAAXXL/" if portable else "")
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
        info = json.loads(read("maafw/version.json" if portable else "maafw-version.json"))
        check(info["framework"] == release.tag and info["maafw"] == release.python, f"框架不一致 {target}")
        if portable:
            check(pi["agent"] == {"child_exec": "./python/python.exe", "child_args": ["-IB", "run_agent.py"]}
                  and {"mxu.exe", "MXU-LICENSE", "python/python.exe", "maafw/MaaFramework.dll"} <= files.keys(),
                  "便携包不完整")
        else:
            sdk = release.archive(*target.split("-"))
            check(info["archive"] == sdk and info["digest"] == release.digests[sdk]
                  and info["lock"] == lock_hash == "sha256:" + hashlib.sha256(read("uv.lock")).hexdigest(),
                  f"SDK 或 Python 快照不符 {target}")
            check(pi["agent"]["child_exec"] == "uv" and "--locked" in pi["agent"]["child_args"],
                  "通用包未使用依赖快照")
            if not target.startswith("android-"):
                exe = "MFAAvalonia.exe" if target.startswith("win-") else "MFAAvalonia"
                check(exe in files, f"缺少桌面客户端 {target}")
        shared = {name: hashlib.sha256(read(name)).hexdigest() for name in files
                  if name.startswith(COMMON) or name in ("MAAXXL.png", "PIPELINES.html")}
        check(all(any(key.startswith(part) for key in shared) for part in COMMON), "缺少共享组件")
        return {key: value for key, value in pi.items() if key != "agent"}, shared


def verify(folder: Path, tag: str, inputs: Path) -> None:
    release = fw.load_build(inputs)
    lock_hash = fw.digest(inputs / "uv.lock")
    expected = archive_names(tag)
    actual = {p.name for p in folder.glob("*.zip")}
    check(actual == expected.keys(), f"缺少或多出发行包 {actual ^ expected.keys()}")
    reference = None
    lines = []
    for name, target in sorted(expected.items()):
        archive = folder / name
        payload = inspect(archive, target, tag, release, lock_hash)
        if reference is None:
            reference = payload
        check(reference == payload, f"{name} 的任务、语言、资源、手册或 Agent 与其他包不同")
        lines.append(f"{fw.digest(archive).removeprefix('sha256:')}  {name}\n")
        print(f"{target} / {tag} / {release.tag} / {len(payload[0]['task'])} tasks")
    (folder / "SHA256SUMS").write_text("".join(lines), encoding="ascii", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("tag")
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    verify(args.folder, args.tag, args.build)

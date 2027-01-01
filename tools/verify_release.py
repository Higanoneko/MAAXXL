"""逐包核对分发内容及跨平台一致性，全部通过后才输出 SHA256SUMS。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import stat
import zipfile

if __package__:
    from . import maafw_release as fw
    from .release import MXU, Target, client as mxu, install_target, runtime, vision, windows
else:
    import maafw_release as fw
    from release import MXU, Target, client as mxu, install_target, runtime, vision, windows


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
    targets = [install_target(platform, arch) for platform in fw.TARGETS for arch in fw.ARCHES]
    return {target.archive_name(tag): target for target in (*targets, MXU)}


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
        info = json.loads(read("maafw/version.json" if is_mxu else "maafw-version.json"))
        check(info["framework"] == release.tag and info["maafw"] == release.python, f"框架不一致 {target}")
        guide = "使用说明.txt" if is_mxu else "README.md"
        check(guide in files, f"缺少安装说明 {target}")
        instructions = read(guide).decode("utf-8-sig")
        title = instructions.partition("\n")[0].removeprefix("# ")
        project, _, edition = title.partition(" · ")
        check(project == f"MAAXXL {tag}", f"安装说明与版本不一致 {target}")
        exe = target.launcher
        clients = {"MAAXXL.exe", "MFAAvalonia", "MFAAvalonia.exe"} & files.keys()
        check(clients == ({exe} if exe else set()), f"{target} 客户端入口不符 {sorted(clients)}")
        if exe:
            check(edition.partition(" ")[0] == target.client and exe in instructions,
                  f"安装说明的客户端或启动文件不符 {target}")
        if is_mxu:
            check(pi["agent"] == {"child_exec": "./python/python.exe", "child_args": ["-IB", "run_agent.py"]}
                  and MXU_FILES <= files.keys(), f"MXU 包不完整 {MXU_FILES - files.keys()}")
            check(read("licenses/mxu.patch") == mxu.PATCH.read_bytes(), "MXU 源码补丁不符")
            site = "python/Lib/site-packages/"
            extra = [path for path in files if path.startswith(site)
                     and not runtime.runtime_file(PurePosixPath(path.removeprefix(site)))]
            check(not extra, f"MXU 包包含开发文件 {extra[:4]}")
            check(not any("opencv_videoio" in path.casefold() or path.startswith(
                ("python/Lib/site-packages/PIL/", "python/Lib/site-packages/cv2/")) for path in files),
                "混入了开发环境的完整图像依赖")
            check([p for p in files if "/" not in p and p.lower().endswith(".exe")] == ["MAAXXL.exe"],
                  "MXU 包应只有一个启动入口 MAAXXL.exe")
            client = read("MAAXXL.exe")
            check(windows.has_author(client), "MXU 版启动器作者不符")
            check(icon in client and "MAAXXL.exe".encode("utf-16-le") in client,
                  "MXU 版缺少灰猫图标或 MAAXXL 文件属性")
        else:
            sdk = release.archive(target.platform, target.arch)
            check(info["archive"] == sdk and info["digest"] == release.digests[sdk]
                  and info["lock"] == lock_hash == "sha256:" + hashlib.sha256(read("uv.lock")).hexdigest(),
                  f"SDK 或 Python 快照不符 {target}")
            check(pi["agent"]["child_exec"] == "uv" and "--locked" in pi["agent"]["child_args"],
                  f"{target} 未使用依赖快照")
            if exe:
                if target.platform == "win":
                    check(windows.has_author(read(exe)), f"MFA 启动器作者不符 {target}")
                else:
                    check(package.getinfo(files[exe]).external_attr >> 16 & 0o111,
                          f"{target} 客户端丢失可执行权限")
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
        if payload != reference:
            changed = []
            for group, before, after in zip(("interface.json", "文件"), reference, payload):
                keys = [k for k in before.keys() | after.keys()
                        if k not in before or k not in after or before[k] != after[k]]
                if keys:
                    changed.append(f"{group} {len(keys)} 项 {sorted(keys)[:8]}")
            raise ValueError(f"{name} 与其他包不同，" + "，".join(changed))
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

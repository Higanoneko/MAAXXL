"""以 Android Agent Core 提供 CPython 和 NumPy。MaaFW 的纯 Python 源码与本次 SDK 同步。"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from tools import maafw_release as fw
from tools.release import vision

from . import ABIS, CORE, CORE_TAG, HEADERS
from .build_cv import build


def download(url: str, file: Path, expected: str) -> Path:
    if not file.exists():
        with urlopen(url, timeout=120) as response, file.open("xb") as dst:
            shutil.copyfileobj(response, dst)
    if fw.digest(file) != expected:
        raise ValueError(f"{file.name} 的 SHA-256 与固定版本不符")
    return file


def core(root: Path, abi: str) -> Path:
    name = f"agent-core-3.13.15-{abi}.tar.gz"
    archive = root / name
    if not archive.exists():
        subprocess.run(["gh", "release", "download", CORE_TAG, "--repo", "Aliothmoon/MaaAgentCoreAndroid",
                        "--pattern", name, "--dir", root], check=True)
    if fw.digest(archive) != "sha256:" + CORE[abi]:
        raise ValueError("Android Python 内核校验失败")
    with tarfile.open(archive) as package:
        for member in package:
            if not (member.isfile() or member.isdir()) or not member.name.startswith(abi + "/"):
                raise ValueError(f"内核中出现预期外的文件 {member.name}")
            package.extract(member, root, filter="data")
    return root / abi / "bundle"


def headers(work: Path, abi: str) -> None:
    name = f"target-3.13.16-0-{abi}.zip"
    archive = download("https://repo.maven.apache.org/maven2/com/chaquo/python/target/3.13.16-0/" + name,
                       work / name, "sha256:" + HEADERS[abi])
    with ZipFile(archive) as z:
        for item in z.namelist():
            if item.startswith("include/python3.13/") and item.endswith(".h"):
                z.extract(item, work / "headers")


def binding_files(inputs: Path, work: Path) -> dict[str, bytes]:
    packages = fw.tomllib.loads((inputs / "uv.lock").read_text(encoding="utf-8"))["package"]
    maa, = (p for p in packages if p["name"] == "maafw")
    wheel, = (f for f in maa["wheels"] if "manylinux" in f["url"] and f["url"].endswith("_x86_64.whl"))
    archive = download(wheel["url"], work / "maafw.whl", wheel["hash"])
    with ZipFile(archive) as z:
        files = {n: z.read(n) for n in z.namelist() if n.startswith("maa/") and n.endswith(".py")}
    # PEP 738 的 CPython 报告 Android，而 MaaFW v6.1.0-rc.1 的动态库名表仅有 Linux。
    # 沿用 Agent Core 的做法，只在库名选择处适配，不伪装系统或导入桌面二进制。
    key = "maa/library.py"
    before = b"        platform_type = platform.system().lower()"
    if files[key].count(before) != 1 or b'"android"' in files[key]:
        raise ValueError("MaaFW 库加载方式有变化，请复核 Android 绑定")
    files[key] = files[key].replace(before, before + b'\n        if platform_type == "android":\n            platform_type = LINUX')
    return files


def synchronize(bundle: Path, abi: str, inputs: Path) -> None:
    version = fw.load_build(inputs).python
    manifest = bundle / "agent-core.json"
    info = json.loads(manifest.read_text(encoding="utf-8"))
    if info["abi"] != abi or info["pyAbiTag"] != "cp313" or info["provides"]["numpy"] != "2.3.2":
        raise ValueError("Agent Core ABI 改变，请复核 OpenCV 编译参数")
    files = binding_files(inputs, bundle.parent)
    site = bundle / "site-packages"
    if set(files) != {p.relative_to(site).as_posix() for p in (site / "maa").rglob("*") if p.is_file()}:
        raise ValueError("Agent Core 的绑定文件清单有变化")
    for name, data in files.items():
        (site / name).write_bytes(data)
    info["provides"].update({"maafw": version, "opencv-python": vision.TAG})
    info["sourceCore"] = CORE_TAG
    manifest.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")


def assemble(host: Path, source: Path, ndk: Path, inputs: Path, work: Path, abi: str, out: Path) -> None:
    work.mkdir(parents=True, exist_ok=True)
    folder = work / abi
    bundle = core(work, abi)
    synchronize(bundle, abi, inputs)
    cv = folder / "cv2.so"
    if not cv.exists():
        headers(folder, abi)
        build(source, ndk, folder, abi, 3)
    subprocess.run([sys.executable, host / "scripts/build_agent_bundle.py", "--abi", abi,
                    "--core", work, "--out", out, "--work", work / "stage"], check=True)
    final = out / abi / "bundle"
    shutil.copyfile(cv, final / "site-packages/cv2.so")
    for name, path in vision.LICENSES.items():
        dest = final / "licenses" / name
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(source / path, dest)
    with ZipFile(final / "site-packages/pure.zip") as z:
        if "maa/agent/agent_server.py" not in z.namelist():
            raise ValueError("Android 运行时缺少 MaaFW AgentServer")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("host", "source", "ndk", "inputs", "work", "out"):
        parser.add_argument("--" + arg, required=True, type=Path)
    parser.add_argument("--abi", choices=ABIS, required=True)
    assemble(**vars(parser.parse_args()))

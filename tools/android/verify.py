"""验证 APK 的 Android 身份、原生架构、离线 Python 和实际装入的项目文件。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from tools import maafw_release as fw

from . import ABIS, CERT_SHA256, HOST_REV, PACKAGE, VARIANTS, abis, apk_name
from .project import payload


def require(valid, message: str) -> None:
    if not valid:
        raise ValueError(message)


def android_tools(archive: Path, variant: str, tag: str, build_tools: Path, signed: bool) -> str:
    aapt = build_tools / ("aapt.exe" if os.name == "nt" else "aapt")
    info = subprocess.check_output([aapt, "dump", "badging", archive]).decode("utf-8", "replace")
    manifest = re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'", info, re.MULTILINE)
    require(manifest and manifest[1] == PACKAGE and manifest[3] == tag.removeprefix("v") and int(manifest[2]) > 0,
            "Android 包名或版本错误")
    require("sdkVersion:'29'" in info, "Android 后台虚拟屏要求最低 Android 10")
    require(("application-label:'MAAXXL'" in info or "application: label='MAAXXL'" in info)
            and "launchable-activity: name='com.aliothmoon.maafw.MainActivity'" in info
            and "application-debuggable" not in info, "APK 缺少正式启动入口")
    native = re.search(r"^native-code: (.*)$", info, re.MULTILINE)
    require(native and set(re.findall("'([^']+)'", native[1])) == set(abis(variant)), "APK ABI 声明不匹配")
    if signed:
        signer = build_tools / ("apksigner.bat" if os.name == "nt" else "apksigner")
        report = subprocess.check_output([signer, "verify", "--verbose", "--print-certs", archive],
                                         encoding="utf-8", errors="replace")
        fingerprints = re.findall(r"Signer #\d+ certificate SHA-256 digest: (\w+)", report)
        require(fingerprints == [CERT_SHA256] and re.search(r"Verified using v[23] scheme .*: true", report),
                "APK 发布证书或签名方案不符")
    return manifest[2]


def check_display_presets(apk: ZipFile) -> None:
    """核对宿主实际编入的 BuildConfig。加载错 profile 会回退到横屏预设。"""
    missing = {b"720P|720|1280|240", b"1080P|1080|1920|360"}
    for name in apk.namelist():
        if re.fullmatch(r"classes\d*\.dex", name):
            dex = apk.read(name)
            # DEX 的 ASCII 字符串前缀是单字节长度，结尾是 NUL。
            missing = {p for p in missing if bytes([len(p)]) + p + b"\0" not in dex}
            if not missing:
                return
    raise ValueError(f"APK 缺少竖屏预设 {sorted(missing)}")


def elf(blob: bytes, abi: str, path: str) -> None:
    machine = int.from_bytes(blob[18:20], "little")
    require(blob.startswith(b"\x7fELF\x02\x01") and machine == {"arm64-v8a": 183, "x86_64": 62}[abi],
            f"{path} 与 {abi} 不符")


def runtime(agent: ZipFile, native: ZipFile, abi: str, binding_version: str) -> None:
    for lib in ("libMaaFramework.so", "libMaaAgentServer.so", "libMaaAndroidNativeControlUnit.so",
                "libonnxruntime.so", "libfastdeploy_ppocr.so"):
        name = f"lib/{abi}/{lib}"
        elf(native.read(name), abi, name)
    prefix = abi + "/"
    for file in ("bin/python3", "prefix/lib/libpython3.13.so", "site-packages/cv2.so"):
        data = agent.read(prefix + file)
        elf(data, abi, file)
        if file.endswith("cv2.so"):
            require(b"PyInit_cv2" in data and b"libpython3.13.so" in data, "OpenCV 缺少 Python 入口")
    info = json.loads(agent.read(prefix + "agent-core.json"))
    require(info["abi"] == abi and info["provides"]["maafw"] == binding_version, "Python 绑定版本不符")
    require(any(n.startswith(prefix + "site-packages/numpy/_core/_multiarray_umath") and n.endswith(".so")
                for n in agent.namelist()), "缺少 NumPy")
    with ZipFile(BytesIO(agent.read(prefix + "site-packages/pure.zip"))) as pure:
        require("maa/agent/agent_server.py" in pure.namelist() and b'"android"' in pure.read("maa/library.py"),
                "缺少 Android AgentServer 绑定")


def verify(archive: Path, tag: str, variant: str, release: fw.Release, tools: Path, *, signed: bool = True) -> str:
    code = android_tools(archive, variant, tag, tools, signed)
    supported = set(abis(variant))
    with ZipFile(archive) as apk:
        require(apk.testzip() is None and len(apk.namelist()) == len(set(apk.namelist())), "APK 损坏或存在重名文件")
        require({p.split("/")[1] for p in apk.namelist() if p.startswith("lib/")} == supported,
                "APK 原生库列表错误")
        check_display_presets(apk)
        descriptor = json.loads(apk.read("assets/agent/agent-runtime.json"))
        item, = descriptor["runtimes"]
        require(item["location"] == "bundle" and item["executable"] == "bin/python3"
                and item["args"] == ["-u", "agent/main.py"] and item["env"]["MAAFW_BINARY_PATH"] == "{nativeLibs}",
                "Python 启动参数错误")
        binary = apk.read("assets/agent/bundle.zip")
        require(hashlib.sha256(binary).hexdigest() == apk.read("assets/agent.fingerprint").decode().strip(),
                "Agent 指纹不匹配")
        with ZipFile(BytesIO(binary)) as agent:
            require({n.split("/")[0] for n in agent.namelist() if not n.endswith("/")} == supported,
                    "Agent 与 Android 架构不一致")
            for abi in supported:
                runtime(agent, apk, abi, release.python)
        with ZipFile(BytesIO(apk.read("assets/pi.zip"))) as pi, TemporaryDirectory() as tmp:
            from tools.verify_release import members

            files = members(pi, "")
            info = json.loads(pi.read("maafw-version.json"))
            expected = {abi: release.digests[release.archive("android", ABIS[abi])] for abi in supported}
            require(info == {"framework": release.tag, "maafw": release.python, "host": HOST_REV, "sdk": expected},
                    "APK 构建清单不符")
            folder = Path(tmp)
            payload(fw.ROOT, folder, tag)
            project = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}
            required = {name for name in project if not name.startswith("licenses/")}
            require({name for name in files if not name.startswith("licenses/")} == required | {"maafw-version.json"},
                    "APK 项目文件清单与源码不一致")
            require({"licenses/MaaFwApp.txt", "licenses/maafwapp.patch", "licenses/opencv.patch"} <= files.keys(),
                    "APK 缺少宿主许可或补丁")
            for patch in ("maafwapp.patch", "opencv.patch"):
                require(pi.read("licenses/" + patch) == Path(__file__).with_name(patch).read_bytes(),
                        f"Android 源码补丁不符 {patch}")
            for name in required:
                require(pi.read(name) == (folder / name).read_bytes(), f"APK 项目内容变化 {name}")
    print(f"{archive.name} · {PACKAGE} · {code} · {release.tag} · {', '.join(sorted(supported))}")
    return code


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    cli.add_argument("tag")
    cli.add_argument("variant", choices=VARIANTS)
    cli.add_argument("--build", type=Path, required=True)
    cli.add_argument("--tools", type=Path, required=True)
    cli.add_argument("--unsigned", action="store_true")
    args = cli.parse_args()
    verify(args.folder / apk_name(args.tag, args.variant), args.tag, args.variant,
           fw.load_build(args.build), args.tools, signed=not args.unsigned)

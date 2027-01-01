r"""构建 Windows MXU 目录，默认同步最新版 MaaFramework。离线复现本机环境可用 --offline。

在项目根运行 .venv\Scripts\python.exe tools/package_local_mxu.py，可加 --zip 创建干净的压缩包。
更新前退出这个副本的 MXU。只替换脚本生成且未被修改的文件树，
保留 config、cache、debug 等用户目录。
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from importlib import metadata
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# 隔离解释器的 ._pth 不包含校验脚本所在目录。
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

if __package__:
    from .release import client, native, portable_name, runtime, vision, write_zip
else:
    from release import client, native, portable_name, runtime, vision, write_zip

MXU_VERSION = client.TAG.removeprefix("v")
OUTPUT = ROOT / "debug" / "MAAXXL-local"
MANIFEST = ".maaxxl-local.json"
CLIENT = "MAAXXL.exe"
LEGACY_CLIENT = "mxu.exe"
PREVIOUS_CLIENTS = (LEGACY_CLIENT, CLIENT.lower())
OWNED = (CLIENT, "MXU-LICENSE", "licenses", "LICENSE", "MAAXXL.png", "interface.json", "i18n", "resource", "agent",
         "python", "maafw", "run_agent.py", "使用说明.txt", "PIPELINES.html")


def require(ok: object, message: str) -> None:
    if not ok:
        raise RuntimeError(message)


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def brand_client(source: Path, out: Path) -> None:
    """为 Windows 各缩放档准备图标。原始 256 像素图由资源工具直接嵌入。"""
    from PIL import Image

    logo = out / "MAAXXL.png"
    icons = BytesIO()
    with Image.open(logo) as image:
        require(image.size == (256, 256) and image.mode == "RGBA", "灰猫图标应为 256 × 256 RGBA")
        image.save(icons, format="ICO", sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 96, 128)])
    subprocess.run(["node", ROOT / "tools/brand_mxu.mjs", source, logo, out / CLIENT],
                   input=icons.getvalue(), check=True, timeout=60)


def assemble(out: Path, framework: str, *, version: str | None = None, offline: bool = False) -> None:
    if __package__:
        from .package_guide import write_portable_readme
        from .project_payload import copy_project
    else:
        from package_guide import write_portable_readme
        from project_payload import copy_project

    out.mkdir(exist_ok=True)
    mxu = native.prepare(client, offline=offline)
    runtime.install(out, native.prepare(vision, offline=offline))
    from packaging.version import Version
    write_json(out / "maafw/version.json", {"framework": framework, "maafw": str(Version(metadata.version("maafw")))})
    agent = {"child_exec": "./python/python.exe", "child_args": ["-IB", "run_agent.py"]}
    pi = copy_project(ROOT, out, agent=agent, version=version)
    shutil.copyfile(mxu / "MXU-LICENSE", out / "MXU-LICENSE")
    shutil.copyfile(client.PATCH, out / "licenses/mxu.patch")
    brand_client(mxu / LEGACY_CLIENT, out)
    (out / "run_agent.py").write_text(
        'import os, runpy\n'
        'os.environ["MAAFW_BINARY_PATH"] = os.path.abspath("maafw")\n'
        'runpy.run_path("agent/main.py", run_name="__main__")\n',
        encoding="utf-8",
    )
    write_portable_readme(out, pi["version"], MXU_VERSION, framework)


def review_presets(out: Path) -> None:
    """审核安装目录里的实际选项与词表。不加载开发回放计划。"""
    if __package__:
        from .pipeline_nodes import read_json
        from .reward_review import review_claims
        from .default_profiles import review_profiles
        from .check_interface_i18n import validate as validate_client_languages
        from .sync_recognition_i18n import sync
    else:
        from pipeline_nodes import read_json
        from reward_review import review_claims
        from default_profiles import review_profiles
        from check_interface_i18n import validate as validate_client_languages
        from sync_recognition_i18n import sync

    from work.catalog import load_catalog

    sync(out / "resource/base")
    base = out / "resource/base"
    load_catalog(base / "data/work_crew.csv", base / "i18n/work_titles.csv")
    pi = read_json(out / "interface.json")
    review_profiles(pi)
    validate_client_languages(out, pi)
    review_claims(pi)


def verify_images(folder: Path) -> int:
    """验证全部随包图片，包括由 Agent 动态取用的模板。"""
    import cv2
    from utils.images import read_image

    total = 0
    for path in folder.rglob("*.png"):
        try:
            read_image(path, cv2.IMREAD_UNCHANGED)
        except ValueError as exc:
            raise OSError(f"无法解码模板 {path}") from exc
        total += 1
    require(total, "没有识别模板")
    return total


def framework_symbols(exe: bytes) -> set[bytes]:
    """提取独立的原生符号。Rust 会把相邻的库名和其他非 NUL 结尾的常量拼在一起。"""
    return set(re.findall(rb"(?<![A-Za-z0-9_])Maa[A-Za-z0-9]{3,120}(?=\x00)", exe))


def probe() -> None:
    """由暂存目录的隔离解释器执行。只加载资源和启动本机 Agent，不创建控制器。"""
    os.environ["MAAFW_BINARY_PATH"] = str(Path("maafw").resolve())
    sys.path.insert(0, str(Path("agent").resolve()))
    from verify_install import handshake
    import cv2
    import numpy as np

    require(cv2.__version__ == vision.TAG and Path(cv2.__file__).name == "cv2.pyd", "未加载精简视觉模块")
    tile = np.arange(64, dtype=np.uint8).reshape(8, 8)
    score = cv2.matchTemplate(tile, tile[:4, :4], cv2.TM_CCOEFF_NORMED)
    require(score.shape == (5, 5) and score[0, 0] > .99, "模板匹配异常")

    exe = Path(CLIENT).read_bytes()
    require(not Path(LEGACY_CLIENT).exists() and Path("MAAXXL.png").read_bytes() in exe,
            "便携包启动文件或内嵌图标不符")
    require(f"ProductVersion\0{MXU_VERSION}\0".encode("utf-16-le") in exe, "MXU 版本不符")
    libs = [ctypes.WinDLL(str(p.resolve())) for p in map(Path, (
        "maafw/MaaFramework.dll", "maafw/MaaToolkit.dll",
        "maafw/MaaAgentClient.dll", "maafw/MaaAgentServer.dll",
    ))]
    symbols = framework_symbols(exe)
    missing = [s for s in symbols if not any(hasattr(dll, s.decode()) for dll in libs)]
    require({b"MaaTaskerCreate", b"MaaAgentClientCreate", b"MaaResourceCreate"} <= symbols and not missing,
            f"MXU 依赖检查失败 {missing}")
    require(Path("maafw/MaaAgentBinary/maatouch/universal/maatouch").is_file(), "缺 MaaAgentBinary")
    pi = json.loads(Path("interface.json").read_text(encoding="utf-8"))
    require(set(pi["languages"]) == {"zh_cn", "zh_tw", "en_us", "ja_jp", "ko_kr"}, "缺少界面语言")
    for lang, filename in pi["languages"].items():
        text = json.loads(Path(filename).read_text(encoding="utf-8"))
        require(all(text.get(t["label"][1:]) and text.get(t["description"][1:]) for t in pi["task"]),
                f"{lang} 任务文本缺失")
        require(all(text.get(g["label"][1:]) for g in pi["group"]), f"{lang} 分组文本缺失")
    groups = {g["name"] for g in pi["group"]}
    require(all(len(t.get("group", [])) == 1 and t["group"][0] in groups for t in pi["task"]), "任务分组缺失")
    tasks = {task["name"]: task["entry"] for task in pi["task"]}
    require(len(tasks) == len(pi["task"]), "PI 任务重名")
    for preset in pi["preset"]:
        require(all(task["name"] in tasks for task in preset["task"]), "预设引用了未知任务")

    for path in dict.fromkeys(p for r in pi["resource"] for p in r["path"]):
        print(f"{path}: {verify_images(Path(path) / 'image')} PNG")
        for model in ("", "ko_kr"):
            for name in ("keys.txt", "det.onnx", "rec.onnx"):
                file = Path(path) / "model/ocr" / model / name
                require(file.is_file() and file.stat().st_size > 0, f"缺 OCR 模型 {file}")
    print(f"MXU {MXU_VERSION} ({len(symbols)} symbols)")
    handshake(Path.cwd(), pi, portable=True)


def fingerprint(folder: Path, *, allow_previous_layout: bool = False) -> dict[str, str]:
    # Windows 的 exists() 无法区分大小写。使用目录项原名与清单核对。
    launchers = [p.name for p in folder.iterdir() if p.name.lower() in PREVIOUS_CLIENTS]
    allowed = (CLIENT, *PREVIOUS_CLIENTS) if allow_previous_layout else (CLIENT,)
    require(len(launchers) == 1 and launchers[0] in allowed, f"启动文件名应为 {CLIENT}，实际为 {launchers}")
    files = {}
    for name in OWNED:
        if name == CLIENT:
            name = launchers[0]
        root = folder / name
        require(not root.is_symlink() and not root.is_junction(), str(root))
        # 升级时允许旧版本没有语言包、手册、图标或许可目录。旧清单仍需与当前磁盘内容逐文件相符。
        if allow_previous_layout and name in ("i18n", "PIPELINES.html", "MAAXXL.png", "licenses") and not root.exists():
            continue
        require(root.exists(), str(root))
        for path in root.rglob("*") if root.is_dir() else (root,):
            require(not path.is_symlink() and not path.is_junction(), str(path))
            if path.is_file():
                files[path.relative_to(folder).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def publish(out: Path, *, fresh: Path | None = None) -> None:
    """校验暂存成功后才更新。只移动生成目录，避免删除用户配置或遗留旧节点。"""
    current = fingerprint(out)
    write_json(out / MANIFEST, current)
    dest = OUTPUT if fresh is None else fresh
    # 新目录用独占创建，打包期间若有同名目录出现也不能接管其中的文件。
    dest.mkdir(exist_ok=fresh is None)
    require(not dest.is_symlink() and not dest.is_junction(), "输出目录为链接")
    previous = {}
    if any(dest.iterdir()):
        marker = dest / MANIFEST
        previous = fingerprint(dest, allow_previous_layout=True)
        require(marker.is_file() and json.loads(marker.read_text(encoding="utf-8")) == previous,
                f"{dest} 存在非本工具生成或修改过的文件，请先备份并移走该目录")
    # 只更新有变化的组件。资源更新时不替换相同的客户端、解释器和 DLL。
    changed = {Path(name).parts[0] for name in current.keys() | previous.keys()
               if current.get(name) != previous.get(name)}
    if not changed:
        return
    backup = out.parent / "previous"
    backup.mkdir()
    moved = []
    try:
        # 旧启动文件只有被原清单逐字节确认后才参与迁移。失败时连同原清单一起回滚。
        for name in (*PREVIOUS_CLIENTS, *OWNED, MANIFEST):
            if name != MANIFEST and name not in changed:
                continue
            target = dest / name
            if target.exists():
                target.rename(backup / name)
            if name in PREVIOUS_CLIENTS:
                continue
            (out / name).rename(target)
            moved.append(name)
    except Exception:
        for name in moved:
            (dest / name).rename(out / name)
        for path in backup.iterdir():
            path.rename(dest / path.name)
        raise


def _replace_output(source: Path, target: Path) -> None:
    """Windows 上临时文件刚关闭时可能短暂共享冲突。其它写入错误立即上报。"""
    for delay in (0.04, 0.12, 0.36, 0.8):
        try:
            source.replace(target)
            return
        except PermissionError as error:
            if getattr(error, "winerror", None) not in (5, 32, 33):
                raise
            time.sleep(delay)
    source.replace(target)


def _publish_archive(staged: Path, checksum: Path, target: Path) -> None:
    """先发布小文件。ZIP 无法替换时恢复原校验文件，避免新包配上旧摘要。"""
    sidecar = target.with_suffix(".zip.sha256")
    require(not sidecar.is_symlink() and not sidecar.is_junction(), "校验文件是链接")
    previous = staged.parent / "previous.sha256"
    if sidecar.exists():
        previous.write_bytes(sidecar.read_bytes())
    digest = checksum.read_bytes()
    _replace_output(checksum, sidecar)
    try:
        _replace_output(staged, target)
    except OSError:
        # 仅回滚本次写入的摘要。外部程序已经改写时，不覆盖它的内容。
        if sidecar.is_file() and not sidecar.is_symlink() and sidecar.read_bytes() == digest:
            if previous.exists():
                _replace_output(previous, sidecar)
            else:
                sidecar.unlink()
        raise


def archive(out: Path, version: str | None = None) -> Path:
    """仅归档通过检查的本机构建产物，不包含运行配置、缓存、日志或设备截图。"""
    files = fingerprint(out)
    require(files == json.loads((out / MANIFEST).read_text(encoding="utf-8")), "打包内容已变动")
    target = out.parent / portable_name(version)
    if version:
        pi = json.loads((out / "interface.json").read_text(encoding="utf-8"))
        require(pi["version"] == version, "归档版本与任务版本不一致")
    with tempfile.TemporaryDirectory(prefix=".archive-", dir=out.parent) as tmp:
        staged = Path(tmp) / target.name
        write_zip(out, staged, files, prefix="MAAXXL/")
        with zipfile.ZipFile(staged) as bundle:
            for name, expected in files.items():
                with bundle.open(f"MAAXXL/{name}") as member:
                    require(hashlib.file_digest(member, "sha256").hexdigest() == expected, name)
        with staged.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        checksum = staged.with_suffix(".zip.sha256")
        checksum.write_text(f"{digest}  {target.name}\n", encoding="ascii", newline="\n")
        _publish_archive(staged, checksum, target)
    return target


def main(*, make_zip: bool = False, offline: bool = False, fresh: Path | None = None,
         version: str | None = None) -> None:
    if version is not None:
        portable_name(version)  # 在下载或写入输出目录之前拒绝无效的版本。
    dest = OUTPUT if fresh is None else fresh.absolute()
    if fresh is not None:
        require(not (dest.exists() or dest.is_symlink() or dest.is_junction()), f"新客户端目录已存在：{dest}")
    require(sys.platform == "win32" and sys.maxsize > 2**32 and sys.version_info >= (3, 12),
            "请使用本机 Windows x64 的项目 .venv，打包脚本需要 Python 3.12 或更新版本")
    if __package__:
        from . import maafw_release as fw
    else:
        import maafw_release as fw
    selected = None if offline else fw.upstream()
    if selected:
        fw.sync(selected)
    framework = fw.check_runtime(tag=selected.tag if selected else None)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".mxu-", dir=dest.parent) as tmp:
        out = Path(tmp) / "payload"
        assemble(out, framework, version=version, offline=offline)
        review_presets(out)
        env = dict(os.environ, PYTHONUTF8="1")
        subprocess.run([sys.executable, "tools/validate_refs.py", out / "resource"], cwd=ROOT,
                       check=True, env=env)
        subprocess.run([sys.executable, "tools/validate_schema.py", "--schema-dir", "deps/tools",
                        "--resource-dirs", out / "resource", "--interface-files", out / "interface.json"],
                       cwd=ROOT, check=True, env=env)
        subprocess.run([out / "python/python.exe", "-IB", "-X", "utf8", Path(__file__).resolve(), "--probe"],
                       cwd=out, check=True, timeout=60, env=env)
        publish(out, fresh=dest if fresh is not None else None)
    print(dest / CLIENT)
    if (dest / "config/mxu-MAAXXL.json").is_file():
        print("检测到原有 MXU 队列，打包未改动配置。首次启动前请备份并核对场次、用药和购买选项。")
        print(".venv/Scripts/python.exe tools/check_mxu_queues.py debug/MAAXXL-local/config/mxu-MAAXXL.json")
    if make_zip:
        print(archive(dest, version))


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        probe()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--zip", action="store_true", help="归档并逐文件核验，不包含配置和日志")
        parser.add_argument("--offline", action="store_true", help="使用已同步且验证一致的项目环境")
        parser.add_argument("--fresh-dir", type=Path, help="写入全新客户端目录，若目录已存在则停止。ZIP 仍生成在其上一级")
        parser.add_argument("--version", help="指定 v 开头的版本并使用正式归档名，省略时按源码 PI 构建本地包")
        args = parser.parse_args()
        main(make_zip=args.zip, offline=args.offline, fresh=args.fresh_dir,
             version=args.version)

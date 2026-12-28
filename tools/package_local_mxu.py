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
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MXU_VERSION = "2.5.3"
MXU = ROOT.parent / f"MXU-win-x86_64-v{MXU_VERSION}"
MXU_SHA256 = "976d826058a870013f192a74fe8179590c4fc5c2c31736b65fddb2f26992fb25"
OUTPUT = ROOT / "debug" / "MAAXXL-local"
MANIFEST = ".maaxxl-local.json"
OWNED = ("mxu.exe", "MXU-LICENSE", "licenses", "LICENSE", "MAAXXL.png", "interface.json", "i18n", "resource", "agent",
         "python", "maafw", "run_agent.py", "使用说明.txt", "PIPELINES.html")


def require(ok: object, message: str) -> None:
    if not ok:
        raise RuntimeError(message)


def copy(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def runtime_distributions():
    """导出当前平台实际需要的运行依赖，包括后续上游新增的传递依赖。"""
    from packaging.requirements import Requirement

    rows = subprocess.check_output(
        ["uv", "export", "--locked", "--offline", "--no-dev", "--no-hashes", "--no-emit-project",
         "--no-header", "--no-annotate"], cwd=ROOT, encoding="utf-8",
    )
    for line in rows.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        requirement = Requirement(line)
        if requirement.marker is not None and not requirement.marker.evaluate():
            continue
        dist = metadata.distribution(requirement.name)
        require(requirement.specifier.contains(dist.version, prereleases=True),
                f"依赖不匹配，要求 {requirement}，已安装 {dist.version}")
        yield dist


def runtime(out: Path) -> None:
    """独立 CPython，._pth 排除本机 PYTHONPATH 和用户 site-packages。"""
    base = Path(sys.base_prefix)
    py = out / "python"
    version = f"python{sys.version_info.major}{sys.version_info.minor}"
    for name in ("python.exe", "python3.dll", f"{version}.dll", "LICENSE.txt",
                 "vcruntime140.dll", "vcruntime140_1.dll"):
        copy(base / name, py / name)
    for path in (base / "DLLs").iterdir():
        if path.suffix.lower() in (".pyd", ".dll") and not path.name.startswith(("tcl", "_tkinter")):
            copy(path, py / "DLLs" / path.name)
    with zipfile.ZipFile(py / f"{version}.zip", "w") as stdlib:
        for path in (base / "Lib").rglob("*.py"):
            rel = path.relative_to(base / "Lib")
            if rel.parts[0].split(".")[0] not in sys.stdlib_module_names:
                continue
            if not {"test", "tests", "ensurepip", "idlelib", "tkinter", "venv"}.intersection(rel.parts):
                stdlib.write(path, rel.as_posix())
    (py / f"{version}._pth").write_text(f".\nDLLs\n{version}.zip\nLib/site-packages\n", encoding="ascii")

    # 只取已安装 wheel 的 RECORD 中声明的运行文件及许可证。
    for dist in runtime_distributions():
        require(dist.files, f"{dist.name} 缺少安装文件清单")
        for rel in dist.files:
            if rel.is_absolute() or {"..", "tests", "test", "__pycache__"}.intersection(rel.parts):
                continue
            if rel.parts[0].endswith(".dist-info") and "license" not in rel.as_posix().lower():
                continue
            dest = py / "Lib" / "site-packages" / rel
            if rel.parts[:2] == ("maa", "bin"):
                if "plugins" in rel.parts:
                    continue
                dest = out / "maafw" / rel.relative_to("maa/bin")
            elif rel.parts[0] == "MaaAgentBinary":
                dest = out / "maafw" / rel
            copy(dist.locate_file(rel), dest)


def install_mxu(out: Path, *, download: bool) -> None:
    """本机构建可使用已有客户端。CI 只读固定版本的官方压缩包，校验后只取两个文件。"""
    files = {"mxu.exe": "mxu.exe", "LICENSE": "MXU-LICENSE"}
    if not download:
        for name, target in files.items():
            copy(MXU / name, out / target)
        return
    archive = out.parent / (MXU.name + ".zip")
    subprocess.run(["gh", "release", "download", f"v{MXU_VERSION}", "-R", "MaaXYZ/MXU",
                    "-p", archive.name, "-D", str(archive.parent)], check=True, timeout=300)
    with archive.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == MXU_SHA256, "MXU 压缩包摘要不符")
    out.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive) as package:
        for name, target in files.items():
            with package.open(name) as src, (out / target).open("xb") as dest:
                shutil.copyfileobj(src, dest)


def assemble(out: Path, framework: str, *, version: str | None = None, download: bool = False) -> None:
    if __package__:
        from .project_payload import copy_project
    else:
        from project_payload import copy_project

    install_mxu(out, download=download)
    runtime(out)
    from packaging.version import Version
    write_json(out / "maafw/version.json", {"framework": framework, "maafw": str(Version(metadata.version("maafw")))})
    agent = {"child_exec": "./python/python.exe", "child_args": ["-IB", "run_agent.py"]}
    pi = copy_project(ROOT, out, agent=agent, version=version)
    (out / "run_agent.py").write_text(
        'import os, runpy\n'
        'os.environ["MAAFW_BINARY_PATH"] = os.path.abspath("maafw")\n'
        'runpy.run_path("agent/main.py", run_name="__main__")\n',
        encoding="utf-8",
    )
    (out / "使用说明.txt").write_text(
        f"MAAXXL {pi['version']} 便携版 · MXU {MXU_VERSION} · MaaFramework {framework}\n"
        "打开 PIPELINES.html 可离线搜索任务、默认选项和消耗说明。手册支持五种语言，不会修改任务队列。\n"
        "启动 mxu.exe，选择安卓设备，在「添加任务」按分组选择。XXL 仅有官服。Emoji 只用于显示和区分任务。\n"
        "仅支持 9∶16 竖屏。客户端和游戏识别支持简中、繁中、英语、日语和韩语。请先核对设备和账号。\n"
        "升级前备份个人队列。旧任务的选项不会自动迁移，请重新添加改名或拆分的任务并检查资源用量。\n"
        "体力按柜台实际可领次数领完，含月卡额外机会。常驻单抽只有确认免费才抽一次，需券时提示今日已抽取并跳过。两项都不读取个人档案。\n"
        "「扩展日常」增加公会和自动打工。打工先领报酬，再按奖励和加成逐项自动编队补到 5 项在岗。一键整批超额时改为逐项派遣。\n"
        "队尾添加一次「领取奖励」即可领取每日、每周及其活跃宝箱、里程碑、已激活月卡和当期活动任务奖励。不补日活、不续费。通行证尚未接入。\n"
        "刷关前可单独加「领取每日任务体力」，提前领取每日任务奖励。满 20 活跃可领 20 体力，游戏会一并领取其他已解锁宝箱。\n"
        "单独添加每日市集时金币和折扣购买默认开启，折扣可能消耗虹石。只领取免费品请关闭两项。打工市集默认关闭兑换，预选金酒铃和虹石。\n"
        "日常培欲先领产出，再补空舱、换下 MAX 并默认自动选舱用一次 PLAY。仅收取请选择「只领取」。自动抽取 XP 卡请手动打开目标舱室，默认可能耗尽紫券，不用虹石。\n"
        "主线刷取可选普通、困难和指定关卡。各类复刷默认用当前体力，先用速通票，缺票后转逐场战斗。可手填场数。困难受关卡次数限制，工坊和健身各最多 3 场，指定分类未开放时提示并跳过，不替换关卡。\n"
        "素材预设最多消耗 120 体力、6 张速通票和两类入场券各 3 张。刷取不补充资源。全能试炼属于一次性推关。\n"
        "推关仅在三星后继续。用药默认关闭，限识别到主线或活动 10 体力关的情况。开启后先小后大，可能用尽库存，不消耗虹石。\n"
        "连续推关、刷当前关和全能试炼推关从准备页开始。集结之塔请先配置两支队伍，进一次战斗后退出至准备页再启动。秘境结束会检查星箱并记录楼层。\n"
        "「关闭游戏」请放在队尾，默认只停止 XXL。可选退出 MAAXXL，或通过模拟器自带 ADB 关闭本机当前实例（MuMu、雷电、夜神、逍遥）。退出会停止本客户端的全部队列。\n"
        "普通任务会先确认主页。转场最多重试两轮。旧版 userdata 可能含账号或设备信息。请勿公开个人配置、记录和调试截图。\n"
        "运行需要 Windows x64、WebView2 和设备可用的 ADB。Python 和 Agent 已内置。\n"
        "更新请解压至新目录，保留原有配置和用户记录。游戏图标及游戏素材归原权利人所有，本项目为非官方助手。\n"
        f"MXU 使用未修改的上游客户端，许可见 MXU-LICENSE。对应源码 https://github.com/MaaXYZ/MXU/tree/v{MXU_VERSION}\n"
        f"框架及绑定源码 https://github.com/MaaXYZ/MaaFramework/tree/{framework}\n",
        encoding="utf-8-sig",
    )


def review_presets(out: Path) -> None:
    """逐项审核免费预设，单独核实只领奖和每日素材选项，不启动任何任务。"""
    if __package__:
        from . import replay_preset
        from .check_interface_i18n import validate as validate_client_languages
        from .sync_recognition_i18n import sync
    else:
        import replay_preset
        from check_interface_i18n import validate as validate_client_languages
        from sync_recognition_i18n import sync

    from quests.audit import titles

    sync(out / "resource/base")
    require(len(titles(out / "resource/base/i18n/quests.csv")) == 30, "日周任务标题缺失")
    pi = replay_preset.read_json(out / "interface.json")
    require([p["name"] for p in pi["preset"]] == [*replay_preset.PRESETS, replay_preset.MATERIAL_PRESET],
            "预设列表或顺序不符")
    validate_client_languages(out, pi)
    replay_preset.review_materials(pi)
    replay_preset.review_claims(pi)
    for name, expected in replay_preset.PRESETS.items():
        steps = replay_preset.load_plan(name, assets=out)
        require(len(steps) == len(expected), f"{name} 有未启用的任务")


def verify_images(folder: Path) -> int:
    """验证全部随包图片，包括由 Agent 动态取用的模板。"""
    from PIL import Image
    total = 0
    for path in folder.rglob("*.png"):
        with Image.open(path) as image:
            require(image.format == "PNG", f"非 PNG 模板 {path}")
            image.verify()
        total += 1
    require(total, "没有识别模板")
    return total


def probe() -> None:
    """由暂存目录的隔离解释器执行。只加载资源和启动本机 Agent，不创建控制器。"""
    os.environ["MAAFW_BINARY_PATH"] = str(Path("maafw").resolve())
    # 内置 Python 以 -I 启动，只为共用核验脚本显式加入工具目录。
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from verify_install import handshake

    exe = Path("mxu.exe").read_bytes()
    require(f"ProductVersion\0{MXU_VERSION}\0".encode("utf-16-le") in exe, "MXU 版本不符")
    libs = [ctypes.WinDLL(str(p.resolve())) for p in map(Path, (
        "maafw/MaaFramework.dll", "maafw/MaaToolkit.dll",
        "maafw/MaaAgentClient.dll", "maafw/MaaAgentServer.dll",
    ))]
    symbols = set(re.findall(rb"Maa[A-Za-z0-9]{3,120}(?=\x00)", exe))
    missing = [s for s in symbols if not any(hasattr(dll, s.decode()) for dll in libs)]
    require(symbols and not missing, f"MXU 依赖检查失败 {missing}")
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
    files = {}
    for name in OWNED:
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
        for name in (*OWNED, MANIFEST):
            if name != MANIFEST and name not in changed:
                continue
            target = dest / name
            if target.exists():
                target.rename(backup / name)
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


def archive(out: Path) -> Path:
    """仅归档通过检查的本机构建产物，不包含运行配置、缓存、日志或设备截图。"""
    files = fingerprint(out)
    require(files == json.loads((out / MANIFEST).read_text(encoding="utf-8")), "打包内容已变动")
    target = out.parent / "MAAXXL-win-x64-local.zip"
    with tempfile.TemporaryDirectory(prefix=".archive-", dir=out.parent) as tmp:
        staged = Path(tmp) / target.name
        with zipfile.ZipFile(staged, "x", zipfile.ZIP_DEFLATED, compresslevel=5) as bundle:
            for name in sorted(files):
                bundle.write(out / name, f"MAAXXL/{name}")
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
         version: str | None = None, download: bool = False) -> None:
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
        assemble(out, framework, version=version, download=download)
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
    print(dest / "mxu.exe")
    if (dest / "config/mxu-MAAXXL.json").is_file():
        print("检测到原有 MXU 队列，打包未改动配置。首次启动前请备份并核对场次、用药和购买选项。")
        print(".venv/Scripts/python.exe tools/check_mxu_queues.py debug/MAAXXL-local/config/mxu-MAAXXL.json")
    if make_zip:
        print(archive(dest))


if __name__ == "__main__":
    if sys.argv[1:] == ["--probe"]:
        probe()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--zip", action="store_true", help="归档并逐文件核验，不包含配置和日志")
        parser.add_argument("--offline", action="store_true", help="使用已同步且验证一致的项目环境")
        parser.add_argument("--fresh-dir", type=Path, help="写入全新客户端目录，若目录已存在则停止。ZIP 仍生成在其上一级")
        parser.add_argument("--version", help="本次构建的项目版本，省略时使用源码 PI")
        parser.add_argument("--download-mxu", action="store_true", help="用 gh 下载并核验官方 MXU 客户端")
        args = parser.parse_args()
        main(make_zip=args.zip, offline=args.offline, fresh=args.fresh_dir,
             version=args.version, download=args.download_mxu)

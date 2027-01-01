"""将依赖快照组装为隔离的 Windows Python 运行时。"""

from __future__ import annotations

from importlib import metadata
from pathlib import Path, PurePath
import shutil
import subprocess
import sys

from . import vision, write_zip

ROOT = Path(__file__).resolve().parents[2]


def require(ok: object, message: str) -> None:
    if not ok:
        raise RuntimeError(message)


def copy(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)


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


def runtime_file(rel: PurePath) -> bool:
    """只收取 wheel 的运行文件与许可。NumPy 的 _pytesttester.py 是导入时依赖，仍需保留。"""
    if rel.is_absolute() or {"..", "tests", "test", "__pycache__"}.intersection(rel.parts):
        return False
    if rel.parts[0].endswith(".dist-info"):
        return "license" in rel.as_posix().lower()
    if rel.suffix in {".pyi", ".pyc", ".pdb", ".h", ".hpp", ".pxd", ".pyx", ".lib"}:
        return False
    if rel.name in {"py.typed", "conftest.py"}:
        return False
    if rel.parts[0] == "numpy":
        if len(rel.parts) > 1 and rel.parts[1] in {"f2py", "distutils", "testing", "_pyinstaller"}:
            return False
        if rel.name == "testutils.py" or rel.name.partition(".")[0].endswith("_tests"):
            return False
    return True


def install(out: Path, cv: Path) -> None:
    """独立 CPython，._pth 排除本机 PYTHONPATH 和用户 site-packages。"""
    base = Path(sys.base_prefix)
    py = out / "python"
    version = f"python{sys.version_info.major}{sys.version_info.minor}"
    for name in ("python.exe", "python3.dll", f"{version}.dll", "LICENSE.txt",
                 "vcruntime140.dll", "vcruntime140_1.dll"):
        copy(base / name, py / name)
    for path in (base / "DLLs").iterdir():
        if path.suffix.lower() in (".pyd", ".dll") and not path.name.startswith(("_remote_debugging", "tcl", "_tkinter", "_test")):
            copy(path, py / "DLLs" / path.name)
    lib = base / "Lib"
    excluded = {"test", "tests", "ensurepip", "idlelib", "tkinter", "turtledemo", "venv",
                "pydoc_data", "pdb.py", "unittest", "doctest.py"}
    modules = (p.relative_to(lib) for p in lib.rglob("*.py"))
    write_zip(lib, py / f"{version}.zip", (
        rel.as_posix() for rel in modules
        if rel.parts[0].split(".")[0] in sys.stdlib_module_names and excluded.isdisjoint(rel.parts)
    ))
    (py / f"{version}._pth").write_text(f".\nDLLs\n{version}.zip\nLib/site-packages\n", encoding="ascii")

    # wheel 中包含完整 GUI、视频插件和训练模块。便携版使用同版本的独立图像模块。
    site = py / "Lib/site-packages"
    copy(cv / "cv2.pyd", site / "cv2.pyd")
    for name in vision.LICENSES:
        copy(cv / name, out / "licenses" / name)

    for dist in runtime_distributions():
        if dist.name.lower().replace("_", "-") == "opencv-python":
            continue
        require(dist.files, f"{dist.name} 缺少安装文件清单")
        for rel in dist.files:
            if not runtime_file(rel):
                continue
            dest = site / rel
            if rel.parts[:2] == ("maa", "bin"):
                if "plugins" in rel.parts:
                    continue
                dest = out / "maafw" / rel.relative_to("maa/bin")
            elif rel.parts[0] == "MaaAgentBinary":
                dest = out / "maafw" / rel
            copy(dist.locate_file(rel), dest)

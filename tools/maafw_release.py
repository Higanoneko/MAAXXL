"""构建时只选一次上游版本。uv、原生包、Schema 和 Maa Tools 使用同一发布。"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from urllib.request import Request, urlopen

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

from packaging.version import Version

ROOT = Path(__file__).resolve().parents[1]
REPO = "MaaXYZ/MaaFramework"
TARGETS = ("win", "linux", "macos", "android")
ARCHES = ("x86_64", "aarch64")
TAG = re.compile(r"v\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.\d+)?")


@dataclass(frozen=True)
class Release:
    tag: str
    digests: dict[str, str]

    @property
    def python(self) -> str:
        return str(Version(self.tag))

    def archive(self, os_name: str, arch: str) -> str:
        if os_name not in TARGETS or arch not in ARCHES:
            raise ValueError("不支持的平台")
        return f"MAA-{os_name}-{arch}-{self.tag}.zip"

    @classmethod
    def parse(cls, tag: str, digests: dict[str, str]) -> Release:
        if not TAG.fullmatch(tag):
            raise ValueError(f"无法映射 MaaFramework 发布标签 {tag!r}")
        release = cls(tag, digests)
        for os_name in TARGETS:
            for arch in ARCHES:
                name = release.archive(os_name, arch)
                if not re.fullmatch(r"sha256:[a-f0-9]{64}", digests.get(name) or ""):
                    raise ValueError(f"{name} 未发布或缺少 SHA-256，不能混用其他版本")
        return release


def latest(rows: list[dict]) -> Release:
    """包含公开预发布版。不要因为最新版本缺少产物而静默退回旧版。"""
    public = [row for row in rows if row["draft"] is False and row.get("published_at")]
    if not public:
        raise ValueError("未找到已发布的 MaaFramework")
    row = max(public, key=lambda item: (item["published_at"], item["id"]))
    return Release.parse(row["tag_name"], {a["name"]: a.get("digest") for a in row["assets"]
                                            if a["name"].startswith("MAA-") and a["name"].endswith(".zip")})


def upstream() -> Release:
    endpoint = f"repos/{REPO}/releases?per_page=30"
    if shutil.which("gh"):
        result = subprocess.run(["gh", "api", endpoint], stdout=subprocess.PIPE, timeout=90, check=False)
        if result.returncode == 0:
            return latest(json.loads(result.stdout))
    request = Request(f"https://api.github.com/{endpoint}", headers={"User-Agent": "MAAXXL-build"})
    with urlopen(request, timeout=45) as response:
        return latest(json.load(response))


def locked_version(root: Path = ROOT) -> Version:
    lock = tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))
    matches = [row for row in lock["package"] if row["name"] == "maafw"]
    if len(matches) != 1:
        raise ValueError("uv.lock 必须只包含一个跨平台 maafw 版本")
    return Version(matches[0]["version"])


def check_runtime(root: Path = ROOT, tag: str | None = None) -> str:
    from maa import Library

    actual = Library.version()
    expected = locked_version(root)
    if (not TAG.fullmatch(actual) or (tag is not None and actual != tag)
            or Version(actual) != expected or Version(metadata.version("maafw")) != expected):
        raise ValueError(f"版本不一致，原生库 {actual}，Python {metadata.version('maafw')}，"
                         f"uv.lock {expected}，发布标签 {tag}")
    return actual


def update_lock(release: Release, root: Path = ROOT) -> None:
    """只更新 maafw。先在临时副本中解析并校验，PyPI 未同步时保留原锁文件。"""
    with tempfile.TemporaryDirectory(prefix=".maafw-", dir=root) as tmp:
        work = Path(tmp)
        for name in ("pyproject.toml", "uv.lock"):
            shutil.copyfile(root / name, work / name)
        subprocess.run(["uv", "lock", "--upgrade-package", f"maafw=={release.python}"], cwd=work, check=True)
        if locked_version(work) != Version(release.tag):
            raise ValueError("uv 没有解析到与本次发布一致的 Python 包")
        subprocess.run(["uv", "lock", "--check"], cwd=work, check=True)
        if (work / "uv.lock").read_bytes() != (root / "uv.lock").read_bytes():
            (work / "uv.lock").replace(root / "uv.lock")


def sync(release: Release, root: Path = ROOT) -> None:
    print(f"MaaFramework {release.tag} / maafw {release.python}", flush=True)
    update_lock(release, root)
    try:
        subprocess.run(["uv", "sync", "--locked", "--inexact"], cwd=root, check=True)
    except subprocess.CalledProcessError as error:
        raise RuntimeError("Python 同步失败，未生成构建清单。若动态库被占用，请先退出本项目的 Agent "
                           "或停止相应的 maafw-cli 会话后再试。") from error


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            result.update(chunk)
    return "sha256:" + result.hexdigest()


def export_build(release: Release, folder: Path, root: Path = ROOT) -> None:
    if locked_version(root) != Version(release.tag):
        raise ValueError("发布版本和 Python 锁文件不一致")
    folder.mkdir(parents=True, exist_ok=True)
    lock = folder / "uv.lock"
    shutil.copyfile(root / "uv.lock", lock)
    manifest = {"tag": release.tag, "python": release.python, "lock": digest(lock), "assets": release.digests}
    (folder / "maafw.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")


def load_build(folder: Path) -> Release:
    info = json.loads((folder / "maafw.json").read_text(encoding="utf8"))
    release = Release.parse(info["tag"], info["assets"])
    if (info["python"] != release.python or digest(folder / "uv.lock") != info["lock"]
            or locked_version(folder) != Version(release.tag)):
        raise ValueError("构建清单中的 Python 版本或锁文件校验失败")
    return release


def download_sdk(release: Release, os_name: str, arch: str, cache: Path) -> Path:
    """桌面安装器与 Android 宿主共享同一份校验后的 SDK。"""
    name = release.archive(os_name, arch)
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / name
    if not archive.exists():
        subprocess.run(["gh", "release", "download", release.tag, "--repo", REPO,
                        "--pattern", name, "--dir", str(cache)], check=True)
    if digest(archive) != release.digests[name]:
        raise ValueError(f"{name} 与上游 SHA-256 不符")
    return archive


def stage_sdk(release: Release, os_name: str, arch: str, dest: Path, cache: Path) -> None:
    """只展开本次发布的运行文件及 Schema，保留 Linux 和 macOS 的可执行位。"""
    import zipfile

    archive = download_sdk(release, os_name, arch, cache)
    name = archive.name
    dest.mkdir(parents=True, exist_ok=False)
    with zipfile.ZipFile(archive) as bundle:
        for entry in bundle.infolist():
            if entry.filename != "LICENSE.md" and not entry.filename.startswith(
                    ("bin/", "share/MaaAgentBinary/", "share/licenses/", "tools/")):
                continue
            if ("\\" in entry.filename or ".." in entry.filename.split("/")
                    or not (dest / entry.filename).resolve().is_relative_to(dest.resolve())):
                raise ValueError(f"非法路径 {entry.filename}")
            path = Path(bundle.extract(entry, dest))
            if entry.external_attr >> 16 & 0o111:
                path.chmod(0o755)
    pattern = {"win": "{}.dll", "macos": "lib{}.dylib"}.get(os_name, "lib{}.so")
    modules = [pattern.format(key) for key in ("MaaFramework", "MaaAgentClient", "MaaAgentServer")]
    for file in ("tools/pipeline.schema.json", "tools/interface.schema.json",
                 "share/MaaAgentBinary/maatouch/universal/maatouch", *("bin/" + m for m in modules)):
        if not (dest / file).is_file() or not (dest / file).stat().st_size:
            raise ValueError(f"{name} 缺少 {file}")
    print(f"{name} {release.digests[name]}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    update = commands.add_parser("sync", help="查询上游，更新 maafw 和当前工作副本的 uv.lock")
    update.add_argument("--export", type=Path, help="为同次构建的所有平台输出版本、摘要和锁文件")
    verify = commands.add_parser("verify", help="核对本机锁文件、Python 包与实际加载的动态库")
    verify.add_argument("--build", type=Path)
    stage = commands.add_parser("stage", help="核验构建清单后下载并解压对应平台的 MaaFramework")
    stage.add_argument("build", type=Path)
    stage.add_argument("os", choices=TARGETS)
    stage.add_argument("arch", choices=ARCHES)
    stage.add_argument("dest", type=Path)
    stage.add_argument("--cache", type=Path, default=ROOT / "debug/maafw-downloads")
    args = parser.parse_args()
    if args.action == "sync":
        release = upstream()
        sync(release)
        if args.export:
            export_build(release, args.export)
    elif args.action == "verify":
        print(check_runtime(tag=load_build(args.build).tag if args.build else None))
    else:
        stage_sdk(load_build(args.build), args.os, args.arch, args.dest, args.cache)


if __name__ == "__main__":
    main()

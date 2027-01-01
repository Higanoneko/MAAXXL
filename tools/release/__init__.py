"""发布包组装与原生依赖。仅供构建机使用。"""

import os
import re
import time
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

VERSION = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.+_-]+)?")


@dataclass(frozen=True)
class Target:
    """桌面发行包按客户端区分。无客户端的 Android SDK 目录仅供开发。"""

    platform: str
    arch: str
    client: Literal["MXU", "MFA"] | None

    @property
    def launcher(self) -> str | None:
        if self.client == "MXU":
            return "MAAXXL.exe" if self.platform == "win" else "MAAXXL"
        if self.client == "MFA":
            return "MFAAvalonia.exe" if self.platform == "win" else "MFAAvalonia"
        return None

    @property
    def native_dir(self) -> str:
        if self.client == "MXU":
            return "maafw"
        if self.client == "MFA":
            os_name = "osx" if self.platform == "macos" else self.platform
            cpu = {"aarch64": "arm64", "x86_64": "x64"}[self.arch]
            return f"runtimes/{os_name}-{cpu}/native"
        return "."

    def archive_name(self, version: str | None = None) -> str:
        if version is not None and not VERSION.fullmatch(version):
            raise ValueError(f"非法版本 {version!r}")
        suffix = f"-{self.client}" if self.client else ""
        return f"MAAXXL-{self.platform}-{self.arch}-{version or 'local'}{suffix}.zip"

    def __str__(self) -> str:
        return f"{self.platform}-{self.arch} · {self.client or 'Android 集成包'}"


MXU = Target("win", "x86_64", "MXU")


def install_target(platform: str, arch: str, client: Literal["MFA", "MXU"] = "MFA") -> Target:
    if platform == "android":
        if client == "MXU":
            raise ValueError("Android 安装包使用 MaaFwApp")
        return Target(platform, arch, None)
    return Target(platform, arch, client)


def _zip_timestamp() -> tuple[int, ...] | None:
    """CI 传入提交时间。本机未指定时保留各文件的修改时间。"""
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch is None:
        return None
    if not re.fullmatch(r"[0-9]{1,10}", epoch):
        raise ValueError("SOURCE_DATE_EPOCH 应为非负整数秒")
    # ZIP 的 DOS 时间范围为 1980 至 2107 年，精度为两秒。
    value = max(int(epoch), 315532800)
    if value > 4354819199:
        raise ValueError("SOURCE_DATE_EPOCH 超出 ZIP 时间范围")
    return time.gmtime(value - value % 2)[:6]


def write_zip(root: Path, target: Path, names: Iterable[str], *, prefix: str = "") -> None:
    """两种发布包都显式标记非 ASCII 文件名的 UTF-8 编码，保留 Unix 文件模式。"""
    root = root.resolve()
    if target.resolve().is_relative_to(root):
        raise ValueError("归档必须放在安装目录之外")
    entries = sorted(names)
    if not entries:
        raise ValueError("没有要打包的文件")
    for name in entries:
        file = root / name
        path = PurePosixPath(prefix + name)
        if (path.is_absolute() or ".." in path.parts or ":" in path.as_posix() or "\\" in name
                or file.is_symlink() or not file.resolve().is_relative_to(root) or not file.is_file()):
            raise ValueError(f"归档文件不在安装目录内 {name}")
    stamp = _zip_timestamp()
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED, compresslevel=9) as bundle:
        for name in entries:
            source = root / name
            if stamp is None:
                bundle.write(source, prefix + name)
                continue
            info = zipfile.ZipInfo.from_file(source, prefix + name, strict_timestamps=False)
            info.date_time = stamp
            bundle.writestr(info, source.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)

"""为两种 Windows 启动器写入发行者，只操作构建暂存目录。"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import subprocess

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib


ROOT = Path(__file__).resolve().parents[2]


def project_author() -> str:
    with (ROOT / "pyproject.toml").open("rb") as file:
        author, = tomllib.load(file)["project"]["authors"]
    return author["name"]


def has_author(exe: bytes) -> bool:
    # VERSIONINFO 的 UTF-16 键值按 DWORD 对齐，CompanyName 键后有两个字节填充。
    # 写入时由 resedit 逐字段复核。归档和隔离解释器再检查打包的是否为同一份启动器。
    return f"CompanyName\0\0{project_author()}\0".encode("utf-16-le") in exe


def brand_launcher(source: Path, target: Path, *, logo: Path | None = None) -> None:
    args = ["node", ROOT / "tools/brand_windows.mjs", source, target, project_author()]
    icons = BytesIO()
    if logo is not None:
        from PIL import Image

        with Image.open(logo) as image:
            if image.size != (256, 256) or image.mode != "RGBA":
                raise ValueError("灰猫图标应为 256 × 256 RGBA")
            image.save(icons, format="ICO", sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 96, 128)])
        args.append(logo)
    subprocess.run(args, input=icons.getvalue(), check=True, timeout=60)

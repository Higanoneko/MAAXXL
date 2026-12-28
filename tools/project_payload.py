"""两种客户端共用一份项目载荷。只从固定的项目目录读取运行所需文件。"""

from __future__ import annotations

import json
from pathlib import Path
import shutil

import jsonc

if __package__:
    from .configure import configure_ocr_model, copy_release_resources
    from .package_guide import write_guide
else:
    from configure import configure_ocr_model, copy_release_resources
    from package_guide import write_guide

ICON = "MAAXXL.png"


def interface_for(source: dict, agent: dict, version: str | None = None) -> dict:
    """客户端只替换启动方式和构建版本，不改写选项、预设或开发环境的 PI。"""
    if source.get("name") != "MAAXXL" or source.get("icon") != f"./{ICON}":
        raise ValueError("缺少 MAAXXL 项目名称或图标")
    return {**source, "agent": agent, "version": version or source["version"]}


def copy_project(root: Path, dest: Path, *, agent: dict, version: str | None = None) -> dict:
    assets = root / "assets"
    source = jsonc.loads((assets / "interface.json").read_text(encoding="utf-8"))
    pi = interface_for(source, agent, version)
    configure_ocr_model(assets)
    copy_release_resources(assets / "resource", dest / "resource")
    shutil.copyfile(root / "LICENSE", dest / "LICENSE")
    (dest / "licenses").mkdir(exist_ok=True)
    for name in ("GPL-3.0.txt", "MaaCommonAssets.txt", "SOURCES.md"):
        shutil.copyfile(root / "licenses" / name, dest / "licenses" / name)
    shutil.copyfile(assets / ICON, dest / ICON)
    (dest / "i18n").mkdir(exist_ok=True)
    for path in sorted((assets / "i18n").glob("*.json")):
        shutil.copyfile(path, dest / "i18n" / path.name)
    for path in (root / "agent").rglob("*.py"):
        rel = path.relative_to(root)
        if not {"test", "tests", "__pycache__", ".venv"}.intersection(rel.parts):
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest / rel)
    (dest / "interface.json").write_text(json.dumps(pi, ensure_ascii=False, indent=4) + "\n",
                                         encoding="utf-8", newline="\n")
    write_guide(dest, pi)
    return pi

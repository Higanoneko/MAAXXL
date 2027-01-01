"""准备 Windows 构建输入。只缓存成品和许可证，版本、配方或 ABI 变化后分开构建。"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from . import client, vision


CACHE = Path(__file__).resolve().parents[2] / "deps/portable"


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def identity(recipe) -> str:
    abi = vision.abi() if recipe is vision else "windows-x64"
    keys = [recipe.COMMIT, abi, *(digest(p) for p in (*recipe.INPUTS, Path(__file__)))]
    return hashlib.sha256("\n".join(keys).encode()).hexdigest()[:20]


def manifest(folder: Path, recipe) -> dict:
    return {"revision": recipe.COMMIT, "files": {f: digest(folder / f) for f in recipe.FILES}}


def prepare(recipe, *, offline: bool = False) -> Path:
    name = recipe.REPO.split("/")[-1]
    dest = CACHE / f"{name}-{identity(recipe)}"
    marker = "manifest.json"
    if dest.exists():
        stored = json.loads((dest / marker).read_text(encoding="utf-8"))
        if stored != manifest(dest, recipe):
            raise RuntimeError(f"{name} 构建缓存被修改，需重新构建 {dest}")
        return dest
    if offline:
        raise FileNotFoundError(f"缺少 {name} 构建缓存，请先运行 python -m tools.release.native")
    if sys.platform != "win32" or sys.maxsize <= 2**32:
        raise RuntimeError("便携版需要在 Windows x64 构建")
    CACHE.mkdir(exist_ok=True, parents=True)
    # 源码与编译中间文件留在缓存外，避免 CI 把完整的 Cargo 目录打入缓存。
    with TemporaryDirectory(prefix=".gate-native-", dir=CACHE.parents[1]) as tmp:
        checkout = Path(tmp) / "src"
        output = Path(tmp) / "output"
        output.mkdir()
        subprocess.run(["git", "clone", "--quiet", "--depth", "1", "--branch", recipe.TAG,
                        "-c", "core.autocrlf=false", f"https://github.com/{recipe.REPO}.git", checkout], check=True)
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=checkout, text=True).strip()
        if revision != recipe.COMMIT:
            raise RuntimeError(f"{name} 源码版本不符，停止构建")
        recipe.build(checkout, output)
        (output / marker).write_text(json.dumps(manifest(output, recipe), indent=2), encoding="utf-8")
        output.rename(dest)
    return dest


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--offline", action="store_true", help="仅校验缓存")
    args = cli.parse_args()
    for module in (client, vision):
        print(prepare(module, offline=args.offline))

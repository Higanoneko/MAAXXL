"""从固定的 MXU 源码构建带正式引导的客户端。"""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

REPO = "MaaXYZ/MXU"
TAG = "v2.5.3"
COMMIT = "064fe22dcbcd03f7407705369e907cec34ba8a59"
PATCH = Path(__file__).with_name("mxu.patch")
FILES = ("mxu.exe", "MXU-LICENSE")
INPUTS = (Path(__file__), PATCH)


def build(source: Path, output: Path, *, target: str | None = None) -> None:
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
    if revision != COMMIT:
        raise ValueError(f"MXU 源码版本不符 {revision}")
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "apply", "--whitespace=error", PATCH.resolve()], cwd=source, check=True)
    env = dict(os.environ, HUSKY="0", CI="true", CARGO_PROFILE_RELEASE_DEBUG="false",
               CARGO_PROFILE_RELEASE_STRIP="symbols", CARGO_PROFILE_RELEASE_OPT_LEVEL="s",
               CARGO_PROFILE_RELEASE_LTO="thin", CARGO_PROFILE_RELEASE_CODEGEN_UNITS="8")
    env.setdefault("CARGO_BUILD_JOBS", "4")
    env["CARGO_TARGET_DIR"] = str(source.parent / "target")
    # 原仓库的 packageManager 同时锁定了 pnpm 版本和校验值。
    corepack = shutil.which("corepack")
    pnpm = [corepack, "pnpm"] if corepack else [shutil.which("pnpm") or "pnpm"]
    # Windows 的默认虚拟仓库会产生超过 260 字符的临时路径，干净构建后也可能无法删除。
    install = ["install", "--frozen-lockfile", "--ignore-scripts", "--config.node-linker=hoisted"]
    for args in (install, ["run", "build"]):
        subprocess.run([*pnpm, *args], cwd=source, env=env, check=True)
    if env.get("MAAXXL_CHECK_ONBOARDING") == "1":
        test = Path(__file__).resolve().parents[2] / "tests/release/onboarding.mjs"
        subprocess.run(["node", test, source], env=env, check=True, timeout=180)
    cargo = ["cargo", "build", "--release", "--manifest-path", "src-tauri/Cargo.toml",
             "--locked", "--bin", "mxu", "--features", "tauri/custom-protocol"]
    binaries = Path(env["CARGO_TARGET_DIR"])
    if target:
        cargo.extend(["--target", target])
        binaries /= target
    subprocess.run(cargo, cwd=source, env=env, check=True)
    windows = "windows" in target if target else os.name == "nt"
    name = "mxu.exe" if windows else "mxu"
    shutil.copy2(binaries / "release" / name, output / name)
    shutil.copyfile(source / "LICENSE", output / "MXU-LICENSE")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--target", choices=["aarch64-pc-windows-msvc"])
    args = cli.parse_args()
    build(args.source.resolve(), args.output.resolve(), target=args.target)

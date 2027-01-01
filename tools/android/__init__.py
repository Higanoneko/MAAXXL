"""Android 发布包与第三方运行时的固定标识。"""

from __future__ import annotations

from tools.release import VERSION

PACKAGE = "io.github.higanoneko.maaxxl"
CERT_SHA256 = "0edcdfa0de5353f2f314b0dabc0afbf1e70dcc42089a54f5b23775b2f5b12625"
ABIS = {"arm64-v8a": "aarch64", "x86_64": "x86_64"}
VARIANTS = (*ABIS, "universal")
HOST_REV = "247c781b32d63bf0ed67c42ede9d21b3f2b2e14d"
CORE_TAG = "3.13.15-maafw6.0.0"
CORE = {
    "arm64-v8a": "896be70cffd040db1b05d5cd6d9e330c14a837180701d6da38e1352ff1258b6e",
    "x86_64": "caade2d996badedc9c58f0f7c96e25111684a2cafc98a12df600a787d54763a7",
}
# 只取 Android CPython 3.13 的 C 头文件。解释器、链接库和 NumPy 都取自同一份 Agent Core。
HEADERS = {
    "arm64-v8a": "fae8cfd4d3910b6f978b22279fe820c0c6ba49d0ea20f7b106aa6130f1c8f355",
    "x86_64": "77a6a3325aff0a171c36c11c8c3b2204a53783a3d42c29cff10a5ddecee5bfb6",
}


def apk_name(tag: str, variant: str) -> str:
    if variant not in VARIANTS or not VERSION.fullmatch(tag):
        raise ValueError(f"无效的 APK 目标 {variant} / {tag}")
    return f"MAAXXL-android-{variant}-{tag}.apk"


def abis(variant: str) -> tuple[str, ...]:
    if variant == "universal":
        return tuple(ABIS)
    if variant not in ABIS:
        raise ValueError(f"不支持的 ABI {variant}")
    return (variant,)

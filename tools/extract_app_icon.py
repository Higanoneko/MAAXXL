"""从同一安装的本地 APK 和图标预览资源读出一枚原始游戏图标。仅开发环境需要 UnityPy。"""

import argparse
import hashlib
from pathlib import Path
import re
from zipfile import ZipFile

if __package__:
    from .extract_game_labels import unity_version
else:
    from extract_game_labels import unity_version


def export(apk: Path, bundle: Path, key: str, dest: Path) -> None:
    import UnityPy

    if not re.fullmatch(r"ai[0-9]{5}", key) or not bundle.name.startswith("app_icon_preview_assets_"):
        raise ValueError("请指定游戏图标预览资源和对应的 ai 编号")
    with ZipFile(apk) as package:
        package.getinfo(f"res/mipmap-xxxhdpi/{key}.png")
        UnityPy.config.FALLBACK_UNITY_VERSION = unity_version(package)
    env = UnityPy.load(str(bundle))
    previews = [o for o in env.objects if o.type.name == "Texture2D" and o.peek_name() == key]
    if len(previews) != 1:
        raise ValueError(f"未找到唯一的 {key} 预览图")
    image = previews[0].read().image
    if image.width != image.height:
        raise ValueError("预览不是方形图标")
    with dest.open("xb") as stream:
        image.save(stream, "PNG")
    print(key, image.size, hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("apk", type=Path)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("key")
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    export(args.apk, args.bundle, args.key, args.dest)

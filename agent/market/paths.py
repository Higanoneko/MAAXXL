"""市集素材跟随 interface.json，源码位于 assets/，安装包位于根目录。"""

from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_PI_DIR = _ROOT if (_ROOT / "interface.json").is_file() else _ROOT / "assets"
IMAGE_DIR = _PI_DIR / "resource" / "base" / "image"

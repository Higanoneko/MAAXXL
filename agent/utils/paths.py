"""Agent 的资源与日志位置。两种安装包都把 interface.json 放在项目根目录。"""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
INTERFACE_DIR = PROJECT_ROOT if (PROJECT_ROOT / "interface.json").is_file() else PROJECT_ROOT / "assets"
RESOURCE_BASE = INTERFACE_DIR / "resource" / "base"
IMAGE_DIR = RESOURCE_BASE / "image"
LOG_DIR = PROJECT_ROOT / "debug"

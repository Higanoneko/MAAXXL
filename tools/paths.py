"""开发工具的公共路径。实机原始资料不随仓库分发。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "DevDocs/evidence"

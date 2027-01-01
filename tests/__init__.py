"""测试和原生回放共用的路径，独立子进程无需导入 conftest。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures"
EVIDENCE = ROOT / "DevDocs/evidence"
DAILY_MARKET = EVIDENCE / "daily-market"

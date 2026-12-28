"""测试环境的 sys.path 设置。

`agent/` 是 agent 进程的工作根（`custom/` 与 `utils/` 都是它的顶层包），
测试以同样的方式导入，避免「测试里能跑、agent 里不能跑」。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT_DIR = ROOT / "agent"

for path in (str(ROOT), str(AGENT_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

EVIDENCE = ROOT / "DevDocs" / "evidence" / "daily-market"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

"""测试环境的 sys.path 设置。

`agent/` 是 agent 进程的工作根（`custom/` 与 `utils/` 都是它的顶层包），
测试以同样的方式导入，避免「测试里能跑、agent 里不能跑」。
"""

from __future__ import annotations

import sys

import pytest

from tests import ROOT, EVIDENCE

AGENT_DIR = ROOT / "agent"

for path in (str(ROOT), str(AGENT_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """全新克隆自动略过私有回放。有证据库时缺失的样本仍应报错。"""
    if EVIDENCE.is_dir():
        return
    missing = pytest.mark.skip(reason="需要本机 DevDocs/evidence 实拍")
    for item in items:
        if item.get_closest_marker("evidence") is not None:
            item.add_marker(missing)

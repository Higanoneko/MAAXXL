"""给 `maafw-cli custom load` 用的单文件导出。

**为什么需要这个文件**：`maafw-cli` 的 `custom load <file.py>` 只发现「定义在该文件里」
的 `CustomRecognition` / `CustomAction` 子类（`inspect.getmembers` 过滤
`obj.__module__ == <本文件的模块名>`）。本项目的 Custom 分散在 `custom/reco/` 与
`custom/action/` 里，因此它一个也发现不了——`pipeline run` 会把 Custom 节点当成没注册而失败。

这个文件被加载时，把注册表里的类**登记成本模块的成员**，于是 `custom load` 能全部发现：

    .venv\\Scripts\\maafw-cli.exe --json custom load tools/maa_customs.py

Client 侧不需要它：`agent/main.py` 走 `register_all(AgentServer)`，注册名与这里一致。
"""

from __future__ import annotations

import sys
from pathlib import Path

AGENT_DIR = Path(__file__).resolve().parents[1] / "agent"
if str(AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_DIR))

from custom.action import ACTIONS  # noqa: E402
from custom.reco import RECOGNITIONS  # noqa: E402

# 「这个类的真实归属模块」，加载完成后可恢复，避免污染同进程里的其它代码。
_ORIGINAL_MODULES: dict[type, str] = {}
_REGISTERED_NAMES: list[str] = []

for _registry in (RECOGNITIONS, ACTIONS):
    for _name, _instance in _registry.items():
        _class = type(_instance)
        if _class in _ORIGINAL_MODULES:
            continue
        _ORIGINAL_MODULES[_class] = _class.__module__
        _class.name = _name  # maafw-cli 用 obj.name 当注册名
        _class.__module__ = __name__  # 让 inspect.getmembers 认为它属于本模块
        globals()[_class.__name__] = _class
        _REGISTERED_NAMES.append(_name)


def restore_module_names() -> None:
    """把类的 `__module__` 还原成真实路径（诊断/清理用）。"""
    for cls, original in _ORIGINAL_MODULES.items():
        cls.__module__ = original


def exported_names() -> list[str]:
    """本文件会注册出去的名字，供自检使用。"""
    return list(_REGISTERED_NAMES)

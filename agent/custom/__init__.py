"""自定义识别与动作的显式注册表。

不做自动扫描——装饰器注册是导入的副作用，显式列表让「哪些被注册了」可被 grep 到。

`register_all` 接受任意带 `register_custom_recognition` / `register_custom_action` 的对象，
因此同一份注册表既能挂到 Client 的 AgentServer（`agent/main.py`），也能挂到开发工具里的
Resource（`tools/device.py`），两条路径跑的是同一批实例。
"""

from __future__ import annotations

import sys
from typing import Any, Protocol

from . import action, reco

# 让 `utils` / `market` 与 `agent.utils` / `agent.market` 指向同一个模块对象。
# 项目根与 `agent/` 同时在 sys.path 上时，它们会各自被导入一次，单例（运行态 Session、
# 徽标母版缓存、日志配置）就会分叉。
sys.modules.setdefault("agent.utils", sys.modules["utils"])
sys.modules.setdefault("agent.market", sys.modules["market"])

RECO_MODULES = (reco,)
ACTION_MODULES = (action,)


class RegistrationTarget(Protocol):
    def register_custom_recognition(self, name: str, recognition: Any) -> bool: ...

    def register_custom_action(self, name: str, action: Any) -> bool: ...


def register_all(target: RegistrationTarget) -> None:
    for module in RECO_MODULES:
        for name, recognition in module.RECOGNITIONS.items():
            if not target.register_custom_recognition(name, recognition):
                raise RuntimeError(f"Custom 识别注册失败：{name}")
    for module in ACTION_MODULES:
        for name, custom_action in module.ACTIONS.items():
            if not target.register_custom_action(name, custom_action):
                raise RuntimeError(f"Custom 动作注册失败：{name}")


def registered_names() -> list[str]:
    names: list[str] = []
    for module in RECO_MODULES:
        names.extend(module.RECOGNITIONS)
    for module in ACTION_MODULES:
        names.extend(module.ACTIONS)
    return sorted(names)

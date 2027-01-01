"""参数与数据的读取helper。

三条约定：

- `custom_recognition_param` / `custom_action_param` 在没写参数时是字符串 `"null"`，
  不是 `None`，所以解析函数必须容忍这个字面量；
- `attach` 只做浅合并一层，因此业务参数一律用扁平键；
- 节点定义里非 recognition / action 的字段（`attach` 等）与 V2 的二级结构并存，
  读取时要同时看节点顶层与 `recognition.param`。
"""

from __future__ import annotations

import json
from typing import Any


def load_params(raw: str | dict | None) -> dict[str, Any]:
    """解析 Custom 的参数；未写参数时收到的是 `"null"`。"""
    if isinstance(raw, dict):
        return raw
    if not isinstance(raw, str) or not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def node_field(node: dict[str, Any], key: str) -> Any:
    """在节点定义里找字段，兼容 V1 平铺与 V2 `recognition.param` 两种位置。"""
    if key in node:
        return node[key]
    recognition = node.get("recognition")
    if isinstance(recognition, dict):
        param = recognition.get("param")
        if isinstance(param, dict) and key in param:
            return param[key]
    return None


def as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(value, int):
        return value != 0
    return default

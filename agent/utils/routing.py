"""Custom 只选择一个业务分支，保留 Pipeline 声明的优先检查。"""

from __future__ import annotations


def selected_next(attach: dict, target: str) -> list[str]:
    """每次都从未被 override_next 改写的 attach 取白名单和前置分支。"""
    routes = attach.get("routes")
    if not isinstance(routes, list) or not isinstance(target, str) or not target or target not in routes:
        raise ValueError(f"未声明的分支 {target}")
    if "guard" not in attach:
        return [target]
    guard = attach["guard"]
    if not isinstance(guard, str) or not guard or guard in routes:
        raise ValueError("前置检查必须独立于可选动作")
    return [guard, target]


def select_route(context, node: str, target: str) -> bool:
    choices = selected_next(context.get_node_data(node)["attach"], target)
    return bool(context.override_next(node, choices))

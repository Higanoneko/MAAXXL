"""在离线验收中按 PI V2 替换本项目的数值输入。客户端的实际覆盖另用 MXU 源码交叉核验。"""

from __future__ import annotations

import re


def input_patch(definition: dict, values: dict | None = None) -> dict:
    if definition.get("type") != "input" or not definition.get("inputs"):
        raise ValueError("需要 PI 输入型选项")
    settings = {} if values is None else values
    fields = {item["name"]: item for item in definition["inputs"]}
    if (not isinstance(settings, dict) or len(fields) != len(definition["inputs"])
            or set(settings) - fields.keys()):
        raise ValueError("输入项无效或重名")
    converted = {}
    for name, field in fields.items():
        raw = settings.get(name, field["default"])
        kind = field.get("pipeline_type", "string")
        if not isinstance(raw, str) or not re.fullmatch(field["verify"], raw) or kind not in ("int", "string"):
            raise ValueError(f"输入不合法 {name}")
        converted["{" + name + "}"] = int(raw) if kind == "int" else raw
    used = set()

    def resolve(value):
        if isinstance(value, dict):
            return {k: resolve(v) for k, v in value.items()}
        if isinstance(value, list):
            return [resolve(v) for v in value]
        if isinstance(value, str) and "{" in value:
            if value not in converted:
                raise ValueError("未绑定到输入的占位符")
            used.add(value)
            return converted[value]
        return value

    patch = resolve(definition["pipeline_override"])
    if used != converted.keys():
        raise ValueError("输入未写入 Pipeline")
    return patch

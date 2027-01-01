"""核对 PI V2 展示文本、Pipeline 的固定运行提示与五语文件。任务名、选项键和 case 名保持为稳定标识。"""

from __future__ import annotations

from collections.abc import Iterator
import json
from pathlib import Path
import re

if __package__:
    from .pipeline_nodes import json_files, read_json
else:
    from pipeline_nodes import json_files, read_json


LOCALES = ("zh_cn", "zh_tw", "en_us", "ja_jp", "ko_kr")
LANGUAGE_FILES = {locale: f"./i18n/{locale}.json" for locale in LOCALES}
ASSETS = Path(__file__).resolve().parents[1] / "assets"
OFFICIAL_RESOURCE = {"name": "官服", "label": "$resource.official", "path": ["./resource/base"]}


_SHARD_NAMES = {
    "zh_cn": ("name_cn", ("的碎片",)),
    "zh_tw": ("name_tw", ("的碎片",)),
    "en_us": ("name_en", (" Shard",)),
    "ja_jp": ("name_jp", ("の欠片",)),
    "ko_kr": ("name_kr", ("의 조각", " 조각")),
}
# 英文碎片商品使用简称，选项与游戏图鉴的角色名对齐。
_EN_ROLE_NAMES = {
    "Anuberus": "Hellhound Anuberus",
    "Léo": "Léo von Narcis",
    "Cap. Locke": "Capt. Locke",
    "Lee Taeho": "Mountain Lord Lee Taeho",
}


def shard_role_name(row: dict[str, str], locale: str) -> str:
    """用商品表独立核对角色显示名，只去掉末尾的物品类型。"""
    column, suffixes = _SHARD_NAMES[locale]
    item = row[column]
    for suffix in suffixes:
        if item.endswith(suffix):
            name = item.removesuffix(suffix)
            if locale == "en_us":
                return _EN_ROLE_NAMES.get(name, name)
            if locale == "ja_jp":
                return name.replace("･", "・").replace("‧", "・")
            return name
    raise ValueError(f"{locale} 未知碎片商品格式 {item!r}")


def read_unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"重复翻译键 {key}")
        result[key] = value
    return result


def fields(pi: dict) -> Iterator[tuple[str, str | None]]:
    """只检查 UI 可本地化字段。递归遍历 pipeline_override 会把节点名、模板和参数误作 UI。"""
    for key in ("description", "contact", "welcome"):
        yield key, pi.get(key)
    for category in ("controller", "resource", "group", "task", "preset"):
        for item in pi[category]:
            name = item["name"]
            yield name, item.get("label")
            if category in ("task", "preset") or "description" in item:
                yield name, item.get("description")
            if "doc" in item:
                raise ValueError(f"{name} 使用了 MXU 不展示的 doc 字段")
    for name, option in pi["option"].items():
        yield name, option.get("label")
        if "description" in option:
            yield name, option["description"]
        for field in option.get("inputs", []):
            for attr in ("label", "pattern_msg"):
                yield f"{name}/{field['name']}/{attr}", field.get(attr)
        for case in option.get("cases", []):
            yield name + "/" + case["name"], case.get("label")


def focus_fields(assets: Path = ASSETS) -> Iterator[tuple[str, str]]:
    """只读取固定的用户提示。Agent 生成的进度、楼层等运行数据不在此处展开。"""
    for file in json_files(assets / "resource/base/pipeline"):
        for name, node in read_json(file).items():
            if name.startswith("$") or not isinstance(node, dict):
                continue
            for event, item in node.get("focus", {}).items():
                text = item.get("content") if isinstance(item, dict) else item
                if not isinstance(text, str) or not re.fullmatch(r"\$focus\.[A-Za-z][A-Za-z0-9_.-]*", text):
                    raise ValueError(f"{file.name}/{name}/{event} 缺少运行提示翻译键")
                yield name, text


def validate(assets: Path = ASSETS, pi: dict | None = None) -> dict[str, dict[str, str]]:
    if pi is None:
        pi = read_json(assets / "interface.json")
    if pi.get("resource") != [OFFICIAL_RESOURCE]:
        raise ValueError("XXL 只有官服，资源必须唯一且使用 ./resource/base")
    if pi.get("languages") != LANGUAGE_FILES:
        raise ValueError("PI 语言必须对应本地五语文件")
    keys = set()
    for name, value in fields(pi):
        if not isinstance(value, str) or not re.fullmatch(r"\$[A-Za-z][A-Za-z0-9_.-]*", value):
            raise ValueError(f"{name} 缺本地化引用 {value!r}")
        keys.add(value[1:])
    keys.update(key[1:] for _, key in focus_fields(assets))
    # 离线手册按选项的翻译键索引可选值。允许译文相同，独立设置必须保留不同的键。
    owners = {}
    for name, config in pi["option"].items():
        label = config["label"]
        if label in owners:
            raise ValueError(f"选项翻译键重复 {label}，涉及 {owners[label]} 和 {name}")
        owners[label] = name
    result = {}
    for locale, path in LANGUAGE_FILES.items():
        data = json.loads((assets / path).read_text(encoding="utf-8"), object_pairs_hook=read_unique)
        if set(data) != keys:
            raise ValueError(f"{locale} 缺失或多余的翻译键 {sorted(keys ^ data.keys())}")
        for key, text in data.items():
            if not isinstance(text, str) or not text.strip() or text.startswith("$"):
                raise ValueError(f"{locale} 译文为空或未展开 {key}")
        result[locale] = data
    return result


if __name__ == "__main__":
    print("PI", {key: len(entries) for key, entries in validate().items()})

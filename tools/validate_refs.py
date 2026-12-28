#!/usr/bin/env python3
"""Pipeline 引用完整性检查。

MPE 只校验当前打开的文件，跨文件的引用错误要到实机回放才暴露。本脚本在本地
静态检查三类问题，作为 MPE 之外的补充：

1. 跨文件重复的节点名（MaaFramework 加载时同名节点会冲突）
2. next / on_error、默认错误处理、锚点绑定、ROI 或组合识别里引用了不存在的节点
3. template 引用了 image 目录里不存在或无法解码的图片

不校验字段合法性——那是 tools/validate_schema.py（JS 侧则用 maa-tools check）的职责。

用法：
    python tools/validate_refs.py assets/resource
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from PIL import Image

# MaaFramework 识别/动作类型的键名，default_pipeline.json 用它们做默认值段，
# 不是节点；该文件本身也不应作为 pipeline 加载。
DEFAULT_PIPELINE_NAME = "default_pipeline.json"


def strip_jsonc(text: str) -> str:
    """去掉 JSONC 的 // 和 /* */ 注释，保留字符串内容与换行。"""
    out: list[str] = []
    state = 0  # 0=正常 1=字符串中 2=转义
    i = 0
    while i < len(text):
        ch = text[i]
        if state == 0:
            if ch == '"':
                out.append(ch)
                state = 1
                i += 1
            elif text[i : i + 2] == "//":
                while i < len(text) and text[i] != "\n":
                    i += 1
            elif text[i : i + 2] == "/*":
                i += 2
                while i + 1 < len(text) and text[i : i + 2] != "*/":
                    if text[i] == "\n":
                        out.append("\n")
                    i += 1
                i += 2
            else:
                out.append(ch)
                i += 1
        elif state == 1:
            out.append(ch)
            if ch == "\\":
                state = 2
            elif ch == '"':
                state = 0
            i += 1
        else:
            out.append(ch)
            state = 1
            i += 1
    return "".join(out)


def load_jsonc(path: Path):
    return json.loads(strip_jsonc(path.read_text(encoding="utf-8")))


def iter_refs(value) -> list[str]:
    """把 next / on_error 的值摊平成节点名列表。支持字符串、NodeAttr 对象、异质数组。"""
    items = value if isinstance(value, list) else [value]
    names: list[str] = []
    for item in items:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict) and not item.get("anchor") and isinstance(item.get("name"), str):
            names.append(item["name"])
    # JumpBack 只改变调用后的返回位置，目标依然必须存在。Anchor 才在运行时解析。
    literal = (n.removeprefix("[JumpBack]") for n in names)
    return [n for n in literal if not n.startswith("[Anchor]")]


def iter_templates(value) -> list[str]:
    items = value if isinstance(value, list) else [value]
    return [t for t in items if isinstance(t, str) and t]


def bundle_root_of(path: Path, search_root: Path) -> Path | None:
    """从文件位置向上找到所属 Bundle 根。

    template 是相对 Bundle 的 image 目录解析的，而 Bundle 可能嵌在搜索根之下
    （例如 assets/resource/base）。以最靠近文件的 pipeline 目录作为 Bundle 根；
    已经走到搜索根本身还没找到，就不猜。
    """
    for parent in path.parents:
        if parent.name == "pipeline":
            return parent.parent
        if parent == search_root:
            break
    return None


def collect_nodes(bundle_root: Path):
    """返回 {节点名: (文件, 行号)} 以及全部模板引用 [(文件, 行号, 模板路径)]。

    仅将 `pipeline/` 目录中的声明计为节点，Bundle 根的默认值文件只检查跳转。
    """
    nodes: dict[str, tuple[Path, int]] = {}
    duplicates: list[tuple[str, Path, int, Path, int]] = []
    templates: list[tuple[Path, Path, int, str]] = []
    refs: list[tuple[Path, int, str, str]] = []  # (文件, 行号, 字段, 目标节点)

    for path in sorted(bundle_root.rglob("*.json")):
        relative = path.relative_to(bundle_root)
        if any(part.startswith(".") for part in relative.parts):
            continue
        defaults = path.name == DEFAULT_PIPELINE_NAME and (path.parent / "pipeline").is_dir()
        if not defaults and "pipeline" not in relative.parts[:-1]:
            continue
        try:
            data = load_jsonc(path)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ValueError(f"::error file={path}::JSON 解析失败: {error}") from error
        if not isinstance(data, dict):
            continue

        owner = bundle_root_of(path, bundle_root)
        raw_lines = path.read_text(encoding="utf-8").splitlines()

        def line_of(name: str) -> int:
            pattern = re.compile(rf'"{re.escape(name)}"\s*:')
            for index, line in enumerate(raw_lines, start=1):
                if pattern.search(line):
                    return index
            return 0

        for name, node in data.items():
            if name.startswith("$") or not isinstance(node, dict):
                continue
            line = line_of(name)
            if defaults:
                pass  # Default / Click 等默认值段不是业务节点。
            elif name in nodes:
                duplicates.append((name, nodes[name][0], nodes[name][1], path, line))
            else:
                nodes[name] = (path, line)

            for field in ("next", "on_error"):
                if field in node:
                    for target in iter_refs(node[field]):
                        refs.append((path, line, field, target))
            if isinstance(node.get("anchor"), dict):
                for target in node["anchor"].values():
                    if isinstance(target, str) and target:
                        refs.append((path, line, "anchor", target))
            if defaults:
                continue

            recognition = node.get("recognition")
            params = []
            if isinstance(recognition, dict):
                params.append((recognition.get("param"), frozenset()))
            if isinstance(node.get("param"), dict):
                params.append((node.get("param"), frozenset()))
            # And / Or 的内联子识别也可能包含图片和下一层按名称引用的识别。
            while params:
                param, aliases = params.pop()
                if isinstance(param, dict) and "template" in param:
                    for template in iter_templates(param["template"]):
                        templates.append((owner, path, line, template))
                if isinstance(param, dict):
                    roi = param.get("roi")
                    if isinstance(roi, str) and roi not in aliases and not roi.startswith("[Anchor]"):
                        refs.append((path, line, "roi", roi))
                    for field in ("all_of", "any_of"):
                        # 仅 And 的后续子项可使用本层先前声明的别名。
                        local = frozenset()
                        for child in param.get(field, []):
                            if isinstance(child, str):
                                refs.append((path, line, field, child))
                            elif isinstance(child, dict):
                                # 直接把 {type, param} 放入 all_of 时，框架会静默解析成 DirectHit。
                                reco = child.get("recognition")
                                if not isinstance(reco, dict) or not reco.get("type"):
                                    raise ValueError(f"::error file={path},line={line}::{name} 内联识别须使用 recognition.type")
                                params.append((reco.get("param"), local))
                                alias = child.get("sub_name")
                                if field == "all_of" and isinstance(alias, str) and alias:
                                    local = local | {alias}

    return nodes, duplicates, refs, templates


def main() -> int:
    # Windows 控制台默认 GBK，结尾的 ✅ / ❌ 会直接抛 UnicodeEncodeError，
    # 让这个脚本不能作为自动化闸门使用。
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Pipeline 跨文件引用完整性检查")
    parser.add_argument(
        "bundles",
        nargs="*",
        default=["assets/resource"],
        help="资源包目录（默认 assets/resource，会递归发现其中的所有 Bundle）",
    )
    args = parser.parse_args()

    problems = 0
    for bundle in args.bundles:
        bundle_root = Path(bundle)
        if not bundle_root.exists():
            problems += 1
            print(f"::error::不存在的资源目录 {bundle_root}")
            continue

        print(f"\n=== {bundle_root} ===")
        try:
            nodes, duplicates, refs, templates = collect_nodes(bundle_root)
        except ValueError as error:
            problems += 1
            print(error)
            continue
        if not nodes:
            problems += 1
            print(f"::error::未找到 Pipeline 节点 {bundle_root}")
        print(f"节点 {len(nodes)} 个，引用 {len(refs)} 条，模板引用 {len(templates)} 条")

        for name, first_file, first_line, second_file, second_line in duplicates:
            problems += 1
            print(
                f"::error file={second_file},line={second_line}::"
                f"节点名 '{name}' 重复，已在 {first_file}:{first_line} 定义过"
            )

        for file, line, field, target in refs:
            if target not in nodes:
                problems += 1
                print(
                    f"::error file={file},line={line}::"
                    f"{field} 引用了不存在的节点 '{target}'"
                )

        checked = set()
        for owner, file, line, template in templates:
            candidate = (owner if owner else bundle_root) / "image" / template
            if not candidate.is_file():
                problems += 1
                print(
                    f"::error file={file},line={line}::"
                    f"template 引用了不存在的图片 '{template}'（期望 {candidate}）"
                )
            elif candidate not in checked:
                checked.add(candidate)
                try:
                    with Image.open(candidate) as image:
                        image.load()
                except (OSError, ValueError) as exc:
                    problems += 1
                    print(f"::error file={file},line={line}::模板无法解码 '{template}' ({exc})")

    if problems:
        print(f"\n❌ 发现 {problems} 个引用问题")
        return 1

    print("\n✅ 引用完整性检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

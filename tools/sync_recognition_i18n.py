"""校验或同步游戏内文字识别。默认检查，--write 只改已登记的 expected 和 template。"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import sys

import jsonc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

from utils.game_text import COLUMNS, LANGUAGES, collect_variants, read_rows

BASE = ROOT / "assets/resource/base"
EVIDENCE = ROOT / "DevDocs/evidence"
FIXTURES = ROOT / "tests/fixtures/i18n"
FIELDS = {"ocr": ("OCR", "expected"), "template": ("TemplateMatch", "template")}
LEGACY = {"BattleLevelNew"}


def multiple(value):
    return value if isinstance(value, list) else [value]


def language_neutral(name: str, patterns: list[str]) -> bool:
    """限于明确的数字格式。新加 .*、.+ 或带字模式不能混过去。"""
    # 主线编号和秘境楼层只读数字。不同本地化标题共用相同连接号和数位，不匹配按钮文字。
    numerals = {
        "StoryTargetNumber": "[0-9０-９]{1,2} *[-—–－] *[0-9０-９]{1,3}",
        "ExpeditionFloorTitle": "[-—–－] *[0-9０-９]{1,2}$",
        "ExpeditionFloorResult": "[-—–－] *[0-9０-９]{1,2}$",
        "ExpeditionStarCount": "^[0-9０-９]{1,2}$",
    }
    if name in numerals:
        return patterns == [numerals[name]]
    return bool(patterns) and all(
        isinstance(s, str) and re.fullmatch(r"\^[0-9,\[\](){}+*/?|\\-]+\$", s) and re.search("[0-9]", s)
        for s in patterns
    )


def evidence_index(rows, *, write=False) -> None:
    """本机核对原图。干净的 CI 检出可按清单核对引用，不需要上传带账号信息的整屏截图。"""
    target = FIXTURES / "recognition-images.sha256"
    names = sorted({value for row in rows for value in row["evidence"].split("|") if value.endswith(".png")})
    # 全新克隆只有公开索引，已有本机证据库时仍要求相应原图齐全。
    index_only = not EVIDENCE.exists() or os.environ.get("MAAXXL_CI_EVIDENCE_INDEX") == "1"
    indexed = {}
    if not write:
        for line in target.read_text(encoding="utf-8").splitlines():
            digest, name = line.split("  ", 1)
            if name in indexed or not re.fullmatch("[a-f0-9]{64}", digest):
                raise ValueError(f"证据索引无效 {name}")
            indexed[name] = digest
        if set(names) != indexed.keys():
            raise ValueError(f"证据索引与识别词表不符 {sorted(set(names) ^ indexed.keys())}")
    for name in names:
        path = EVIDENCE / name
        if not path.resolve().is_relative_to(EVIDENCE.resolve()):
            raise ValueError(f"证据路径越界 {name}")
        if not path.is_file():
            if not write and index_only:
                continue
            raise ValueError(f"未找到证据 {name}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if not write and digest != indexed[name]:
            raise ValueError(f"实拍已变更，请复核后更新索引 {name}")
        indexed[name] = digest
    if write:
        target.write_text("".join(f"{indexed[n]}  {n}\n" for n in names), encoding="utf-8", newline="\n")


def validate_catalog(base: Path, table: Path):
    rows = list(read_rows(table))
    evidence_index(rows)
    seen = set()
    for row in rows:
        kind, key, source = row["kind"], row["key"], row["evidence"]
        if (kind, key) in seen:
            raise ValueError(f"{kind}/{key} 重复登记")
        seen.add((kind, key))
        if not row["shared"] and (missing := [col for col in LANGUAGES if not row[col]]):
            raise ValueError(f"{key} 缺少语言 {', '.join(missing)}")
        if kind not in (*FIELDS, "badge", "text"):
            raise ValueError(f"{key} 类型错误 {kind}")
        for filename in source.split("|"):
            if filename == "legacy":
                if key not in LEGACY:
                    raise ValueError(f"{key} 缺少证据")
            elif not filename.endswith(".png") and (
                    Path(filename).name != filename or not (FIXTURES / filename).is_file()):
                raise ValueError(f"{key} 未找到证据 {filename}")
        for col in COLUMNS:
            if not (value := row[col]):
                continue
            if kind in ("template", "badge"):
                parent = base / "image" / ("daily" if kind == "badge" else "")
                if not (parent / value).is_file():
                    raise ValueError(f"{key} 缺少 {col} 模板 {value}")
            if kind == "ocr" or (kind, key) == ("text", "sold_out"):
                if re.compile(value).search("") or value in (".+", "^.+$"):
                    raise ValueError(f"{key} 不允许无条件识别")
            if key in {"SessionDrawLabel", "SessionFastLabel", "GachaFreeText"}:
                if not re.fullmatch(r"(?:\(\?i\))?\^.+\$", value):
                    raise ValueError(f"{key} 必须匹配完整标签")
    catalog = collect_variants(rows)
    for kind, keys in (("badge", ("free", "discount:50", "discount:20")),
                       ("text", ("quantity", "sold_out", "limit"))):
        if {key for category, key in catalog if category == kind} != set(keys):
            raise ValueError(f"市集 {kind} 项与 Agent 不一致")
    if set(catalog["ocr", "SessionDrawLabel"]) & set(catalog["ocr", "SessionFastLabel"]):
        raise ValueError("抽牌和加速不能复用同一按钮文案")
    return catalog, rows


def pipeline_labels(rows):
    """默认模型没有韩文字形。只为存在韩语译文的 OCR 项分配第二套模型。"""
    dual = {r["key"] for r in rows if r["kind"] == "ocr" and r["ko_KR"]}
    split = []
    for row in rows:
        if row["kind"] != "ocr" or row["key"] not in dual:
            split.append(row)
            continue
        split.append({**row, "key": row["key"] + "Base", "ko_KR": ""})
        if row["ko_KR"]:
            split.append({"kind": "ocr", "key": row["key"] + "Korean",
                          **{col: row[col] if col == "ko_KR" else "" for col in COLUMNS}})
    return collect_variants(split), dual


def validate_model_pairs(nodes, dual):
    for key in dual:
        pair = [key + "Base", key + "Korean"]
        if nodes.get(key) != {"type": "Or", "param": {"any_of": pair}}:
            raise ValueError(f"{key} 须按顺序引用默认与韩语识别")
        left, right = (dict(nodes[k]["param"]) for k in pair)
        for params in (left, right):
            params.pop("expected")
        if "model" in left or right.pop("model", None) != "ko_kr" or left != right:
            raise ValueError(f"{key} 模型配置错误或两个模型的识别范围、门槛不一致")


def replace_value(source: str, name: str, field: str, expected: list[str]) -> str:
    """用 JSON 解码器确定原值的边界。保留注释和其余字段。"""
    start = re.search(r'(?m)^    "' + re.escape(name) + r'"\s*:\s*\{', source)
    if not start:
        raise ValueError(f"无法定位 {name}")
    match = re.search(r'"' + field + r'"\s*:\s*', source[start.end():])
    if not match:
        raise ValueError(f"{name} 缺 {field}")
    pos = start.end() + match.end()
    raw, end = json.JSONDecoder().raw_decode(source, pos)
    value = expected[0] if isinstance(raw, str) and len(expected) == 1 else expected
    return source[:pos] + json.dumps(value, ensure_ascii=False) + source[end:]


def validate_ocr(name, recognition, catalog, *, inline=False, visual=None):
    if not isinstance(recognition, dict):
        raise ValueError(f"{name} 要求 V2 recognition")
    kind, param = recognition.get("type"), recognition.get("param", {})
    if kind == "OCR" and (inline or ("ocr", name) not in catalog):
        if not language_neutral(name, multiple(param.get("expected", []))):
            raise ValueError(f"{name} 文字 OCR 未登记，请拆成独立节点并配置 recognition.csv")
    if visual is not None and "template" in param and (inline or ("template", name) not in catalog):
        visual.update(multiple(param["template"]))
    if kind in ("And", "Or"):
        for child in param.get("all_of", param.get("any_of", [])):
            if not isinstance(child, str):
                nested = child.get("recognition", child) if isinstance(child, dict) else child
                validate_ocr(name, nested, catalog, inline=True, visual=visual)


def visual_digest(base: Path, filename: str) -> str:
    """保存人工核对过的图标版本。同名替换也需要重新核对是否截入文案。"""
    root = (base / "image").resolve()
    image = (root / filename).resolve()
    if not image.is_relative_to(root) or not image.is_file():
        raise ValueError(f"模板路径无效 {filename}")
    return hashlib.sha256(image.read_bytes()).hexdigest()


def validate_visual(base: Path, names: set[str], catalog) -> None:
    localized = {asset for (kind, _), values in catalog.items() if kind == "template" for asset in values}
    if both := names & localized:
        raise ValueError(f"复用了含文字的图，请给引用节点单独登记语言 {sorted(both)}")
    reviewed = {}
    with (base / "i18n/visual.csv").open(encoding="utf-8-sig", newline="") as source:
        rows = csv.DictReader(source)
        if rows.fieldnames != ["path", "kind", "sha256"]:
            raise ValueError("visual.csv 列名不符")
        for row in rows:
            filename = row["path"]
            if filename in reviewed or row["kind"] not in {"icon", "digits"}:
                raise ValueError(f"重复的图或未知类别 {filename}")
            reviewed[filename] = row["sha256"]
    if missing := names - reviewed.keys():
        raise ValueError(f"模板未分类 {sorted(missing)}。含字图登记到 recognition.csv，图标和数字登记到 visual.csv")
    if removed := reviewed.keys() - names:
        raise ValueError(f"visual.csv 存在不再引用的模板 {sorted(removed)}")
    for filename in names:
        if visual_digest(base, filename) != reviewed[filename]:
            raise ValueError(f"模板已变更，请复核是否含文字并更新分类 {filename}")


def validate_overrides(base: Path) -> None:
    """选项可选节点，不能另行覆盖该节点的识别词表或带字截图。"""
    path = base.parents[1] / "interface.json"
    if not path.is_file():
        return
    def contains_text(value):
        if isinstance(value, dict):
            return bool({"expected", "template", "replace"} & value.keys()) or any(map(contains_text, value.values()))
        return isinstance(value, list) and any(map(contains_text, value))

    for key, option in jsonc.loads(path.read_text(encoding="utf-8"))["option"].items():
        for case in option.get("cases", []):
            for node, patch in case.get("pipeline_override", {}).items():
                if contains_text(patch.get("recognition")):
                    raise ValueError(f"{key}/{node} 单独覆盖识别内容，请改用已登记的独立识别节点")


def sync(base: Path = BASE, *, write=False, table=None):
    table = table or base / "i18n/recognition.csv"
    _, rows = validate_catalog(base, table)
    catalog, dual = pipeline_labels(rows)
    nodes = {}
    pending = {k for k in catalog if k[0] in FIELDS}
    visual = set()
    validate_overrides(base)
    modifications = {}
    mismatches = []
    for path in sorted((base / "pipeline").rglob("*.json*")):
        if path.suffix not in (".json", ".jsonc"):
            continue
        source = path.read_text(encoding="utf-8")
        data = jsonc.loads(source)
        modified = source
        for name, node in data.items():
            if name.startswith("$"):
                continue
            reco = node.get("recognition", {})
            nodes[name] = reco
            validate_ocr(name, reco, catalog, visual=visual)
            for category, (kind, field) in FIELDS.items():
                key = (category, name)
                if key not in catalog:
                    continue
                if key not in pending or reco.get("type") != kind:
                    raise ValueError(f"{name} 节点重名或识别类型已变化，预期 {kind}")
                pending.remove(key)
                desired = list(catalog[key])
                param = reco["param"]
                if multiple(param[field]) == desired:
                    continue
                mismatches.append(name)
                if write:
                    modified = replace_value(modified, name, field, desired)
                    param[field] = desired[0] if len(desired) == 1 and isinstance(param[field], str) else desired
        if source != modified:
            if jsonc.loads(modified) != data:
                raise ValueError(f"同步会改动其他内容，停止写入 {path}")
            modifications[path] = modified
    if pending:
        raise ValueError(f"词表中存在悬空节点 {sorted(pending)}")
    validate_model_pairs(nodes, dual)
    validate_visual(base, visual, catalog)
    if mismatches and not write:
        raise ValueError(f"识别词表未同步 {mismatches}，请执行 tools/sync_recognition_i18n.py --write")
    for path, value in modifications.items():
        path.write_text(value, encoding="utf-8", newline="\n")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--index", action="store_true", help="核实本机原图后重建截图校验索引")
    mode.add_argument("--visual", nargs=2, metavar=("KIND", "PATH"),
                      help="核图后输出 visual.csv 的一行，类别为 icon 或 digits，不写入文件")
    parser.add_argument("--base", type=Path, default=BASE, help="可指向解包后的 resource/base")
    args = parser.parse_args()
    if args.index:
        evidence_index(read_rows(BASE / "i18n/recognition.csv"), write=True)
        return
    if args.visual:
        kind, filename = args.visual
        if kind not in {"icon", "digits"}:
            parser.error("只有纯图标和纯数字可以使用 --visual")
        csv.writer(sys.stdout, lineterminator="\n").writerow([filename, kind, visual_digest(args.base, filename)])
        return
    if args.write and args.base.resolve() != BASE.resolve():
        parser.error("只在源码中同步")
    try:
        rows = sync(args.base, write=args.write)
    except (ValueError, OSError, re.error) as error:
        parser.error(str(error))
    print("游戏识别词表", dict(Counter(row["kind"] for row in rows)))
    print("各列已登记条数", {col: sum(bool(row[col]) for row in rows) for col in COLUMNS})
    for lang in LANGUAGES:
        missing = [row["key"] for row in rows if not (row["shared"] or row[lang])]
        if missing:
            print(f"{lang} 缺识别词条", ", ".join(missing))


if __name__ == "__main__":
    main()

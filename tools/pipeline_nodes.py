"""检查、量取和回放共用的 JSONC 读取与 Pipeline 节点合并。"""

from collections.abc import Iterator
import json
from pathlib import Path
import re

import jsonc


def unique(pairs) -> dict:
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f"重复定义 {name}")
        result[name] = value
    return result


def _without_comments(text: str) -> str:
    """校验时将注释替换为空格，保留错误行列和字符串内的 URL、引号及反斜杠。"""
    if "//" not in text and "/*" not in text:
        return text
    result = list(text)
    cursor = 0
    token = re.compile(r'"|//|/\*')
    while match := token.search(text, cursor):
        if match[0] == '"':
            _, cursor = json.decoder.scanstring(text, match.end())
            continue
        if match[0] == "//":
            end = text.find("\n", match.end())
            cursor = len(text) if end < 0 else end
        else:
            end = text.find("*/", match.end())
            if end < 0:
                raise json.JSONDecodeError("块注释缺少结束符", text, match.start())
            cursor = end + 2
        result[match.start():cursor] = re.sub(r"[^\n]", " ", text[match.start():cursor])
    return "".join(result)


def read_json(path: Path, *, strict=False) -> dict:
    """普通读取沿用 JSONC。引用与 Schema 校验保留原行列，并继续拒绝尾随逗号。"""
    text = path.read_text(encoding="utf-8-sig")
    if strict:
        return json.loads(_without_comments(text), object_pairs_hook=unique)
    return jsonc.loads(text, object_pairs_hook=unique)


def definition_lines(path: Path) -> dict[str, int]:
    """在通过严格语法校验的文件中定位顶层定义，跳过注释、嵌套同名字段和字符串值。"""
    text = _without_comments(path.read_text(encoding="utf-8-sig"))
    if not text.lstrip().startswith("{"):
        return {}
    decoder = json.JSONDecoder()
    whitespace = re.compile(r"\s*")
    lines = {}
    start, cursor, line = 0, 0, 1
    while (key := text.find('"', cursor)) >= 0:
        name, end = decoder.raw_decode(text, key)
        line += text.count("\n", start, key)
        lines[name] = line
        start = key
        value = whitespace.match(text, text.index(":", end) + 1).end()
        _, cursor = decoder.raw_decode(text, value)
    return lines


def json_files(*sources: Path) -> Iterator[Path]:
    """按调用顺序接受文件或目录。目录内的 JSON 和 JSONC 以相同顺序遍历。"""
    for source in sources:
        if source.is_file():
            yield source
        elif source.is_dir():
            yield from sorted(p for p in source.rglob("*") if p.suffix in (".json", ".jsonc") and p.is_file())
        else:
            raise FileNotFoundError(source)


def load_pipeline(source: Path, *others: Path, reader=read_json) -> dict:
    """排除元数据，拒绝重名节点。每次返回独立对象，供回放在内存里覆盖。"""
    return unique((key, node) for path in json_files(source, *others)
                  for key, node in reader(path).items() if not key.startswith("$"))

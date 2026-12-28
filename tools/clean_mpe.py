"""清除 MPE 写入的独立配置字段。默认仅检查，传 --write 才更新项目资源。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

import jsonc

if __package__:
    from .configure import _without_editor_fields
else:
    from configure import _without_editor_fields


ROOT = Path(__file__).resolve().parents[1] / "assets/resource"
FIELD = re.compile(r'(?m)^[ \t]*"\$__mpe_[^"\r\n]+"\s*:\s*')


def clean(text: str) -> str:
    """只裁去字段本身，不重新序列化源文件，保留手写注释、换行与节点顺序。"""
    if "$__mpe_" not in text:
        return text
    decoder = json.JSONDecoder()
    before = _without_editor_fields(jsonc.loads(text.lstrip("\ufeff")))
    end = 0
    chunks = []
    for key in FIELD.finditer(text):
        if key.start() < end:
            continue  # 嵌在已删除的画布或分组里。
        chunks.append(text[end:key.start()])
        _, end = decoder.raw_decode(text, key.end())
        suffix = re.match(r"[ \t]*(,?)[ \t]*\r?\n", text[end:])
        if not suffix:
            raise ValueError("只自动清理 MPE 生成的独立字段，请检查行末")
        if not suffix[1]:
            chunks[-1] = re.sub(r",([ \t]*\r?\n)\Z", r"\1", chunks[-1])
        end += suffix.end()
    result = "".join([*chunks, text[end:]])
    if json.dumps(jsonc.loads(result.lstrip("\ufeff"))) != json.dumps(before):
        raise ValueError("发现其他格式的 MPE 字段或运行配置发生变化，拒绝写入")
    return result


def changes(folder: Path = ROOT) -> dict[Path, str]:
    modified = {}
    for path in sorted(folder.rglob("*")):
        if path.suffix not in {".json", ".jsonc"} or not path.is_file():
            continue
        text = path.read_bytes().decode("utf8")
        updated = clean(text)
        if updated != text:
            modified[path] = updated
    return modified


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    edits = changes()
    for file, payload in edits.items():
        print(file.relative_to(ROOT))
        if args.write:
            file.write_bytes(payload.encode("utf8"))
    print(f"{'已清理' if args.write else '待清理'} {len(edits)} 个资源文件")
    raise SystemExit(int(bool(edits) and not args.write))

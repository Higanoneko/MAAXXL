"""同步本机与无私有截图 CI 的测试名，避免改名导致 CI 选不中或误执行截图测试。"""
import ast
from pathlib import Path


def test_ci_selectors_resolve_to_existing_tests():
    root = Path(__file__).resolve().parents[1]
    lines = (root / "tests/ci.txt").read_text(encoding="utf8").splitlines()
    assert len(lines) == len(set(lines)), "重复 CI 选择器"
    for line in lines:
        path, _, name = line.removeprefix("--deselect=").partition("::")
        file = root / path
        assert file.is_file() and file.parent == root / "tests", line
        if name:
            syntax = ast.parse(file.read_text(encoding="utf8"), filename=path)
            assert any(isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.name == name
                       for f in syntax.body), line
        if line.startswith("--deselect="):
            assert path in lines and name, line

"""Pipeline 目录在检查、量取和回放时使用同一套解析语义。"""

import json

import pytest

from tools.pipeline_nodes import load_pipeline, read_json


def test_nested_jsonc_and_independent_overrides(tmp_path):
    group = tmp_path / "market"
    group.mkdir()
    (group / "items.jsonc").write_text(
        '// shared panel\n{"$meta": {}, "Pick": {"next": ["Panel"]}}', encoding="utf-8-sig",
    )
    (tmp_path / "common.json").write_text('{"Panel": {}}', encoding="utf-8")
    data = load_pipeline(tmp_path)
    assert data == {"Pick": {"next": ["Panel"]}, "Panel": {}}
    data["Pick"]["next"].clear()
    assert load_pipeline(tmp_path)["Pick"]["next"] == ["Panel"]


@pytest.mark.parametrize("conflict", ['{"Pick": {}}', '{"Panel": {"next": [], "next": []}}'])
def test_reject_duplicate_nodes_and_nested_fields(tmp_path, conflict):
    (tmp_path / "a.json").write_text('{"Pick": {}}', encoding="utf-8")
    (tmp_path / "b.jsonc").write_text(conflict, encoding="utf-8")
    with pytest.raises(ValueError, match="重复定义"):
        load_pipeline(tmp_path)


def test_bundle_and_extra_file_have_one_namespace(tmp_path):
    battle = tmp_path / "battle"
    battle.mkdir()
    entry = tmp_path / "daily.jsonc"
    (battle / "start.json").write_text('{"Start": {}}', encoding="utf-8")
    entry.write_text('{"Daily": {"next": ["Start"]}}', encoding="utf-8")
    assert load_pipeline(battle, entry) == {"Start": {}, "Daily": {"next": ["Start"]}}
    entry.write_text('{"Start": {}}', encoding="utf-8")
    with pytest.raises(ValueError, match="重复定义 Start"):
        load_pipeline(battle, entry)
    with pytest.raises(FileNotFoundError):
        load_pipeline(battle, tmp_path / "missing.json")


def test_strict_jsonc_preserves_strings_and_error_positions(tmp_path):
    source = tmp_path / "test.jsonc"
    text = '{"URL": "https://example.test/a/*b*/", "quote": "a\\"//b", // line\n/* block\n*/ "n": 1}'
    source.write_text(text, encoding="utf-8-sig")
    assert read_json(source, strict=True) == read_json(source) == {
        "URL": "https://example.test/a/*b*/", "quote": 'a"//b', "n": 1,
    }
    source.write_text(text[:-2] + "@}", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError) as error:
        read_json(source, strict=True)
    assert (error.value.lineno, error.value.colno) == (3, text.splitlines()[-1].index("1") + 1)
    for invalid in ('{"a": 1,}', '{"a": 1 /* unclosed', '{"a": 1/**/2}', '{"a": 1, "a": 2}'):
        source.write_text(invalid, encoding="utf-8")
        with pytest.raises(ValueError):
            read_json(source, strict=True)

"""保证跨文件符号、图片和语法错误能拦下发布。"""

import json
import sys

import pytest
from tools import validate_refs


def test_jumpback_target_is_literal_but_anchor_is_dynamic():
    assert validate_refs.iter_refs([
        "[JumpBack]GoHome", "[Anchor]ActivePage", "[JumpBack][Anchor]Retry",
        {"name": "Finish", "jump_back": True}, {"name": "Dynamic", "anchor": True},
    ]) == ["GoHome", "Finish"]


@pytest.mark.parametrize("broken", ["json", "target", "template", "inline_image", "inline_node", "inline_roi", "inline_direct_hit", "empty", "anchor", "default_error"])
def test_invalid_bundle_fails_validation(tmp_path, monkeypatch, broken):
    bundle = tmp_path / "base"
    (bundle / "pipeline").mkdir(parents=True)
    (bundle / "image").mkdir()
    monkeypatch.setattr(sys, "argv", ["validate_refs", str(bundle)])
    node = {"next": ["[JumpBack]Finish"]}
    nodes = {"Entry": node, "Finish": {}}
    if broken == "target":
        del nodes["Finish"]
    if broken == "anchor":
        node["anchor"] = {"AfterReward": "Missing"}
    if broken == "default_error":
        (bundle / "default_pipeline.json").write_text(
            json.dumps({"Default": {"on_error": ["Missing"]}}), encoding="utf-8"
        )
    if broken == "template":
        (bundle / "image/broken.png").write_bytes(b"TDEF")
        node["recognition"] = {"type": "TemplateMatch", "param": {"template": "broken.png"}}
    if broken in ("inline_image", "inline_node"):
        child = {"sub_name": "icon", "recognition": {"type": "TemplateMatch", "param": {"template": "missing.png"}}}
        part = {"type": "Or", "param": {"any_of": [child if broken == "inline_image" else "Missing"]}}
        node["recognition"] = {"type": "And", "param": {"all_of": ["Finish", {"recognition": part}]}}
    if broken == "inline_roi":
        # 另一个组合里声明的临时别名不能用作独立节点的 ROI。
        part = {"sub_name": "Row", "recognition": {"type": "OCR", "param": {}}}
        node["recognition"] = {"type": "And", "param": {"all_of": ["Finish", part]}}
        nodes["Finish"]["recognition"] = {"type": "OCR", "param": {"roi": "Row"}}
    if broken == "inline_direct_hit":
        bare = {"type": "ColorMatch", "param": {"lower": [0, 0, 0], "upper": [1, 1, 1]}}
        node["recognition"] = {"type": "And", "param": {"all_of": ["Finish", bare]}}
    if broken != "empty":
        (bundle / "pipeline/example.json").write_text(
            "{" if broken == "json" else json.dumps(nodes), encoding="utf-8"
        )
    assert validate_refs.main() == 1


def test_roi_can_reference_an_earlier_sibling_or_a_real_node(tmp_path, monkeypatch):
    path = tmp_path / "pipeline"
    path.mkdir()
    monkeypatch.setattr(sys, "argv", ["validate_refs", str(tmp_path)])
    item = {"sub_name": "Row", "recognition": {"type": "OCR", "param": {"roi": "Header"}}}
    label = {"recognition": {"type": "OCR", "param": {"roi": "Row"}}}
    group = {"type": "And", "param": {"all_of": ["Header", item, label]}}
    nodes = {"Entry": {"recognition": group}, "Header": {"recognition": {"type": "OCR"}}}
    file = path / "group.json"
    file.write_text(json.dumps(nodes), encoding="utf-8")
    assert validate_refs.main() == 0
    group["param"]["all_of"].reverse()
    file.write_text(json.dumps(nodes), encoding="utf-8")
    assert validate_refs.main() == 1

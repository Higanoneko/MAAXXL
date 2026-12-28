"""从子模块离线安装默认和韩语 OCR，兼容已部署的单模型目录。"""

import pytest

from tools.configure import OCR_SOURCES, configure_ocr_model


def test_ocr_upgrade_and_second_run_do_not_overwrite_existing(tmp_path):
    source = tmp_path / "MaaCommonAssets/OCR"
    dest = tmp_path / "resource/base/model/ocr"
    dest.mkdir(parents=True)
    (dest / "rec.onnx").write_bytes(b"local")
    (dest / "det.onnx").touch()
    for rel in OCR_SOURCES.values():
        path = source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rel.as_posix(), encoding="utf-8")
    configure_ocr_model(tmp_path)
    assert (dest / "rec.onnx").read_bytes() == b"local"
    assert (dest / "det.onnx").read_text() == "ppocr_v6/small/det.onnx"
    assert (dest / "ko_kr/det.onnx").read_text() == "ppocr_v4/zh_cn/det.onnx"
    assert (dest / "ko_kr/rec.onnx").read_text() == "ppocr_v3/ko_kr/rec.onnx"
    assert (dest / "ko_kr/keys.txt").read_text() == "ppocr_v3/ko_kr/keys.txt"
    source.rename(tmp_path / "offline")
    configure_ocr_model(tmp_path)


def test_missing_korean_assets_fail_before_installing_partial_set(tmp_path):
    base = tmp_path / "MaaCommonAssets/OCR/ppocr_v6/small"
    base.mkdir(parents=True)
    for name in ("keys.txt", "det.onnx", "rec.onnx"):
        (base / name).write_bytes(b"default")
    with pytest.raises(SystemExit, match="ko_kr"):
        configure_ocr_model(tmp_path)
    assert not (tmp_path / "resource").exists()


def test_release_removes_only_editor_keys_from_resource_documents(tmp_path):
    import json

    from tools.configure import copy_release_resources

    src, dest = tmp_path / "source", tmp_path / "out"
    doc = src / "base/pipeline/test.jsonc"
    doc.parent.mkdir(parents=True)
    text = """{
        // MPE layout
        "$__mpe_config_sample": {"filePath": "local-path"},
        "Entry": {"$__mpe_code": {"x": 3},
                  "desc": "$__mpe_literal",
                  "next": ["Exit"], "attach": {"mark": [{"$__mpe_code": 0, "key": "图标"}]}},
        "Exit": {}
    }"""
    doc.write_text(text, encoding="utf-8-sig")
    for name in ("icon.png", "labels.csv", "det.onnx", "keys.txt", "README.md", ".gitignore", "cache.bak"):
        (src / name).write_bytes(b"\x89PNG\r\n\x1a\n" if name == "icon.png" else name.encode())
    copy_release_resources(src, dest)
    out = json.loads((dest / doc.relative_to(src)).read_text(encoding="utf8"))
    assert out == {"Entry": {"desc": "$__mpe_literal", "next": ["Exit"], "attach": {"mark": [{"key": "图标"}]}},
                   "Exit": {}}
    assert doc.read_text(encoding="utf-8-sig") == text
    assert not (dest / ".gitignore").exists() and not (dest / "cache.bak").exists()
    for name in ("icon.png", "labels.csv", "det.onnx", "keys.txt", "README.md"):
        assert (dest / name).read_bytes() == (src / name).read_bytes()


def test_only_model_text_is_normalized_across_platforms(tmp_path):
    from tools.configure import copy_release_resources
    model = tmp_path / "src/model/ocr"
    model.mkdir(parents=True)
    (model / "keys.txt").write_bytes(b"X\r\nY\r\n")
    (model / "rec.onnx").write_bytes(b"\x00\r\n")
    copy_release_resources(tmp_path / "src", tmp_path / "bundle")
    assert (tmp_path / "bundle/model/ocr/keys.txt").read_bytes() == b"X\nY\n"
    assert (tmp_path / "bundle/model/ocr/rec.onnx").read_bytes() == b"\x00\r\n"
    assert (model / "keys.txt").read_bytes() == b"X\r\nY\r\n"

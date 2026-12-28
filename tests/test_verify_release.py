"""用九个极小的合成包测试发布前的完整性校验，校验器本身不需要联网。"""
import hashlib
from io import BytesIO
import json
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import jsonc
import pytest
from packaging.version import Version

from tools import maafw_release as fw, project_payload, verify_release as audit
from utils.recognition import matcher, single_text

ROOT = Path(__file__).resolve().parents[1]
TAG = "v0.5.0-beta"


def test_interface_builder_preserves_choices_and_brand():
    pi = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
    other = project_payload.interface_for(pi, {"child_exec": "test"}, "v2.0.0")
    assert other["task"] == pi["task"] and other["preset"] == pi["preset"]
    assert pi["agent"]["child_exec"] == "uv" and other["agent"] != pi["agent"]
    project = fw.tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert Version(pi["version"]) == Version(project["version"]) != Version(other["version"])
    with pytest.raises(ValueError):
        project_payload.interface_for(dict(pi, icon="../test.png"), {})


def test_matcher_binds_one_frame_and_drops_ambiguous_text():
    candidates = [SimpleNamespace(text=" 01 ")]
    records = {"n": SimpleNamespace(hit=False, filtered_results=candidates),
               "m": SimpleNamespace(hit=True, filtered_results=candidates * 2),
               "y": SimpleNamespace(hit=True, filtered_results=candidates)}
    frame = object()

    def run(name, image):
        assert image is frame
        return records.get(name)

    read = matcher(SimpleNamespace(run_recognition=run), frame)
    assert read("n") is read("absent") is None
    assert single_text(read("m")) == single_text(read("n")) == single_text(records["n"]) == ""
    assert single_text(read("y")) == " 01 "


def sample(folder, target, filename, build, change):
    portable = target == audit.PORTABLE
    pi = {"name": "MAAXXL", "icon": "./MAAXXL.png", "version": TAG,
          "task": [{"entry": "EndSession"}], "agent": {"child_exec": "uv", "child_args": ["--locked"]}}
    payload = {"MAAXXL.png": (ROOT / "assets/MAAXXL.png").read_bytes(), "PIPELINES.html": '<script id="catalog"></script>',
               "resource/base/file.json": "{}", "i18n/zh_cn.json": "{}", "agent/main.py": "# test"}
    info = {"maafw": build.python, "framework": build.tag}
    if portable:
        pi["agent"] = {"child_exec": "./python/python.exe", "child_args": ["-IB", "run_agent.py"]}
        for path in ("mxu.exe", "MXU-LICENSE", "python/python.exe", "maafw/MaaFramework.dll"):
            payload[path] = b"binary"
        key = "maafw/version.json"
    else:
        payload["uv.lock"] = (folder / "uv.lock").read_bytes()
        payload["MFAAvalonia.exe" if target.startswith("win-") else "MFAAvalonia"] = b"client"
        name = build.archive(*target.split("-"))
        info.update(archive=name, digest=build.digests[name], lock=fw.digest(folder / "uv.lock"))
        key = "maafw-version.json"
    payload.update({"interface.json": json.dumps(pi), key: json.dumps(info)})
    if target == "win-x86_64":
        payload.update(change)
    with ZipFile(folder / filename, "w") as z:
        for name, value in payload.items():
            z.writestr(("MAAXXL/" if portable else "") + name, value)


@pytest.mark.parametrize("change", [
    {}, {"config/test.json": "{}"}, {"agent/main.py": "# wrong"}, {"uv.lock": "different"},
    {"agent/UserData/profile.json": "private"}, {"resource/CONFIG/test.json": "private"},
    {"../outside/": ""}, {"notes.LoG": "private"}, {"MAAXXL.png": b"\x89PNG\r\n\x1a\nother"},
    {"MAAXXL.png": "missing"}, {"../outside.txt": "forbidden"}, {"i18n/zh_cn.json": "other"},
])
def test_all_payloads_agree_before_writing_checksums(tmp_path, change):
    files = audit.archive_names(TAG)
    assert len(files) == 9
    release = fw.Release("v8.2.0", {})
    release.digests.update({release.archive(os, arch): "sha256:" + "b" * 64
                            for os in fw.TARGETS for arch in fw.ARCHES})
    (tmp_path / "uv.lock").write_text('[[package]]\nname = "maafw"\nversion = "8.2.0"\n')
    inputs = tmp_path / "inputs"
    fw.export_build(release, inputs, tmp_path)
    with pytest.raises(ValueError, match="缺少"):
        audit.verify(tmp_path, TAG, inputs)
    for name, target in files.items():
        sample(tmp_path, target, name, release, change)
    checksum = tmp_path / "SHA256SUMS"
    if change:
        with pytest.raises(ValueError):
            audit.verify(tmp_path, TAG, inputs)
        assert not checksum.exists()
    else:
        audit.verify(tmp_path, TAG, inputs)
        assert checksum.read_text().splitlines() == [
            f"{hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()}  {name}" for name in sorted(files)
        ]


def test_mxu_download_requires_matching_archive(tmp_path, monkeypatch):
    from tools import package_local_mxu as mxu
    data = BytesIO()
    with ZipFile(data, "w") as zip_file:
        for key in ("mxu.exe", "LICENSE", "config/demo", "mxu.pdb"):
            zip_file.writestr(key, key)
    (tmp_path / (mxu.MXU.name + ".zip")).write_bytes(data.getvalue())
    monkeypatch.setattr(mxu.subprocess, "run", lambda *a, **k: None)
    dest = tmp_path / "output"
    with pytest.raises(RuntimeError, match="摘要"):
        mxu.install_mxu(dest, download=True)
    assert not dest.exists()
    monkeypatch.setattr(mxu, "MXU_SHA256", hashlib.sha256(data.getvalue()).hexdigest())
    mxu.install_mxu(dest, download=True)
    assert {path.name for path in dest.iterdir()} == {"mxu.exe", "MXU-LICENSE"}

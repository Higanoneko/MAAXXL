"""用九个极小的合成包测试发布前的完整性校验，校验器本身不需要联网。"""
import hashlib
import json
from zipfile import ZipFile, ZipInfo

import jsonc
import pytest
from packaging.version import Version

from tests import ROOT
from tools import maafw_release as fw, project_payload, verify_release as audit

TAG = "v1.0.0"
PUBLISHER = "CompanyName\0\0higanoneko\0".encode("utf-16-le")


def test_interface_builder_preserves_choices_and_brand():
    pi = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
    other = project_payload.interface_for(pi, {"child_exec": "test"}, "v2.0.0")
    assert other["task"] == pi["task"] and other["preset"] == pi["preset"]
    assert pi["agent"]["child_exec"] == "uv" and other["agent"] != pi["agent"]
    project = fw.tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert Version(pi["version"]) == Version(project["version"]) != Version(other["version"])
    assert project_payload.source_version(ROOT) == pi["version"]
    assert audit.windows.project_author() == "higanoneko"
    for path in pi["languages"].values():
        texts = json.loads((ROOT / "assets" / path).read_text(encoding="utf-8"))
        assert "[higanoneko](https://github.com/Higanoneko)" in texts[pi["contact"].removeprefix("$")]
    with pytest.raises(ValueError):
        project_payload.interface_for(dict(pi, icon="../test.png"), {})


def sample(folder, target, filename, build, change):
    is_mxu = target == audit.MXU
    pi = {"name": "MAAXXL", "icon": "./MAAXXL.png", "version": TAG,
          "task": [{"entry": "EndSession"}], "agent": {"child_exec": "uv", "child_args": ["--locked"]}}
    payload = {"MAAXXL.png": (ROOT / "assets/MAAXXL.png").read_bytes(), "PIPELINES.html": '<script id="catalog"></script>',
               "resource/base/file.json": "{}", "i18n/zh_cn.json": "{}", "agent/main.py": "# test"}
    info = {"maafw": build.python, "framework": build.tag}
    if is_mxu:
        pi["agent"] = {"child_exec": "./python/python.exe", "child_args": ["-IB", "run_agent.py"]}
        payload["MAAXXL.exe"] = PUBLISHER + payload["MAAXXL.png"] + "MAAXXL.exe".encode("utf-16-le")
        for path in audit.MXU_FILES - {"MAAXXL.exe"}:
            payload[path] = b"binary"
        payload["licenses/mxu.patch"] = audit.mxu.PATCH.read_bytes()
        payload["使用说明.txt"] = f"MAAXXL {TAG} · MXU 2.5.3\nMAAXXL.exe"
        key = "maafw/version.json"
    else:
        payload["uv.lock"] = (folder / "uv.lock").read_bytes()
        payload["README.md"] = f"# MAAXXL {TAG}"
        if target.client == "MFA":
            exe = "MFAAvalonia.exe" if target.platform == "win" else "MFAAvalonia"
            payload[exe] = PUBLISHER if target.platform == "win" else b"client"
            payload["README.md"] += f" · MFA\n{exe}"
        name = build.archive(target.platform, target.arch)
        info.update(archive=name, digest=build.digests[name], lock=fw.digest(folder / "uv.lock"))
        key = "maafw-version.json"
    payload.update({"interface.json": json.dumps(pi), key: json.dumps(info)})
    change_mxu = any(k.lower().endswith(".exe") and k != "MFAAvalonia.exe" for k in change)
    if target == (audit.MXU if change_mxu else audit.install_target("win", "x86_64")):
        payload.update(change)
    with ZipFile(folder / filename, "w") as z:
        for name, value in payload.items():
            row = ZipInfo(("MAAXXL/" if is_mxu else "") + name)
            if name == "MFAAvalonia":
                row.external_attr = 0o100755 << 16
            z.writestr(row, value)


@pytest.mark.parametrize("change", [
    {}, {"mxu.exe": b"obsolete"}, {"maaxxl.exe": b"wrong case"}, {"MAAXXL.exe": b"no icon"},
    {"MAAXXL.exe": (ROOT / "assets/MAAXXL.png").read_bytes() + "MAAXXL.exe\0CompanyName\0\0misteo\0".encode("utf-16-le")},
    {"MFAAvalonia.exe": "CompanyName\0\0Higanoneko\0".encode("utf-16-le")},
    {"MFAAvalonia": b"wrong client"}, {"README.md": f"# MAAXXL {TAG} · MXU · MFAAvalonia.exe"},
    {"README.md": f"# MAAXXL {TAG} · MFAA\nMFAAvalonia.exe"},
    {"README.md": f"# MAAXXL {TAG} · MFA"}, {"README.md": "# MAAXXL v0.5.0 · MFA\nMFAAvalonia.exe"},
    {"config/test.json": "{}"}, {"agent/main.py": "# wrong"}, {"uv.lock": "different"},
    {"agent/UserData/profile.json": "private"}, {"resource/CONFIG/test.json": "private"},
    {"../outside/": ""}, {"notes.LoG": "private"}, {"MAAXXL.png": b"\x89PNG\r\n\x1a\nother"},
    {"python/tests/a.py": "private"}, {"agent/unused.PDB": b"debug"}, {"a": "1", "A": "2"},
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


@pytest.mark.parametrize("mode", ["missing", "wrong_revision", "wrong_hash", "valid"])
def test_native_cache_is_checked_even_offline(tmp_path, monkeypatch, mode):
    from tools.release import client, native

    monkeypatch.setattr(native, "CACHE", tmp_path)
    dest = tmp_path / f"MXU-{native.identity(client)}"
    if mode == "missing":
        with pytest.raises(FileNotFoundError, match="tools.release.native"):
            native.prepare(client, offline=True)
        assert not dest.exists()
        return
    dest.mkdir()
    for file in client.FILES:
        (dest / file).write_bytes(b"content")
    manifest = native.manifest(dest, client)
    if mode == "wrong_revision":
        manifest["revision"] = "unknown"
    if mode == "wrong_hash":
        (dest / "mxu.exe").write_bytes(b"unexpected")
    (dest / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if mode == "valid":
        assert native.prepare(client, offline=True) == dest
    else:
        with pytest.raises(RuntimeError, match="缓存被修改"):
            native.prepare(client, offline=True)


def test_unix_clients_require_an_executable_bit(tmp_path):
    release = fw.Release("v8.2.0", {})
    target = audit.install_target("linux", "x86_64")
    release.digests[release.archive("linux", "x86_64")] = "sha256:" + "a" * 64
    (tmp_path / "uv.lock").write_bytes(b"lock")
    sample(tmp_path, target, "base.zip", release, {})
    bad = tmp_path / "bad.zip"
    with ZipFile(tmp_path / "base.zip") as src, ZipFile(bad, "w") as out:
        for name in src.namelist():
            out.writestr(name, src.read(name))
    with pytest.raises(ValueError, match="可执行权限"):
        audit.inspect(bad, target, TAG, release, fw.digest(tmp_path / "uv.lock"))


def test_archive_name_stays_local_unless_a_valid_tag_is_supplied():
    assert audit.MXU.archive_name() == "MAAXXL-win-x86_64-local-MXU.zip"
    for target in audit.archive_names(TAG).values():
        with pytest.raises(ValueError):
            target.archive_name("v1.0.0/../other")


@pytest.mark.parametrize("tag", ["v1.0.0", "v1.2.3-beta.2"])
def test_release_names_distinguish_clients_on_every_desktop(tag):
    files = audit.archive_names(tag)
    assert set(files) == {
        f"MAAXXL-win-x86_64-{tag}-MXU.zip",
        *(f"MAAXXL-{os}-{arch}-{tag}-MFA.zip" for os in ("win", "linux", "macos")
          for arch in ("aarch64", "x86_64")),
        *(f"MAAXXL-android-{arch}-{tag}.zip" for arch in ("aarch64", "x86_64")),
    }
    assert files[f"MAAXXL-win-x86_64-{tag}-MXU.zip"] == audit.MXU
    assert files[f"MAAXXL-win-x86_64-{tag}-MFA.zip"].client == "MFA"
    assert files[f"MAAXXL-android-aarch64-{tag}.zip"].client is None


def test_unicode_resource_paths_and_permissions_survive_archiving(tmp_path):
    from tools.release import write_zip

    root = tmp_path / "install"
    root.mkdir()
    files = ["léo_shard.png", "依赖库安装.sh"]
    for name in files:
        (root / name).write_bytes(name.encode())
    script = root / files[1]
    script.chmod(0o755)
    target = tmp_path / "dist/release.zip"
    write_zip(root, target, files)
    with ZipFile(target) as z:
        assert sorted(z.namelist()) == sorted(files)
        for name in files:
            assert z.getinfo(name).flag_bits & 0x800
            assert z.read(name) == name.encode()
        assert z.getinfo(script.name).external_attr >> 16 & 0o111 == script.stat().st_mode & 0o111
    with pytest.raises(FileExistsError):
        write_zip(root, target, files)
    with pytest.raises(ValueError, match="安装目录之外"):
        write_zip(root, root / "bad.zip", files)
    with pytest.raises(ValueError, match="不在安装目录内"):
        write_zip(root, tmp_path / "outside.zip", ["../install/léo_shard.png"])
    assert not (tmp_path / "outside.zip").exists()


def test_release_zip_uses_one_utc_timestamp_for_identical_inputs(tmp_path, monkeypatch):
    import os

    from tools.release import write_zip

    root = tmp_path / "source"
    root.mkdir()
    files = ["agent.py", "跳过.png"]
    for name in files:
        (root / name).write_bytes(name.encode())
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1704067201")
    write_zip(root, a, files, prefix="MAAXXL/")
    for name in files:
        os.utime(root / name, (1600000000, 1600000000))
    write_zip(root, b, reversed(files), prefix="MAAXXL/")

    assert a.read_bytes() == b.read_bytes()
    with ZipFile(a) as archive:
        # ZIP 时间精度为两秒，奇数秒向下取整。
        assert {item.date_time for item in archive.infolist()} == {(2024, 1, 1, 0, 0, 0)}
        assert archive.read("MAAXXL/跳过.png") == "跳过.png".encode()


def test_invalid_release_timestamp_cannot_leave_an_archive(tmp_path, monkeypatch):
    from tools.release import write_zip

    root = tmp_path / "input"
    root.mkdir()
    (root / "one").touch()
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "invalid")
    output = tmp_path / "invalid.zip"
    with pytest.raises(ValueError, match="SOURCE_DATE_EPOCH"):
        write_zip(root, output, ["one"])
    assert not output.exists()

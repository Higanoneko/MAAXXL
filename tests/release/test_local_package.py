"""用极小的暂存目录测试本机更新与归档，无需启动 MXU。"""

import hashlib
import json
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

from tools import package_local_mxu as package
from tools import pipeline_nodes
from tools.release import runtime

pytestmark = pytest.mark.skipif(sys.version_info < (3, 12), reason="本机打包工具要求 Python 3.12+")


def test_package_checks_saved_user_profiles(monkeypatch):
    assets = package.ROOT / "assets"
    package.review_presets(assets)
    original = pipeline_nodes.read_json
    pi = original(assets / "interface.json")
    monkeypatch.setattr(pipeline_nodes, "read_json", lambda p: pi if p == assets / "interface.json" else original(p))
    assert [len(p["task"]) for p in pi["preset"]] == [16, 14, 6, 7]
    assert [p["name"] for p in pi["preset"]] == ["日常", "日常Lite", "推图", "特殊功能"]
    full, lite = (p["task"] for p in pi["preset"][:2])
    assert lite == [t for t in full if t["name"] not in ("日常观光工坊", "日常健身中心")]
    assert [t["name"] for p in pi["preset"] for t in p["task"] if not t.get("enabled", True)] == [
        "商城限时金酒铃购物", "自动赠送许愿池碎片", "密室逃脱自动探图",
    ]
    full[-1]["option"]["关闭MAAXXL"] = "Yes"
    with pytest.raises(ValueError, match="关闭游戏"):
        package.review_presets(assets)
    full[-1]["option"].pop("关闭MAAXXL")
    lite[0]["enabled"] = False
    with pytest.raises(ValueError, match="启动与登录"):
        package.review_presets(assets)
    lite[0].pop("enabled")
    pi["preset"].pop()
    with pytest.raises(ValueError, match="默认配置"):
        package.review_presets(assets)


@pytest.fixture
def installed(tmp_path, monkeypatch):
    monkeypatch.setattr(package, "OUTPUT", tmp_path / "local")
    monkeypatch.setattr(package, "OWNED", ("MAAXXL.exe", "resource"))

    def staged(name):
        path = tmp_path / name / "payload"
        (path / "resource").mkdir(parents=True)
        (path / "MAAXXL.exe").write_bytes(b"application")
        (path / "resource/entry.json").write_text(name)
        return path

    package.publish(staged("original"))
    (package.OUTPUT / "config").mkdir()
    (package.OUTPUT / "config/user.json").write_text("local")
    return staged


def legacy_installation(filename="mxu.exe"):
    dest = package.OUTPUT
    temporary = (dest / "MAAXXL.exe").rename(dest / "previous.tmp")
    temporary.rename(dest / filename)
    previous = json.loads((dest / package.MANIFEST).read_text(encoding="utf-8"))
    previous[filename] = previous.pop("MAAXXL.exe")
    package.write_json(dest / package.MANIFEST, previous)
    return dest


@pytest.mark.parametrize("filename", ["mxu.exe", "maaxxl.exe"])
def test_upgrade_only_removes_managed_legacy_exe(installed, filename):
    dest = legacy_installation(filename)
    with pytest.raises(RuntimeError, match="启动文件名"):
        package.archive(dest)
    package.publish(installed("upgrade"))
    assert [p.name for p in dest.glob("*.exe")] == ["MAAXXL.exe"]
    assert (dest / "config/user.json").read_text() == "local"
    with ZipFile(package.archive(dest)) as bundle:
        assert set(bundle.namelist()) == {"MAAXXL/MAAXXL.exe", "MAAXXL/resource/entry.json"}


@pytest.mark.parametrize("other", ["mxu.exe", "MAAXXL.exe"])
def test_upgrade_refuses_unmanaged_or_edited_executable(installed, other):
    dest = legacy_installation()
    (dest / other).write_bytes(b"custom")
    with pytest.raises(RuntimeError):
        package.publish(installed("blocked"))
    assert (dest / other).read_bytes() == b"custom"
    assert (dest / "resource/entry.json").read_text() == "original"


@pytest.mark.parametrize("filename", ["mxu.exe", "maaxxl.exe"])
def test_failed_upgrade_restores_the_old_startup_file(installed, monkeypatch, filename):
    dest = legacy_installation(filename)
    previous = (dest / package.MANIFEST).read_bytes()
    source = installed("upgrade")
    real = Path.rename

    def fail(self, target):
        if self == source / "resource":
            raise PermissionError("in use")
        return real(self, target)

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(PermissionError):
        package.publish(source)
    assert [p.name for p in dest.glob("*.exe")] == [filename]
    assert (dest / package.MANIFEST).read_bytes() == previous
    assert (dest / "config/user.json").read_text() == "local"


def test_update_keeps_executable_and_omits_private_config(installed, monkeypatch):
    rename = Path.rename

    def guard(self, dest):
        assert self.name != "MAAXXL.exe"
        return rename(self, dest)

    monkeypatch.setattr(Path, "rename", guard)
    package.publish(installed("revised"))
    assert (package.OUTPUT / "config/user.json").read_text() == "local"
    with ZipFile(package.archive(package.OUTPUT)) as bundle:
        assert set(bundle.namelist()) == {"MAAXXL/MAAXXL.exe", "MAAXXL/resource/entry.json"}
        assert bundle.read("MAAXXL/resource/entry.json") == b"revised"


def test_fresh_client_keeps_existing_application_and_rejects_reuse(installed):
    old = package.OUTPUT
    previous = package.fingerprint(old)
    new = old.parent / "fresh"
    package.publish(installed("updated"), fresh=new)
    assert (new / "resource/entry.json").read_text() == "updated"
    assert not (new / "config").exists() and not (new / "userdata").exists()
    with ZipFile(package.archive(new)) as bundle:
        assert bundle.read("MAAXXL/resource/entry.json") == b"updated"
        assert all("/config/" not in name for name in bundle.namelist())
    with pytest.raises(RuntimeError, match="已存在"):
        package.main(fresh=old)
    with pytest.raises(FileExistsError):
        package.publish(installed("collision"), fresh=new)
    assert (new / "resource/entry.json").read_text() == "updated"
    assert (old / "config/user.json").read_text() == "local"
    assert package.fingerprint(old) == previous


def test_archive_replaces_checksum_only_after_validation(installed):
    path = package.archive(package.OUTPUT)
    sidecar = path.with_suffix(".zip.sha256")
    original = sidecar.read_bytes()
    package.publish(installed("revised"))
    assert package.archive(package.OUTPUT) == path
    expected = f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n".encode()
    assert sidecar.read_bytes() == expected != original
    (package.OUTPUT / "resource/entry.json").write_text("manual")
    with pytest.raises(RuntimeError):
        package.archive(package.OUTPUT)
    assert sidecar.read_bytes() == expected
    assert hashlib.sha256(path.read_bytes()).hexdigest() == expected.decode().split()[0]


@pytest.mark.parametrize("prior", [False, True])
@pytest.mark.parametrize("blocked", [".zip", ".zip.sha256"])
def test_archive_publication_failure_keeps_the_previous_pair(installed, monkeypatch, prior, blocked):
    path = package.OUTPUT.parent / "MAAXXL-win-x86_64-local-MXU.zip"
    sidecar = path.with_suffix(".zip.sha256")
    if prior:
        package.archive(package.OUTPUT)
    before = {f: f.read_bytes() if f.exists() else None for f in (path, sidecar)}
    package.publish(installed("revised"))
    replace = Path.replace

    def fail_one(source, target):
        if target == path.with_suffix(blocked):
            raise PermissionError("in use")
        return replace(source, target)

    monkeypatch.setattr(Path, "replace", fail_one)
    with pytest.raises(PermissionError, match="in use"):
        package.archive(package.OUTPUT)
    assert {f: f.read_bytes() if f.exists() else None for f in (path, sidecar)} == before


@pytest.mark.parametrize("code", [5, 32, 33])
def test_archive_retries_short_sharing_conflict_only(installed, monkeypatch, code):
    replace = Path.replace
    attempts = []
    waits = []

    def transient(source, target):
        if target.suffix == ".zip":
            attempts.append(source)
            if len(attempts) == 1:
                error = PermissionError("busy")
                error.winerror = code
                raise error
        return replace(source, target)

    monkeypatch.setattr(Path, "replace", transient)
    monkeypatch.setattr(package.time, "sleep", waits.append)
    path = package.archive(package.OUTPUT)
    assert len(attempts) == 2 and len(waits) == 1
    assert path.with_suffix(".zip.sha256").read_text().split()[0] == hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize(("code", "attempts"), [(5, 5), (19, 1)])
def test_archive_persistent_error_does_not_leave_mismatched_checksum(installed, monkeypatch, code, attempts):
    path = package.archive(package.OUTPUT)
    checksum = path.with_suffix(".zip.sha256")
    previous = path.read_bytes(), checksum.read_bytes()
    package.publish(installed("revised"))
    replace = Path.replace
    calls = []

    def deny_zip(source, target):
        if target == path:
            calls.append(source)
            error = PermissionError("in use")
            error.winerror = code
            raise error
        return replace(source, target)

    monkeypatch.setattr(Path, "replace", deny_zip)
    monkeypatch.setattr(package.time, "sleep", lambda _: None)
    with pytest.raises(PermissionError, match="in use"):
        package.archive(package.OUTPUT)
    assert len(calls) == attempts
    assert (path.read_bytes(), checksum.read_bytes()) == previous


def test_modified_resource_blocks_update_and_export(installed):
    path = package.OUTPUT / "resource/entry.json"
    path.write_text("manual")
    with pytest.raises(RuntimeError):
        package.publish(installed("revised"))
    with pytest.raises(RuntimeError):
        package.archive(package.OUTPUT)
    assert path.read_text() == "manual"


def test_upgrade_pre_language_package_and_reject_later_missing_files(installed, monkeypatch):
    monkeypatch.setattr(package, "OWNED", ("MAAXXL.exe", "resource", "i18n"))
    def translated(name):
        out = installed(name)
        (out / "i18n").mkdir()
        (out / "i18n/ja_jp.json").write_text("{}")
        return out

    package.publish(translated("translated"))
    assert (package.OUTPUT / "config/user.json").read_text() == "local"
    with ZipFile(package.archive(package.OUTPUT)) as bundle:
        assert bundle.read("MAAXXL/i18n/ja_jp.json") == b"{}"
    (package.OUTPUT / "i18n").rename(package.OUTPUT / "removed-language")
    with pytest.raises(RuntimeError):
        package.publish(translated("future"))
    with pytest.raises(RuntimeError):
        package.archive(package.OUTPUT)


def test_every_template_is_decodable_and_invalid_files_block_release(tmp_path):
    from PIL import Image
    from tools.configure import copy_release_resources

    base = package.ROOT / "assets/resource/base/image"
    for file in base.rglob("*.png"):
        with Image.open(file) as data:
            assert data.format == "PNG"
            data.load()
    fresh = tmp_path / "base/image"
    fresh.mkdir(parents=True)
    Image.new("RGB", (16, 16)).save(fresh / "close.png")
    copy_release_resources(fresh, tmp_path / "valid")
    assert package.verify_images(tmp_path / "valid") == 1
    (fresh / "invalid.png").write_bytes(b"not a template")
    with pytest.raises(OSError):
        package.verify_images(fresh)
    with pytest.raises(ValueError, match="invalid.png"):
        copy_release_resources(fresh, tmp_path / "bad")


def test_runtime_follows_lock_including_transitive_dependencies():
    packages = {d.name.lower() for d in runtime.runtime_distributions()}
    assert {"maafw", "numpy", "opencv-python", "maaagentbinary"} <= packages
    assert packages.isdisjoint({"pytest", "maafw-cli", "json-with-comments", "pillow"})


def test_new_runtime_dependency_and_version_mismatch(monkeypatch):
    from types import SimpleNamespace
    from tools.release import runtime as builder

    found = {"name": "future-package", "version": "2.1.0"}
    output = 'future-package==2.1.0\nunsupported==1.0 ; python_version < "2.7"\n'
    monkeypatch.setattr(builder.subprocess, "check_output", lambda *args, **kwargs: output)
    monkeypatch.setattr(builder.metadata, "distribution", lambda name: SimpleNamespace(**found))
    assert [dist.name for dist in builder.runtime_distributions()] == ["future-package"]
    found["version"] = "1.0.0"
    with pytest.raises(RuntimeError, match="依赖不匹配"):
        list(builder.runtime_distributions())


@pytest.mark.parametrize("state", ["legacy", "local-file", "modified"])
def test_upgrade_guide_without_overwriting_private_data(installed, monkeypatch, state):
    from tools.package_guide import GUIDE

    monkeypatch.setattr(package, "OWNED", (*package.OWNED, GUIDE))
    manual = package.OUTPUT / GUIDE

    def with_guide(name):
        out = installed(name)
        (out / GUIDE).write_text(name)
        return out

    if state == "legacy":
        package.publish(with_guide("new"))
        with ZipFile(package.archive(package.OUTPUT)) as bundle:
            assert bundle.read(f"MAAXXL/{GUIDE}") == b"new"
            assert "MAAXXL/config/user.json" not in bundle.namelist()
    else:
        if state == "modified":
            package.publish(with_guide("first"))
        manual.write_text("user file")
        with pytest.raises(RuntimeError):
            package.publish(with_guide("new"))
        with pytest.raises(RuntimeError):
            package.archive(package.OUTPUT)
        assert manual.read_text() == "user file"
    assert (package.OUTPUT / "config/user.json").read_text() == "local"


def test_client_symbol_scan_ignores_concatenated_library_labels():
    program = (b"unknownMaaAgentServer\x00.dllMaaAgentServerMaaToolkit\x00"
               b"\xffMaaTaskerCreate\x00MaaUnresolvedSymbol\x00")
    assert package.framework_symbols(program) == {b"MaaTaskerCreate", b"MaaUnresolvedSymbol"}


@pytest.mark.parametrize("file", [
    "numpy/_core/_multiarray_tests.cp314-win_amd64.pyd", "numpy/conftest.py", "numpy/f2py/main.py",
    "numpy/testing/_private/utils.py", "pkg/tests/test.py", "pkg/file.pdb", "pkg-1.dist-info/METADATA",
    "../../../Scripts/tool.exe",
])
def test_runtime_excludes_test_and_development_files(file):
    assert not runtime.runtime_file(Path(file))


@pytest.mark.parametrize("file", [
    "numpy/_pytesttester.py", "numpy/_core/_multiarray_umath.cp314-win_amd64.pyd",
    "pkg-1.dist-info/licenses/LICENSE", "maa/bin/MaaFramework.dll",
])
def test_runtime_keeps_required_imports_and_licenses(file):
    assert runtime.runtime_file(Path(file))

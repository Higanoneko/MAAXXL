"""用极小的暂存目录测试本机更新与归档，无需启动 MXU。"""

import hashlib
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

from tools import package_local_mxu as package
from tools import replay_preset

pytestmark = pytest.mark.skipif(sys.version_info < (3, 12), reason="本机打包工具要求 Python 3.12+")


def test_package_audits_all_free_presets_without_running_devices(monkeypatch):
    assets = package.ROOT / "assets"
    package.review_presets(assets)
    original = replay_preset.read_json
    pi = original(assets / "interface.json")
    monkeypatch.setattr(replay_preset, "read_json", lambda p: pi if p == assets / "interface.json" else original(p))
    extended = next(p["task"] for p in pi["preset"] if p["name"] == "扩展日常")
    market = next(t for t in extended if t["name"] == replay_preset.MARKET)
    market["option"]["购买金币商品"] = "Yes"
    with pytest.raises(ValueError):
        package.review_presets(assets)
    pi["preset"].pop()
    with pytest.raises(RuntimeError):
        package.review_presets(assets)


@pytest.fixture
def installed(tmp_path, monkeypatch):
    monkeypatch.setattr(package, "OUTPUT", tmp_path / "local")
    monkeypatch.setattr(package, "OWNED", ("mxu.exe", "resource"))

    def staged(name):
        path = tmp_path / name / "payload"
        (path / "resource").mkdir(parents=True)
        (path / "mxu.exe").write_bytes(b"application")
        (path / "resource/entry.json").write_text(name)
        return path

    package.publish(staged("original"))
    (package.OUTPUT / "config").mkdir()
    (package.OUTPUT / "config/user.json").write_text("local")
    return staged


def test_update_keeps_executable_and_omits_private_config(installed, monkeypatch):
    rename = Path.rename

    def guard(self, dest):
        assert self.name != "mxu.exe"
        return rename(self, dest)

    monkeypatch.setattr(Path, "rename", guard)
    package.publish(installed("revised"))
    assert (package.OUTPUT / "config/user.json").read_text() == "local"
    with ZipFile(package.archive(package.OUTPUT)) as bundle:
        assert set(bundle.namelist()) == {"MAAXXL/mxu.exe", "MAAXXL/resource/entry.json"}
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
    path = package.OUTPUT.parent / "MAAXXL-win-x64-local.zip"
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
    monkeypatch.setattr(package, "OWNED", ("mxu.exe", "resource", "i18n"))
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
    packages = {d.name.lower() for d in package.runtime_distributions()}
    assert {"maafw", "numpy", "opencv-python", "pillow"} <= packages
    assert packages.isdisjoint({"pytest", "maafw-cli", "json-with-comments"})


def test_new_runtime_dependency_and_version_mismatch(monkeypatch):
    from types import SimpleNamespace
    from tools import package_local_mxu as builder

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

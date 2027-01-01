"""构建版本必须只解析一次，Python、SDK、锁文件、各平台和客户端共用同一发布。"""

import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import sys
from zipfile import ZipFile

import pytest
from packaging.version import Version

from tools import install, project_payload
from tools import maafw_release as fw


def sample(tag="v8.1.0-rc.4", date="2026-03-10", number=10, draft=False):
    return {"tag_name": tag, "id": number, "published_at": date + "T00:00:00Z", "draft": draft,
            "assets": [{"name": f"MAA-{os}-{arch}-{tag}.zip", "digest": "sha256:" + "0" * 64}
                       for os in fw.TARGETS for arch in fw.ARCHES]}


def lock(folder, version):
    (folder / "uv.lock").write_text(f'[[package]]\nname = "maafw"\nversion = "{version}"\n', encoding="utf-8")


def sdk(folder, release, *, extra=None, omit=""):
    name = release.archive("win", "x86_64")
    contents = {
        "bin/MaaFramework.dll": b"native", "bin/MaaAgentClient.dll": b"client",
        "bin/MaaAgentServer.dll": b"server", "bin/plugins/other.dll": b"plugin",
        "tools/interface.schema.json": b"{}", "tools/pipeline.schema.json": b"{}",
        "share/MaaAgentBinary/maatouch/universal/maatouch": b"adb",
        "examples/release.txt": b"extra",
    }
    with ZipFile(folder / name, "w") as z:
        for key, value in {**contents, **(extra or {})}.items():
            if key != omit:
                z.writestr(key, value)
    digests = {**release.digests, name: fw.digest(folder / name)}
    return fw.Release.parse(release.tag, digests)


@pytest.mark.parametrize("suffix,normalized", [
    ("", ""), ("-alpha.2", "a2"), ("-beta.12", "b12"), ("-rc.4", "rc4")
])
def test_latest_published_including_previews_excludes_drafts(suffix, normalized):
    rows = [sample("v7.0.0", "2026-03-09"), sample("v8.1.0" + suffix),
            sample("v8.2.0", "2026-04-30", draft=True)]
    latest = fw.latest(rows)
    assert latest.python == "8.1.0" + normalized
    assert len(latest.digests) == 8
    assert latest.archive("win", "aarch64") == "MAA-win-aarch64-" + latest.tag + ".zip"


@pytest.mark.parametrize("bad", ["missing", "invalid", "tag", "empty"])
def test_never_fallback_to_an_older_build(bad):
    data = [sample("v7.0.0", "2026-03-09"), sample()]
    if bad == "missing":
        data[-1]["assets"].pop()
    elif bad == "invalid":
        data[-1]["assets"][1]["digest"] = "sha256:0123"
    elif bad == "tag":
        data[-1]["tag_name"] = "../../non-version"
    else:
        data = []
    with pytest.raises(ValueError):
        fw.latest(data)


@pytest.mark.parametrize("failure", ["missing-on-pypi", "stale", "none"])
def test_targeted_upgrade_keeps_old_lock_until_uv_accepts_it(tmp_path, monkeypatch, failure):
    (tmp_path / "pyproject.toml").write_text('[project]\ndependencies = ["maafw"]\n')
    lock(tmp_path, "7.0.0")
    release = fw.latest([sample()])
    calls = []

    def run(args, *, cwd, check):
        assert check and cwd.parent == tmp_path
        calls.append(args)
        if "--upgrade-package" in args:
            assert args[-1] == "maafw==8.1.0rc4"
            if failure == "missing-on-pypi":
                raise subprocess.CalledProcessError(1, args)
            if failure == "none":
                lock(cwd, release.python)
        else:
            assert args == ["uv", "lock", "--check"]
            assert fw.locked_version(tmp_path) == Version("7.0.0")

    monkeypatch.setattr(fw.subprocess, "run", run)
    if failure == "none":
        fw.update_lock(release, tmp_path)
        assert len(calls) == 2 and fw.locked_version(tmp_path) == Version(release.tag)
    else:
        with pytest.raises((subprocess.CalledProcessError, ValueError)):
            fw.update_lock(release, tmp_path)
        assert fw.locked_version(tmp_path) == Version("7.0.0")
    assert not any(tmp_path.glob(".maafw-*"))


@pytest.mark.parametrize("change", ["lock", "python", "archive", "tag"])
def test_build_metadata_prevents_mixed_versions(tmp_path, change):
    release = fw.latest([sample()])
    lock(tmp_path, "8.0.0")
    inputs = tmp_path / "shared"
    with pytest.raises(ValueError, match="不一致"):
        fw.export_build(release, inputs, tmp_path)
    lock(tmp_path, release.python)
    fw.export_build(release, inputs, tmp_path)
    assert fw.load_build(inputs) == release
    source = inputs / "maafw.json"
    data = json.loads(source.read_text())
    if change == "lock":
        lock(inputs, "7.9.0")
    elif change == "python":
        data["python"] = "8.0.0"
    elif change == "tag":
        data["tag"] = "v8.9.0"
    else:
        data["assets"].popitem()
    source.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        fw.load_build(inputs)


@pytest.mark.parametrize("which", ["sdk", "python", "requested", "lock"])
def test_check_actual_loaded_library_and_distribution(tmp_path, monkeypatch, which):
    release = fw.latest([sample()])
    library = SimpleNamespace(version=lambda: release.tag)
    monkeypatch.setitem(sys.modules, "maa", SimpleNamespace(Library=library))
    monkeypatch.setattr(fw.metadata, "version", lambda name: "v8.1.0-rc.4")
    lock(tmp_path, release.python)
    assert fw.check_runtime(tmp_path, release.tag) == release.tag
    expected = release.tag
    if which == "sdk":
        library.version = lambda: "v7.0.0"
    elif which == "python":
        monkeypatch.setattr(fw.metadata, "version", lambda name: "7.0.0")
    elif which == "requested":
        expected = "v7.0.0"
    else:
        lock(tmp_path, "7.0.0")
    with pytest.raises(ValueError, match="版本不一致"):
        fw.check_runtime(tmp_path, expected)


@pytest.mark.parametrize("bad", ["digest", "escape", "empty", "schema", "binary"])
def test_untrusted_or_incomplete_sdk_stops_build(tmp_path, bad):
    release = fw.latest([sample()])
    extra = {"bin/../../escape": b"bad"} if bad == "escape" else {}
    if bad == "empty":
        extra["bin/MaaAgentClient.dll"] = b""
    omit = {"schema": "tools/interface.schema.json", "binary": "bin/MaaFramework.dll"}.get(bad)
    checked = sdk(tmp_path, release, extra=extra, omit=omit)
    with pytest.raises(ValueError):
        fw.stage_sdk(release if bad == "digest" else checked, "win", "x86_64", tmp_path / "out", tmp_path)
    assert not (tmp_path / "escape").exists()


def test_package_does_not_use_frontend_framework_or_other_lock(tmp_path, monkeypatch):
    release = sdk(tmp_path, fw.latest([sample()]))
    inputs, dest, frontend = (tmp_path / p for p in ("verified", "install", "ui"))
    lock(tmp_path, release.python)
    fw.export_build(release, inputs, tmp_path)
    lock(tmp_path, "7.0.0")
    for file in ("MFAAvalonia.exe", "runtimes/win-x64/native/MaaFramework.dll", "plugins/win-x64/old.dll",
                 "libs/MaaAgentBinary/old", "MaaAgentBinary/old"):
        path = frontend / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"frontend")
    # 构造仅含版本资源的 .NET 启动器替身，实际执行与 Windows 通用包相同的资源编辑器。
    source = frontend / "MFAAvalonia.exe"
    subprocess.run(["node", "--input-type=module", "-e", """
        import {writeFileSync} from 'node:fs';
        import {NtExecutable, NtExecutableResource, Resource} from 'resedit';
        const exe = NtExecutable.createEmpty(false, false);
        const resources = NtExecutableResource.from(exe);
        const values = {CompanyName: 'MFAAvalonia', ProductName: 'MFAAvalonia', ProductVersion: '2.18.0',
                        LegalCopyright: 'Upstream', OriginalFilename: 'MFAAvalonia.dll'};
        Resource.VersionInfo.create(0, {}, [{lang: 0, codepage: 1200, values}])
            .outputToResourceEntries(resources.entries);
        resources.outputResource(exe);
        writeFileSync(process.argv[1], Buffer.from(exe.generate()));
    """, source], cwd=install.ROOT, check=True)
    original = source.read_bytes()
    revision = "d" * 40
    monkeypatch.setenv("GITHUB_SHA", revision)
    monkeypatch.setattr(project_payload, "configure_ocr_model", lambda _: None)
    with pytest.raises(ValueError, match="期望"):
        install.build("v1.2.3", "win", "x86_64", inputs, dest, tmp_path, frontend, "v7.0.0")
    assert not dest.exists()
    install.build("v1.2.3", "win", "x86_64", inputs, dest, tmp_path, frontend, release.tag)
    sources = (dest / "licenses/SOURCES.md").read_text(encoding="utf-8")
    assert f"/blob/{revision}/tools/brand_windows.mjs" in sources and "/tree/main/" not in sources
    launcher = (dest / source.name).read_bytes()
    assert source.read_bytes() == original and not install.windows.has_author(original)
    assert install.windows.has_author(launcher)
    assert all(value.encode("utf-16-le") in launcher for value in ("MFAAvalonia.dll", "Upstream", "2.18.0"))
    assert (dest / "runtimes/win-x64/native/MaaFramework.dll").read_bytes() == b"native"
    assert (dest / "plugins/win-x64/other.dll").read_bytes() == b"plugin"
    assert (dest / "uv.lock").read_bytes() == (inputs / "uv.lock").read_bytes()
    assert (dest / "PIPELINES.html").read_text(encoding="utf-8").count('id="catalog"') == 1
    readme = (dest / "README.md").read_text(encoding="utf-8")
    assert all(term in readme for term in ("v1.2.3", "PIPELINES.html", "MFAAvalonia.exe"))
    assert not list(dest.rglob("old*"))
    pipelines = sorted((dest / "resource/base/pipeline").rglob("*.json"))
    assert pipelines and all("$__mpe_" not in p.read_text(encoding="utf8") for p in pipelines)
    assert not list((dest / "resource").rglob(".gitignore"))
    assert not list(dest.rglob("*.bak")) and not list(dest.rglob("__pycache__"))
    assert not (dest / "examples").exists()
    for folder in ("libs", "."):
        assert (dest / folder / "MaaAgentBinary/maatouch/universal/maatouch").read_bytes() == b"adb"
    pi = json.loads((dest / "interface.json").read_text(encoding="utf-8"))
    assert pi["icon"] == "./MAAXXL.png" and (dest / pi["icon"]).read_bytes() == (install.ROOT / "assets/MAAXXL.png").read_bytes()
    assert pi["version"] == "v1.2.3" and "--locked" in pi["agent"]["child_args"]
    assert json.loads((dest / "maafw-version.json").read_text())["framework"] == release.tag
    with pytest.raises(FileExistsError):
        install.build("v1.2.3", "win", "x86_64", inputs, dest, tmp_path, frontend)


def test_development_dependency_is_unpinned_but_run_uses_the_build_snapshot():
    project = fw.tomllib.loads((fw.ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert [d for d in project["project"]["dependencies"] if d.lower().startswith("maafw")] == ["maafw"]
    assert fw.locked_version() == Version(fw.check_runtime())


@pytest.mark.parametrize("platform,arch,wheel,emulate", [
    ("win", "aarch64", "win_amd64", True),
    ("win", "aarch64", "win_arm64", False),
    ("win", "x86_64", "win_amd64", False),
    ("linux", "aarch64", "manylinux2014_aarch64", False),
])
def test_windows_arm_python_follows_opencv_wheel_availability(tmp_path, platform, arch, wheel, emulate):
    data = f'[[package]]\nname = "opencv-python"\nwheels = [{{ url = "https://example.org/opencv-{wheel}.whl" }}]\n'
    path = tmp_path / "uv.lock"
    path.write_text(data, encoding="utf-8")
    command = install.agent_command(platform, arch, path)
    assert command[-2:] == ["python", "agent/main.py"]
    assert ("--python" in command) is emulate
    assert ("cpython-3.12-windows-x86_64-none" in command) is emulate


@pytest.mark.parametrize("code,blocked,attempts", [
    (5, 1, 2), (32, 2, 3), (33, 4, 5), (5, 20, 5), (None, 1, 1),
])
def test_only_transient_windows_rename_errors_are_retried(tmp_path, monkeypatch, code, blocked, attempts):
    stage, dest = tmp_path / "staging", tmp_path / "install"
    stage.mkdir()
    (stage / "marker").write_bytes(b"ready")
    waits, calls = [], []
    rename = Path.rename

    def busy(path, target):
        calls.append((path, target))
        if len(calls) <= blocked:
            failure = PermissionError("in use")
            if code is not None:
                failure.winerror = code
            raise failure
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", busy)
    monkeypatch.setattr(install.time, "sleep", waits.append)
    if blocked >= attempts:
        with pytest.raises(PermissionError):
            install.publish_folder(stage, dest)
        assert stage.exists() and not dest.exists()
    else:
        install.publish_folder(stage, dest)
        assert (dest / "marker").read_bytes() == b"ready"
    assert calls == [(stage, dest)] * attempts
    assert len(waits) == attempts - 1


def test_new_output_appearing_during_retry_is_never_overwritten(tmp_path, monkeypatch):
    source, target = tmp_path / "source", tmp_path / "target"
    source.mkdir()

    def busy(path, output):
        assert not output.exists()
        failure = PermissionError("in use")
        failure.winerror = 32
        raise failure

    monkeypatch.setattr(Path, "rename", busy)
    monkeypatch.setattr(install.time, "sleep", lambda _: target.mkdir())
    with pytest.raises(FileExistsError):
        install.publish_folder(source, target)
    assert source.exists() and target.exists()

"""便携版的三种只读诊断计划。仅检查计划和结束条件，不打开设备。"""

import json
import subprocess
import sys

import jsonc
import pytest

from tests import ROOT
from tools.check_packaged_activity import CLAIMS, ENTRIES, check_plan, confirmed, pi_environment, save_frame


@pytest.fixture
def manifest():
    return jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf8"))


def test_packaged_probe_needs_no_project_imports_or_developer_packages(tmp_path, manifest):
    """便携版以 -IB 启动，既没有开发工具目录，也没有 jsonc。"""
    script = ROOT / "tools/check_packaged_activity.py"
    source = """import json, runpy, sys
probe = runpy.run_path(sys.argv[1])
pi = json.load(sys.stdin)
print(json.dumps({mode: probe["check_plan"](pi, mode) for mode in probe["ENTRIES"]}))
"""
    result = subprocess.run(
        [sys.executable, "-IB", "-S", "-X", "utf8", "-c", source, str(script)],
        cwd=tmp_path, input=json.dumps(manifest), text=True, encoding="utf8",
        capture_output=True, timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {mode: check_plan(manifest, mode) for mode in ENTRIES}


def test_quick_audit_checks_in_game_every_time(manifest):
    check, second = check_plan(manifest, "quick")
    assert check == second and check_plan(manifest, "repeat") == [second]
    prefix = ["CheckHomepage_Gacha", "TaskStartHome", "AtHomepage_Template"]
    price = [*prefix, "IntoGacha", "GachaInspect", "GachaTicketOnly", "AtHomepage_Template"]
    assert check == {node: {"enabled": False} for node in CLAIMS}
    assert confirmed("quick", price)
    for unexpected in ("OnceIdentify", "ClickFreeGacha", "GachaDrawConfirmed", "CloseGachaResult"):
        assert not confirmed("quick", [*prefix, unexpected, *price[3:]])
    for index in (0, 3, 4, 5, 6):
        assert not confirmed("quick", price[:index] + price[index+1:])
    next(t for t in manifest["task"] if t["entry"] == ENTRIES["quick"])["option"] = ["强制复查"]
    with pytest.raises(RuntimeError, match="额外选项"):
        check_plan(manifest, "quick")


def test_client_sends_localized_pi_objects(manifest):
    labels = set()
    assets = ROOT / "assets"
    for language in manifest["languages"]:
        env = pi_environment(assets, manifest, language)
        assert env["PI_CLIENT_LANGUAGE"] == language and env["PI_VERSION"] == manifest["version"]
        for key in ("resource", "controller"):
            raw = env["PI_" + key.upper()]
            actual = json.loads(raw)
            assert "\n" not in raw and not actual["label"].startswith("$")
            assert actual == {**manifest[key][0], "label": actual["label"]}
        labels.add(json.loads(env["PI_RESOURCE"])["label"])
    assert len(labels) > 1


def test_work_only_previews(manifest):
    preview, = check_plan(manifest, "work")
    assert preview["DispatchSubmit"] == preview["WorkDispatch"] == {"enabled": False}
    assert preview["WorkAutoInspect"]["next"] == ["CheckHomepage_Template"]
    work = ["WorkAuto", "TaskStartHome", "WorkAutoInspect", "AtHomepage_Template"]
    for blocked in ("WorkAutoClaim", "WorkAutoMatch", "WorkAutoConfirm"):
        assert preview[blocked] == {"enabled": False}
        assert not confirmed("work", [*work[:2], blocked, *work[2:]])
    assert confirmed("work", work)
    assert not confirmed("work", [*work[:2], "WorkDispatch", *work[3:]])
    assert not confirmed("work", [*work[:2], *work[3:]])
    assert not confirmed("work", work[:-1])
    assert not confirmed("work", [*work[:2], "DispatchSubmit", *work[2:]])


@pytest.mark.parametrize("mode", list(ENTRIES))
def test_audit_rejects_extra_pi_overrides_and_unsafe_defaults(manifest, mode):
    task, = [t for t in manifest["task"] if t["entry"] == ENTRIES[mode]]
    task["pipeline_override"] = {"DispatchSubmit": {"enabled": True}}
    with pytest.raises(RuntimeError):
        check_plan(manifest, mode)
    del task["pipeline_override"]
    if mode in ("quick", "repeat"):
        task["option"] = ["重新检查已记录项目"]
        with pytest.raises(RuntimeError, match="额外选项"):
            check_plan(manifest, mode)
        return
    option = manifest["option"][task["option"][-1]]
    case, = [c for c in option["cases"] if c["name"] == option["default_case"]]
    case["pipeline_override"]["DispatchSubmit"] = {"enabled": True}
    with pytest.raises(RuntimeError):
        check_plan(manifest, mode)


def test_preview_requires_the_single_official_resource(manifest):
    official, = manifest["resource"]
    for variant in ([], [{**official, "name": "stale"}], [official, official]):
        with pytest.raises(RuntimeError, match="唯一的官服"):
            check_plan({**manifest, "resource": variant}, "repeat")


def test_save_frame_preserves_bgr_in_unicode_folder(tmp_path):
    import numpy as np
    from utils.images import read_image

    file = tmp_path / "截图 一.png"
    frame = np.array([[[7, 31, 128], [0, 255, 10]]], dtype=np.uint8)
    save_frame(file, frame)
    np.testing.assert_array_equal(read_image(file), frame)

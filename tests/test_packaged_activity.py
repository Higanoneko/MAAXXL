"""便携版的三种只读诊断计划。仅检查计划和结束条件，不打开设备。"""

from pathlib import Path
import json
import subprocess
import sys

import jsonc
import pytest

from tools.check_packaged_activity import CLAIMS, ENTRIES, check_plan, confirmed, pi_environment


@pytest.fixture
def manifest():
    return jsonc.loads((Path(__file__).resolve().parents[1] / "assets/interface.json").read_text(encoding="utf8"))


def test_packaged_probe_needs_no_project_imports_or_developer_packages(tmp_path, manifest):
    """便携版以 -IB 启动，既没有开发工具目录，也没有 jsonc。"""
    script = Path(__file__).resolve().parents[1] / "tools/check_packaged_activity.py"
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
    for patch in (check, second):
        assert patch == {node: {"enabled": False} for node in CLAIMS}
        assert confirmed("quick", price, {}, patch)
        for unexpected in ("OnceIdentify", "ClickFreeGacha", "GachaDrawConfirmed", "CloseGachaResult"):
            assert not confirmed("quick", [*prefix, unexpected, *price[3:]], {}, patch)
        for index in (0, 3, 4, 5, 6):
            assert not confirmed("quick", price[:index] + price[index+1:], {}, patch)
    next(t for t in manifest["task"] if t["entry"] == ENTRIES["quick"])["option"] = ["强制复查"]
    with pytest.raises(RuntimeError, match="额外选项"):
        check_plan(manifest, "quick")


def test_client_sends_localized_pi_objects(manifest):
    labels = set()
    assets = Path(__file__).resolve().parents[1] / "assets"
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


def test_progress_checks_both_bars_and_work_only_previews(manifest):
    bars = {"Daily": {"current": 75}, "Weekly": {"current": 580}}
    trace = ["QuestAudit", "QuestAuditDailyActivity", "QuestAuditWeeklyActivity", "AtHomepage_Template"]
    read, = check_plan(manifest, "progress")
    assert confirmed("progress", trace, bars, read)
    assert not confirmed("progress", trace, {"Daily": bars["Daily"]}, read)
    assert not confirmed("progress", [trace[0], "QuestDailyClaim", *trace[1:]], bars, read)
    preview, = check_plan(manifest, "work")
    assert preview["DispatchSubmit"] == preview["WorkDispatch"] == {"enabled": False}
    assert preview["WorkAutoInspect"]["next"] == ["CheckHomepage_Template"]
    work = ["WorkAuto", "TaskStartHome", "WorkAutoInspect", "AtHomepage_Template"]
    for blocked in ("WorkAutoClaim", "WorkAutoMatch", "WorkAutoConfirm"):
        assert preview[blocked] == {"enabled": False}
        assert not confirmed("work", [*work[:2], blocked, *work[2:]], {}, preview)
    assert confirmed("work", work, {}, preview)
    assert not confirmed("work", [*work[:2], "WorkDispatch", *work[3:]], {}, preview)
    assert not confirmed("work", [*work[:2], *work[3:]], {}, preview)
    assert not confirmed("work", work[:-1], {}, preview)
    assert not confirmed("work", [*work[:2], "DispatchSubmit", *work[2:]], {}, preview)


@pytest.mark.parametrize("mode", list(ENTRIES))
def test_audit_rejects_extra_pi_overrides_and_unsafe_defaults(manifest, mode):
    if mode == "progress":
        manifest["task"].append({"entry":"QuestAudit"})
        with pytest.raises(RuntimeError):
            check_plan(manifest, mode)
        return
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

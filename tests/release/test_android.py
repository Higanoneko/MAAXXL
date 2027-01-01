"""手机端的实际 PI、队尾动作和拒收错误包的边界。无须联网或连接设备。"""

import json
import subprocess
from copy import deepcopy
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import jsonc
import pytest

from tests import ROOT
from tools.android import CERT_SHA256, PACKAGE, VARIANTS, abis, apk_name
from tools.android.project import AGENT, END, mobile_interface, mobile_texts
from tools.android.verify import android_tools, check_display_presets, elf


def test_android_uses_only_the_terminal_native_stop_app():
    pi = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf8"))
    original = deepcopy(pi)
    mobile = mobile_interface(pi)
    assert mobile["github"] == "https://github.com/Higanoneko/MAAXXL" and not mobile.get("mirrorchyan_rid")
    assert original == pi and mobile["agent"] == AGENT and "uv" not in str(AGENT)
    assert [t["name"] for t in mobile["task"]] == [t["name"] for t in pi["task"]]
    end, = (t for t in mobile["task"] if t["entry"] == END)
    assert end["default_check"] is False and "option" not in end
    assert not set(mobile["option"]) & {"关闭模拟器", "关闭游戏", "关闭MAAXXL"}
    assert set(pi["option"]) - set(mobile["option"]) == {"关闭模拟器", "关闭游戏", "关闭MAAXXL"}
    for task in mobile["task"]:
        assert set(task.get("option", [])) <= mobile["option"].keys()
    for preset in mobile["preset"]:
        for step in preset["task"]:
            if step["name"] == end["name"]:
                assert step == {"name": end["name"]} and step == preset["task"][-1]
    startup = jsonc.loads((ROOT / "assets/resource/base/pipeline/startup.json").read_text(encoding="utf8"))
    assert startup["Startup"]["action"] == {"type": "StartApp", "param": {"package": "com.nightfun.xxlwoofia"}}
    pipeline = jsonc.loads((ROOT / "assets/resource/base/pipeline/finish.json").read_text(encoding="utf8"))
    node = {**pipeline[END], **end["pipeline_override"][END]}
    assert node["action"] == {"type": "StopApp", "param": {"package": "com.nightfun.xxlwoofia"}}
    assert node["next"] == node["on_error"] == [] and node["max_hit"] == 1
    assert [t for t in mobile["task"] if t != end] == [t for t in pi["task"] if t["entry"] != "EndSession"]


@pytest.mark.parametrize("lang", ["zh_cn", "zh_tw", "ja_jp", "en_us", "ko_kr"])
def test_mobile_labels_keep_cost_and_author_and_omit_emulator(lang):
    source = json.loads((ROOT / f"assets/i18n/{lang}.json").read_text(encoding="utf8"))
    mobile = mobile_texts(lang, source)
    assert mobile["app.contact"] == source["app.contact"]
    assert mobile["task.Startup.label"] in mobile["app.welcome"]
    for key in ("app.welcome", "preset.daily.description", "preset.lite.description"):
        assert mobile[key] != source[key] and mobile[key][:36] == source[key][:36]
    assert "option.closeEmulator.label" not in mobile
    assert "option.closeClient.label" not in mobile


def test_android_asset_names_and_abis():
    assert {apk_name("v1.0.0", v) for v in VARIANTS} == {
        f"MAAXXL-android-{v}-v1.0.0.apk" for v in ("arm64-v8a", "x86_64", "universal")}
    assert len(abis("universal")) == 2 and abis("x86_64") == ("x86_64",)
    with pytest.raises(ValueError):
        apk_name("../v1.0.0", "universal")
    with pytest.raises(ValueError):
        abis("arm")
    binary = b"\x7fELF\x02\x01" + bytes(12) + bytes([62, 0])
    elf(binary, "x86_64", "cv2.so")
    with pytest.raises(ValueError):
        elf(binary, "arm64-v8a", "cv2.so")


def test_android_screen_presets_must_be_compiled_into_the_host():
    portrait = b"\x131080P|1080|1920|360\0"
    with ZipFile(BytesIO(), "w") as apk:
        apk.writestr("classes.dex", b"\x11720P|720|1280|240\0")
        apk.writestr("classes2.dex", b"\x131080P|1920|1080|360\0")
        apk.writestr("assets/project.dex", portrait)
        with pytest.raises(ValueError, match="竖屏预设"):
            check_display_presets(apk)
        apk.writestr("classes3.dex", portrait)
        check_display_presets(apk)


def test_apk_gate_checks_signer_manifest_and_abi(monkeypatch):
    info = (f"package: name='{PACKAGE}' versionCode='34' versionName='1.0.0'\n"
            "sdkVersion:'29'\napplication-label:'MAAXXL'\n"
            "launchable-activity: name='com.aliothmoon.maafw.MainActivity'\nnative-code: 'arm64-v8a'\n")
    valid = f"Verified using v2 scheme (APK Signature Scheme v2): true\nSigner #1 certificate SHA-256 digest: {CERT_SHA256}"
    responses = [info.encode(), valid]
    monkeypatch.setattr(subprocess, "check_output", lambda cmd, **kw: responses[0 if cmd[1] == "dump" else 1])

    def inspect():
        return android_tools(Path("app.apk"), "arm64-v8a", "v1.0.0", Path("sdk"), True)

    assert inspect() == "34"
    responses[1] = valid.replace(CERT_SHA256, "a" * 64)
    with pytest.raises(ValueError, match="证书"):
        inspect()
    responses[1] = valid
    for bad in (info.replace("arm64-v8a", "x86_64"), info.replace(PACKAGE, "x.test"),
                info.replace("1.0.0", "0.9.0"), info.replace("29", "28"),
                info.replace("MainActivity", "OtherActivity"), info + "application-debuggable"):
        responses[0] = bad.encode()
        with pytest.raises(ValueError):
            inspect()

"""核对交付给用户的离线手册和通用包中的使用说明。"""

import base64
from copy import deepcopy
import json
import re
import shutil

import jsonc
import pytest

from tools import package_guide as guide
from tools.check_interface_i18n import ASSETS, LANGUAGE_FILES, validate

PI = jsonc.loads((ASSETS / "interface.json").read_text(encoding="utf-8"))
LABELS = validate()


def test_guide_contains_only_display_data_and_preserves_groups_and_defaults():
    pi = deepcopy(PI)
    pi["agent"]["child_args"] = ["PRIVATE_ARG"]
    pi["preset"][0]["task"][0]["option"] = {"override": "PRIVATE_SELECTION"}
    data = guide.guide_data(pi, LABELS)
    assert set(data) == {"groups", "options", "languages"}
    assert data["languages"].keys() == LANGUAGE_FILES.keys()
    assert len(data["groups"]) == len(pi["group"])
    assert len(data["options"]) == len(pi["option"])
    tasks = {}
    for group, source in zip(data["groups"], pi["group"], strict=True):
        assert group["label"] == source["label"][1:]
        assert [t["entry"] for t in group["tasks"]] == [
            t["entry"] for t in pi["task"] if t["group"] == [source["name"]]
        ]
        for task in group["tasks"]:
            assert set(task) == {"entry", "label", "description", "defaults"}
            tasks[task["entry"]] = task["defaults"]
    assert tasks["WorkAuto"] == {"option.quickSend.label": ["case.no"], "option.dispatchLimit.label": ["case.jobs.5"]}
    assert tasks["StoryFarm"]["option.storySelect.label"] == ["case.storyAuto"]
    assert tasks["CheckHomepage_Daily_Event_Battle"]["option.farm.label"] == ["case.staminaOnly"]
    assert tasks["SweepFarmSelected"]["option.farm.label"] == ["case.staminaOnly"]
    assert [i["default"] for i in data["options"]["option.storyID.label"]["fields"]] == ["1", "3"]
    assert len(data["options"]["option.goldList.label"]["icons"]) == len(pi["option"]["金币商品"]["cases"])
    assert tasks["DailyMarket"]["option.discountBuy.label"] == ["case.yes"]
    assert data["options"]["option.goldList.label"]["multi"]
    assert len(tasks["DailyMarket"]["option.goldList.label"]) == len(pi["option"]["金币商品"]["default_case"])
    shown = {key for defaults in tasks.values() for key in defaults}
    nested = {child for opt in data["options"].values() for kids in opt["children"].values() for child in kids}
    assert set(data["options"]) == shown | nested
    for lang, words in data["languages"].items():
        assert {k: LABELS[lang][k] for k in words} == words
        assert all(not k.startswith("preset.") for k in words)
    assert not any(term in json.dumps(data) for term in ("PRIVATE_", "pipeline_override", "child_args"))


def test_run_limits_cannot_shadow_each_other():
    pi = deepcopy(PI)
    pi["option"]["刷取限制"]["label"] = pi["option"]["素材刷取限制"]["label"]
    with pytest.raises(ValueError, match="选项翻译键重复.*刷取限制.*素材刷取限制"):
        validate(pi=pi)


def test_guide_json_cannot_close_script_or_load_external_resources(tmp_path):
    # 正式手册同时验证固定运行提示。随翻译一起提供引用这些提示的流水线。
    for folder in ("i18n", "resource/base/pipeline"):
        shutil.copytree(ASSETS / folder, tmp_path / folder)
    icons = "resource/base/image/market/items"
    shutil.copytree(ASSETS / icons, tmp_path / icons)
    zh = tmp_path / LANGUAGE_FILES["zh_cn"]
    words = json.loads(zh.read_text(encoding="utf-8"))
    text = '</script><img src="https://invalid.example/"><script>'
    words["task.WorkAuto.description"] = text
    zh.write_text(json.dumps(words), encoding="utf-8")
    shutil.copyfile(ASSETS / "MAAXXL.png", tmp_path / "MAAXXL.png")
    guide.write_guide(tmp_path, PI)
    html = (tmp_path / guide.GUIDE).read_text(encoding="utf-8")
    assert text not in html and guide.MARKER not in html and "@@MAAXXL_ICON@@" not in html
    assert "data:image/png;base64," in html and "img-src data:" in html
    assert "default-src 'none'" in html and "innerHTML" not in html
    sources = re.findall(r'<(?:link|iframe|img|script)\b[^>]*(?:src|href)=([^ >]+)', html, re.I)
    encoded = base64.b64encode((ASSETS / "MAAXXL.png").read_bytes()).decode("ascii")
    assert sources == [f'"data:image/png;base64,{encoded}"']
    raw = re.search(r'<script id="catalog" type="application/json">(.*?)</script>', html, re.S)
    assert json.loads(raw[1])["languages"]["zh_cn"]["task.WorkAuto.description"] == text


@pytest.mark.parametrize("kind,launch", [
    ("win", "MFAAvalonia.exe"), ("macos", "./MFAAvalonia"), ("linux", "./MFAAvalonia"), ("android", "宿主")
])
def test_packaged_instructions_link_to_included_files(tmp_path, kind, launch):
    if kind != "android":
        (tmp_path / launch).touch()
    guide.write_install_readme(tmp_path, kind, "v0.1.0")
    text = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "v0.1.0" in text and launch in text and "DevDocs" not in text
    assert ("MFAAvalonia" in text) is (kind != "android")
    links = re.findall(r"\]\((?!https://)(.*?)\)", text)
    assert set(links) == {guide.GUIDE, "interface.json", "LICENSE"}


def test_desktop_without_bundled_client_reports_the_external_requirement(tmp_path):
    guide.write_install_readme(tmp_path, "win", "v0.1.0")
    text = (tmp_path / "README.md").read_text(encoding="utf-8")
    assert "MFAAvalonia.exe" not in text and "PI V2" in text

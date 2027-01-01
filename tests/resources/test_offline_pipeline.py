"""只加载资源，不启动 Agent 和设备。"""

import json

import pytest

from tests import ROOT


def test_offline_nodes_are_isolated_from_real_entries(tmp_path):
    """干净检出也须能加载所有离线节点，且它们不能替换正式流程。"""
    from tools.probe_pipeline import DEFAULT_RESOURCE, attach_readouts, load_bundle
    from tools.pipeline_nodes import read_json
    from tests.native_agent import add_battle_replays

    resource = load_bundle(DEFAULT_RESOURCE)
    original = set(resource.node_list)
    assert {"QuestRewards", "BattleTrialClimb", "WorkAuto", "DailyMarket"} <= original
    assert not {"QuestAudit", "Tutorial.Start", "DirectHit", "CheckIfIsLoading"} & original
    add_battle_replays(resource)
    extra = ROOT / "tools/measure"
    for file in sorted((extra / "data").glob("*.json")) + [extra / "progress/ocr.json"]:
        attach_readouts(resource, file)
        assert read_json(file).keys() <= set(resource.node_list)
    assert {"BattleSingle", "BattleTrial", "BattleInspectResult", "WorkAutoRunning",
            "QuestActivityValue", "SweepOne", "HomeMailNotice_Template"} <= set(resource.node_list) - original

    source = tmp_path / "invalid.json"
    for name, fields in (("WorkAuto", {}), ("Probe", {"next": ["WorkAuto"]}),
                         ("Probe", {"action": {"type": "Click"}})):
        node = {"recognition": {"type": "OCR", "param": {}}, **fields}
        source.write_text(json.dumps({name: node}), encoding="utf-8")
        with pytest.raises(ValueError):
            attach_readouts(resource, source)
    assert "Probe" not in resource.node_list

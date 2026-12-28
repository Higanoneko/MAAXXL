"""FeatureMatch 量取工具的无设备回归。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from market.infra.layout import CellRect


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tools" / "probe_market_featurematch.py"
SPEC = importlib.util.spec_from_file_location("probe_market_featurematch", SOURCE)
assert SPEC is not None and SPEC.loader is not None
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


def test_user_provided_name_table_is_read_with_its_utf8_bom():
    labels = probe.names_by_filename()
    assert labels["energy_drink"] == "能量饮料"
    assert len(labels) == 32


def test_feature_box_is_assigned_only_when_its_centre_is_in_a_cell():
    cells = (
        CellRect(0, 100, 100, 100, 0, 0),
        CellRect(100, 100, 100, 100, 0, 1),
    )
    assert probe.cell_at(cells, (10, 120, 60, 60)) == 1
    assert probe.cell_at(cells, (110, 120, 60, 60)) == 2
    assert probe.cell_at(cells, (10, 10, 60, 60)) is None


def test_known_featurematch_baseline_covers_the_quantity_overlay():
    assert len(probe.EXPECTED_BY_SCREEN["market-grid-14items-checked.png"]) == 14


def test_feature_probe_keeps_the_mask_directory_and_switch_explicit():
    # ``main`` owns the actual parser; this assertion locks the API strings the documented command needs.
    source = SOURCE.read_text(encoding="utf-8")
    assert 'default="market/items"' in source
    assert '"--green-mask"' in source

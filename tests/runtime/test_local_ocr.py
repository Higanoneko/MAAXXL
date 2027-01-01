"""单行、多候选、坐标还原和裁图边界。"""
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from market.ocr import read_tokens
from utils.recognition import local_ocr, matcher, node_text, single_text, text_reader


@pytest.mark.parametrize("box", [(-1, 2, 3, 4), (0, 2, 100, 10), (0, 0, 0, 8), (1.5, 2, 1, 2), (1, 2), None])
def test_incomplete_or_out_of_bounds_areas_never_enter_ocr(box):
    ctx = Mock()
    assert local_ocr(ctx, np.zeros((80, 80, 3), np.uint8), box, threshold=.8) is None
    ctx.run_recognition_direct.assert_not_called()


def test_models_thresholds_and_token_coordinates_survive_cropping():
    image = np.arange(40 * 50 * 3, dtype=np.uint8).reshape(40, 50, 3)
    ctx = Mock()
    rows = [SimpleNamespace(text="7", box=[4, 1, 5, 6])]
    ctx.run_recognition_direct.return_value = SimpleNamespace(hit=True, filtered_results=rows)
    roi = (9, 8, 18, 11)
    read = text_reader(ctx, image, .91)
    assert read(roi, "ko_kr", .82) == "7"
    kind, spec, crop = ctx.run_recognition_direct.call_args.args
    assert kind == "OCR" and spec.only_rec and spec.model == "ko_kr"
    assert spec.roi == (0, 0, 18, 11) and spec.threshold == .82
    assert np.array_equal(crop, image[8:19, 9:27])
    rows.append(SimpleNamespace(text="13", box=[10, 1, 5, 6]))
    assert not read(roi) and ctx.run_recognition_direct.call_args.args[1].threshold == .91
    tokens = read_tokens(ctx, image, roi, [".+"], .7)
    assert [t.box for t in tokens] == [(13, 9, 5, 6), (19, 9, 5, 6)]
    assert not ctx.run_recognition_direct.call_args.args[1].only_rec


def test_named_single_line_crop_keeps_original_node_and_never_expands_scope():
    image = np.arange(60 * 80 * 3, dtype=np.uint8).reshape(60, 80, 3)
    ctx = Mock()
    params = dict(roi=[8, 12, 60, 20], only_rec=True, expected=["^[0-9]+$"], threshold=.9)
    ctx.get_node_data.return_value = {"recognition": {"type": "OCR", "param": params}}
    ctx.run_recognition.return_value = SimpleNamespace(hit=True, filtered_results=[SimpleNamespace(text=" 13 ")])
    assert node_text(ctx, image, "Cost") == "13"
    assert np.array_equal(ctx.run_recognition.call_args.args[1], image[12:32, 8:68])
    assert node_text(ctx, image, "Cost", locate=lambda frame, area: (40, 12, 16, 20)) == "13"
    name, crop, patch = ctx.run_recognition.call_args.args
    assert name == "Cost" and np.array_equal(crop, image[12:32, 40:56])
    assert patch == {"Cost": {"recognition": {"param": {"roi": [0, 0, 16, 20]}}}}
    assert params["roi"] == [8, 12, 60, 20]
    for invalid in (None, (7, 12, 8, 8), (40, 12, 32, 20), (40, 10, 16, 20)):
        assert not node_text(ctx, image, "Cost", locate=lambda *_, box=invalid: box)
    for override in (dict(roi_offset=[1, 0, 0, 0]), dict(only_rec=False), dict(roi="Previous")):
        ctx.get_node_data.return_value = {"recognition": {"type": "OCR", "param": {**params, **override}}}
        assert not node_text(ctx, image, "Cost")
    assert ctx.run_recognition.call_count == 2


def test_matcher_binds_one_frame_and_drops_ambiguous_text():
    candidates = [SimpleNamespace(text=" 01 ")]
    records = {"n": SimpleNamespace(hit=False, filtered_results=candidates),
               "m": SimpleNamespace(hit=True, filtered_results=candidates * 2),
               "y": SimpleNamespace(hit=True, filtered_results=candidates)}
    frame = object()

    def run(name, image):
        assert image is frame
        return records.get(name)

    read = matcher(SimpleNamespace(run_recognition=run), frame)
    assert read("n") is read("absent") is None
    assert single_text(read("m")) == single_text(read("n")) == single_text(records["n"]) == ""
    assert single_text(read("y")) == " 01 "

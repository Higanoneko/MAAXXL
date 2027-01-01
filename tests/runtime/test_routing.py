"""分流必须同时保留当前流程的优先检查和原始可选动作。"""

from types import SimpleNamespace

import pytest

from tools.paths import ROOT
from tools.pipeline_nodes import load_pipeline
from utils.routing import selected_next, select_route


def test_declared_routes_and_guards_match_the_pipeline():
    nodes = load_pipeline(ROOT / "assets/resource/base/pipeline")
    guards = {}
    for name, node in nodes.items():
        spec = node.get("attach", {})
        if "routes" not in spec:
            continue
        guard = spec.get("guard")
        if guard:
            guards[name] = guard
        assert node["next"] == ([guard] if guard else []) + spec["routes"], name
        for target in spec["routes"]:
            assert selected_next(spec, target) == ([guard, target] if guard else [target])
    assert guards == {
        "DispatchScan": "WorkRefreshGem", "BatchSelect": "GemDialog", "BatchAdjust": "GemDialog",
        "MarketRefreshReview": "MarketRefreshGem",
    }


@pytest.mark.parametrize("bad", [
    {}, {"routes": "MarketRefreshCommit"}, {"routes": ["MarketRefreshCancel"]},
    {"routes": ["MarketRefreshCommit"], "guard": ""},
    {"routes": ["MarketRefreshCommit"], "guard": "MarketRefreshCommit"},
])
def test_invalid_routes_are_rejected_before_override(bad):
    context = SimpleNamespace(get_node_data=lambda _: {"attach": bad},
                              override_next=lambda *_: pytest.fail("不得覆盖分支"))
    with pytest.raises(ValueError):
        select_route(context, "MarketRefreshReview", "MarketRefreshCommit")


def test_repeated_overrides_preserve_the_original_ticket_guard():
    node = {"attach": {"guard": "MarketRefreshGem", "routes": ["MarketRefreshCancel", "MarketRefreshCommit"]}}

    def change(_, choices):
        node["next"] = choices
        return True

    context = SimpleNamespace(get_node_data=lambda _: node, override_next=change)
    for target in ("MarketRefreshCancel", "MarketRefreshCommit", "MarketRefreshCancel"):
        assert select_route(context, "MarketRefreshReview", target)
        assert node["next"] == ["MarketRefreshGem", target]

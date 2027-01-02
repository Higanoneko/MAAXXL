"""在测试进程内注册 Custom，或通过独立 AgentServer 注册到相同的 Resource。"""

from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def add_battle_replays(resource):
    """旧单场、结算和试炼预览仅在内存控制器上复用，不能覆盖正式节点。"""
    from tools.pipeline_nodes import load_pipeline

    folder = ROOT / "tests/fixtures/battle"
    extra = load_pipeline(folder / "pipeline")
    assert extra.keys().isdisjoint(resource.node_list)
    assert resource.post_bundle(folder).wait().succeeded
    assert extra.keys() <= set(resource.node_list)


def inputs_after_waits(nodes, expected):
    """逐项核准只读等待后，调用方仍对所有其余动作执行原来的严格检查。"""
    from tools.replay.guards import reviewed_waits

    actions = {k: v for k, v in nodes.items() if "action" in v}
    allowed = reviewed_waits()
    for key in expected:
        node = actions.pop(key)
        assert node["action"] == allowed[key]
        assert not node.get("post_wait_freezes") and not node.get("pre_wait_freezes")
    return actions


def static_wait_overrides(nodes, *, keep=()):
    """静态回放只压缩等待参数，保留原节点配置，指定的变帧检查仍按实时时钟执行。"""
    overrides = {"AtHomepage_Template": {"post_wait_freezes": 0}}
    for key, node in nodes.items():
        action = node.get("action", {})
        params = action.get("param", {})
        if key in keep or params.get("custom_action") != "Flow.WaitStable":
            continue
        spec = dict(params["custom_action_param"], time=50, rate_limit=15, timeout=800)
        overrides[key] = {"action": {**action, "param": {**params, "custom_action_param": spec}}}
    return overrides


def shorten_static_waits(resource, *, register=False):
    """一次输入推进一张的静态录屏只压缩时钟。变帧回放使用原始配置。"""
    from tools.pipeline_nodes import load_pipeline

    if register:
        if str(ROOT / "agent") not in sys.path:
            sys.path.insert(0, str(ROOT / "agent"))
        from custom.action.stable import WaitStable
        from custom.reco import RECOGNITIONS
        assert resource.register_custom_action(WaitStable.name, WaitStable())
        # TaskStartHome 会先检查两个交接入口。静态回放没有前项，仍需经过实际识别器判定。
        for name in ("Flow.DialogCancel", "Flow.QueueHome", "Flow.QueuePage"):
            assert resource.register_custom_recognition(name, RECOGNITIONS[name])
    nodes = load_pipeline(ROOT / "assets/resource/base/pipeline")
    assert resource.override_pipeline(static_wait_overrides(nodes))


def keep_sweep_timeouts(overrides):
    """缺读时须跑完至多三轮整屏核价，使用正式节点时限，避免短时钟截断取消分支。"""
    from battle.sweep import INSPECTORS

    reviews = {key.removesuffix("Inspect") + "Review" for key in INSPECTORS}
    for key in INSPECTORS | reviews | {"BatchMax", "BatchSlide"}:
        if key in overrides:
            overrides[key].pop("timeout", None)


def bind_static_inspections(resource, frames, nodes):
    from tools.measure.startup import bind
    from tools.replay.guards import reviewed_waits

    for key, action in reviewed_waits().items():
        if key in nodes:
            assert nodes[key]["action"] == action
    shorten_static_waits(resource, register=True)
    return bind(resource, frames)


@contextmanager
def registered(resource, server, action="Flow.Recover", *, agent_root=ROOT, events=None):
    from device import register_agent_customs
    from maa.agent_client import AgentClient

    if not server:
        assert action in register_agent_customs(resource)
        if events:
            from custom.lifecycle import register_lifecycle
            register_lifecycle(events.tasker.add_sink, events.tasker.add_context_sink, events.player.add_sink)
        yield
        return
    # 走与桌面端相同的 Agent IPC，不启动真实客户端。
    client = AgentClient()
    assert client.bind(resource) and client.set_timeout(15000)
    if events:
        assert client.register_sink(resource, events.player, events.tasker)
    process = subprocess.Popen(
        [sys.executable, "-X", "utf8", str(agent_root / "agent/main.py"), client.identifier],
        cwd=agent_root / "assets", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        assert client.connect() and action in client.custom_action_list
        yield
    finally:
        client.disconnect()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise

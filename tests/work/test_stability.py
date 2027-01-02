"""商务护照须连续稳定。超时时不把最后两帧偶然一致当成正确额度。"""

import json
import subprocess
import sys
from time import monotonic

import pytest
from tests import ROOT

sys.path.insert(0, str(ROOT / "agent"))

from custom.action.stable import WaitStable, freeze_spec

PAGE = json.loads((ROOT / "assets/resource/base/pipeline/daily/work_quota.json").read_text("utf8"))["WorkQuotaPage"]
SPEC = PAGE["action"]["param"]["custom_action_param"]


@pytest.mark.parametrize("patch", [{"target": True}, {"target": [1, 1, 0, 30]}, {"target": [670, 62, 62, 62]},
                                   {"method": 1}, {"time": 0}, {"threshold": 0}, {"timeout": -1},
                                   {"time": 500, "rate_limit": 500}, {"time": 3000, "timeout": 3000}])
def test_wait_checks_only_bounded_local_regions(patch):
    with pytest.raises(ValueError):
        freeze_spec({**SPEC, **patch})


@pytest.mark.parametrize("samples, stopping", [([True], False), ([False, True], False),
                                              ([False, False], False), ([False], True)])
def test_failure_is_a_real_branch(samples, stopping):
    from types import SimpleNamespace

    calls = []
    def wait(*, wait_freezes_param):
        calls.append(wait_freezes_param)
        return samples[len(calls) - 1]

    args = SimpleNamespace(custom_action_param=json.dumps(SPEC), node_name="WorkQuotaPage",
                           task_detail=SimpleNamespace(task_id=121))
    context = SimpleNamespace(wait_freezes=wait, tasker=SimpleNamespace(stopping=stopping))
    assert WaitStable().run(context, args) == samples[-1]
    assert calls == [freeze_spec(SPEC)] * len(samples)


@pytest.mark.evidence
@pytest.mark.parametrize("mode", ["local", "server"])
def test_intermittent_status_in_native_wait(mode):
    run = subprocess.run([sys.executable, "-X", "utf8", "-m", __name__, mode],
                         cwd=ROOT, capture_output=True, timeout=75, encoding="utf8", errors="replace")
    assert run.returncode == 0, run.stdout[-1100:] + run.stderr[-1200:]
    assert "WorkQuotaUnclear" in run.stdout and "WorkQuotaBack" in run.stdout


def replay(server):
    sys.path.insert(0, str(ROOT / "tools"))
    from device import DEFAULT_RESOURCE, load_bundle
    from tools.measure.startup import LoginSlides, bind
    from tools.measure.work_quota import ACTIVE, INACTIVE
    from tools.probe_pipeline import read_frame
    from tests.native_agent import registered

    images = [read_frame(path) for path in (INACTIVE, ACTIVE)]
    samples = []
    def unstable(self):
        now = monotonic()
        elapsed = now - samples[0] if samples else 0
        samples.append(now)
        # 每 650 毫秒轮换，连续两帧可以相同，但永远无法稳定 2.5 秒。
        index = int(elapsed / 0.65) % 2 if changing else 0
        return images[index]

    LoginSlides.screencap = unstable
    bundle = load_bundle(DEFAULT_RESOURCE)
    with registered(bundle, server, action="Flow.WaitStable"):
        controller, tasker = bind(bundle, [images[0]])
        for changing in (True, False):
            samples.clear()
            controller.inputs.clear()
            # 两个出口仅截断返回后的流程，不改稳态参数和应识别的页面。
            patch = {key: {"next": []} for key in ("WorkQuotaBack", "WorkQuotaUnclear", "WorkQuotaRecover")}
            job = tasker.post_task("WorkQuotaPage", patch).wait()
            names = [step.name for step in job.get().nodes if step.name]
            elapsed = samples[-1] - samples[0]
            print(json.dumps(dict(binding="server" if server else "local", changing=changing,
                                  seconds=round(elapsed, 3), frames=len(samples), nodes=names)))
            assert job.succeeded and names == ["WorkQuotaPage", "WorkQuotaUnclear" if changing else "WorkQuotaBack"]
            assert elapsed >= (SPEC["timeout"] if changing else SPEC["time"]) / 1000
            click, = controller.inputs
            assert click[0] == "click" and abs(click[1]-33) <= 3 and abs(click[2]-1212) <= 3


if __name__ == "__main__":
    replay("server" in sys.argv)

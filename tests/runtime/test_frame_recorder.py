"""MaaFW 真缓存淘汰回归。独立进程和内存控制器，不读设备。"""

from pathlib import Path
import subprocess
import sys
from tests import ROOT


def test_frames_are_exported_before_eviction(tmp_path):
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", __name__, str(tmp_path)],
                            cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr


def replay(directory):
    import numpy as np
    from PIL import Image

    sys.path.insert(0, str(ROOT / "tools"))
    from device import DEFAULT_RESOURCE, RecognitionFrames, Tasker, load_bundle
    from tools.measure.startup import bind

    Tasker.set_stdout_level(0)
    Tasker.set_log_dir(str(directory / "log"))
    # 缓存淘汰只依赖帧序号和命中事件，无需账号实拍。
    home = np.full((1280, 720, 3), 112, dtype=np.uint8)
    frames = [home.copy() for _ in range(7)]
    for index, frame in enumerate(frames):
        frame[0, 0, 0] = index
    resource = load_bundle(DEFAULT_RESOURCE)
    controller, tasker = bind(resource, frames)
    recorder = RecognitionFrames(directory)
    recorder.CACHE_COUNT = 2
    names = ["CheckHomepage_Template", *[f"Frame{i}" for i in range(1, len(frames))]]
    overrides = {name: {
        "recognition": {"type": "ColorMatch", "param": {
            "roi": [10, 10, 20, 20], "lower": [110] * 3, "upper": [115] * 3, "count": 300,
        }},
        "action": {"type": "Click", "param": {"target": [40, 40, 2, 2]}},
        "next": names[i + 1:i + 2], "timeout": 1000, "rate_limit": 10,
    } for i, name in enumerate(names)}
    with recorder.recording(tasker):
        job = tasker.post_task(names[0], overrides).wait()
        nodes = job.get().nodes
        assert job.succeeded and [n.name for n in nodes] == names
        assert not nodes[0].recognition.raw_image.size
        assert tasker.get_recognition_image_status(nodes[0].recognition.reco_id) == "evicted"
        saved = recorder.export(nodes)
        timing = recorder.times.report(nodes, recorder.waits, "succeeded")
        assert timing["interval_count"] == len(names), timing
        assert timing["last_completed"] == names[-1] and not timing["unfinished"], timing
    assert not recorder.warning and len(controller.inputs) == len(frames)
    assert saved == [f"{i:03}-{name}.png" for i, name in enumerate(names, 1)]
    assert not list(directory.glob(".record-*"))
    for frame, path in zip(frames, saved, strict=True):
        with Image.open(directory / path) as actual:
            assert np.array_equal(np.asarray(actual)[:, :, ::-1], frame)


if __name__ == "__main__":
    replay(Path(sys.argv[1]))

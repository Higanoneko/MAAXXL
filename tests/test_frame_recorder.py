"""MaaFW 真缓存淘汰回归。独立进程和内存控制器，不读设备。"""

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def test_frames_are_exported_before_eviction(tmp_path):
    result = subprocess.run([sys.executable, "-X", "utf8", "-m", "tests.test_frame_recorder", str(tmp_path)],
                            cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=60)
    assert result.returncode == 0, result.stdout + result.stderr


def replay(directory):
    import numpy as np
    from PIL import Image

    sys.path.insert(0, str(ROOT / "tools"))
    from device import DEFAULT_RESOURCE, RecognitionFrames, Tasker, load_bundle
    from tools.measure.startup import bind
    from probe_pipeline import read_frame

    Tasker.set_stdout_level(0)
    Tasker.set_log_dir(str(directory / "log"))
    home = read_frame(ROOT / "DevDocs/evidence/refresh-20261227/94-work-claim.png")
    frames = [home.copy() for _ in range(7)]
    for index, frame in enumerate(frames):
        frame[0, 0, 0] = index
    resource = load_bundle(DEFAULT_RESOURCE)
    controller, tasker = bind(resource, frames)
    recorder = RecognitionFrames(directory)
    recorder.CACHE_COUNT = 2
    names = ["CheckHomepage_Template", *[f"Frame{i}" for i in range(1, len(frames))]]
    overrides = {name: {
        "recognition": {"type": "And", "param": {"all_of": ["AtHomepage_Template"]}},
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
    assert not recorder.warning and len(controller.inputs) == len(frames)
    assert saved == [f"{i:03}-{name}.png" for i, name in enumerate(names, 1)]
    assert not list(directory.glob(".record-*"))
    for frame, path in zip(frames, saved, strict=True):
        with Image.open(directory / path) as actual:
            assert np.array_equal(np.asarray(actual)[:, :, ::-1], frame)


if __name__ == "__main__":
    replay(Path(sys.argv[1]))

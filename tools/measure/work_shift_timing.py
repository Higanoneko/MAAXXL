"""用同一批空队和候选实拍验收 12 项打工到首张回执。每个版本使用自身的帧顺序。"""

import argparse
import json
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace

import jsonc
from maa.define import LoggingLevelEnum
from maa.tasker import Tasker


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="含 agent、assets 与 tools 的原始项目快照")
    args = parser.parse_args()
    current = Path(__file__).resolve().parents[2]
    root = args.baseline.resolve() if args.baseline else current
    if not all((root / item).is_file() for item in (
            "tools/replay/work_shifts.py", "agent/main.py", "assets/interface.json")):
        parser.error("项目快照缺少打工回放、Agent 或任务配置")
    sys.path.insert(0, str(current))
    from tests.native_agent import registered

    # 独立进程加载各自的录制顺序、资源和 Agent，原图从同一目录读取。
    sys.path[:0] = [str(root), str(root / "tools"), str(root / "agent")]
    from tools import paths
    if paths.ROOT != root:
        parser.error("请直接运行 tools/measure/work_shift_timing.py，避免混用不同版本的回放")
    paths.EVIDENCE = current / "DevDocs/evidence"
    from tools.device import DEFAULT_RESOURCE, load_bundle
    from tools.measure.startup import LoginSlides
    from tools.replay.work_shifts import preview_inputs, replay_first_receipt
    from tools.replay_preset import resolve_option

    class Slides(LoginSlides):
        def swipe(self, x1, y1, x2, y2, duration):
            self.inputs.append(["swipe", x1, y1, x2, y2])
            self.frame = next(self.frames, self.frame)
            return True

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    pi = jsonc.loads((root / "assets/interface.json").read_text(encoding="utf8"))
    patches = []
    for key in ("派遣数量", "计算最优打工方案"):
        _, overrides = resolve_option(key, pi["option"][key], {}, [])
        patches.extend(overrides)
    resource = load_bundle(DEFAULT_RESOURCE)
    slides = Slides([next(preview_inputs(complete=True))])
    slides.set_screenshot_target_short_side(720)
    tasker = Tasker()
    assert slides.post_connection().wait().succeeded and tasker.bind(resource, slides)
    events = SimpleNamespace(player=slides, tasker=tasker)
    with registered(resource, True, events=events, agent_root=root):
        start = perf_counter()
        result = replay_first_receipt(tasker, slides, patches)
        elapsed = round((perf_counter() - start) * 1000)
    names = result["nodes"]
    survey = names[:names.index("DispatchPickOpen")]
    receipt = names[:names.index("DispatchSubmit") + 1]
    assert survey.count("DispatchOpenRow") == 12 and receipt.count("DispatchSubmit") == 1

    def moves(steps):
        return [s for s in steps if s in ("DispatchDown", "DispatchUp")]

    # 回执之后用来停止回放的下一项定位输入不计入第一笔。
    print(json.dumps(dict(nodes=names, inputs=slides.inputs[:-1], elapsed_ms=elapsed,
                          survey=moves(survey), through_submit=moves(receipt)), ensure_ascii=False))


if __name__ == "__main__":
    main()

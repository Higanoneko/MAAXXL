"""从桌面端 Agent 通知还原一次或多次任务的虹石检查。仅读取节点名和关联标识。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from tools.pipeline_timing import NodeTimes


def count(log: Path, process: str, tasks: set[int]):
    times = NodeTimes()
    decoder = json.JSONDecoder()
    with log.open(encoding="utf-8-sig", errors="replace") as lines:
        for line in lines:
            if f"[{process}]" not in line or "message=Node.Recognition" not in line:
                continue
            nested = "[message=Node.RecognitionNode.Starting]" in line
            if not nested and "[message=Node.Recognition.Starting]" not in line:
                continue
            _, _, data = line.partition("[details_json=")
            if not data:
                continue
            event, _ = decoder.raw_decode(data)
            detail = SimpleNamespace(**event)
            if nested:
                if detail.name == "GemDialog" and detail.parent_task_id in tasks:
                    times.nested(detail)
            elif detail.task_id in tasks:
                times.recognition(detail)
    return times.gem_summary()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("process", help="日志进程标识，如 Px36780")
    parser.add_argument("tasks", type=int, nargs="+")
    args = parser.parse_args()
    print(json.dumps(count(args.log, args.process, set(args.tasks)), ensure_ascii=False, indent=2))

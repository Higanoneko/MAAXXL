"""清点稳态检查位置，或用两种权益的本机截图对照月卡稳定区。只读，不启动框架。

python -m tools.measure.stability_inventory [--rows | --quota]
清点包含资源中声明的分支，并不代表运行次数。条件跳转和运行时覆盖还需回放确认。
"""

from __future__ import annotations

import argparse
import ast
from collections import Counter, defaultdict
from itertools import combinations
import json

from tools.paths import EVIDENCE, ROOT
from tools.pipeline_nodes import json_files, read_json

BASE = ROOT / "assets/resource/base"
INPUTS = {"Click", "LongPress", "Swipe", "MultiSwipe", "ClickKey", "LongPressKey", "InputText",
          "TouchDown", "TouchMove", "TouchUp", "Scroll", "KeyDown", "KeyUp"}
CONTROLLER = {"post_click", "post_swipe", "post_click_key", "post_input_text",
              "post_touch_down", "post_touch_move", "post_touch_up", "post_long_press",
              "post_scroll", "post_key_down", "post_key_up"}


def _domain(path):
    area = path.parts[0]
    if area in ("battle", "market", "infra"):
        return area
    if area == "daily":
        if path.stem == "daily_event_battle":
            return "battle"
        if path.stem == "work_quota":
            return "quota"
        return path.stem.split("_")[0]
    if area == "rewards":
        return "guild" if path.stem.startswith("guild") else "rewards"
    return path.stem


def controller_sites():
    for path in sorted((ROOT / "agent").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for n in sorted(ast.walk(tree), key=lambda part: getattr(part, "lineno", 0)):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in CONTROLLER:
                yield {"source": path.relative_to(ROOT).as_posix(), "line": n.lineno, "method": n.func.attr}


def _millis(spec):
    return spec.get("time", 1) if isinstance(spec, dict) else spec


def inventory(details=False):
    """同时列出等待所在的非输入节点，防止把相邻节点已有的等待当作缺漏。"""
    pipeline = BASE / "pipeline"
    defaults = read_json(BASE / "default_pipeline.json")["Default"]
    groups = defaultdict(Counter)
    totals = Counter()
    sampling = Counter()
    rows = []
    for path in json_files(pipeline):
        source = path.relative_to(pipeline)
        domain = _domain(source)
        for name, node in read_json(path).items():
            action = node.get("action", {})
            kind = action.get("type", "DoNothing")
            custom = action.get("param", {}).get("custom_action")
            wait = {k: node.get(k, defaults.get(k, 0)) for k in ("pre_wait_freezes", "post_wait_freezes")}
            pre = _millis(wait["pre_wait_freezes"])
            post = _millis(wait["post_wait_freezes"])
            if custom == "Flow.WaitStable":
                wait["checked"] = action["param"]["custom_action_param"]
                groups[domain]["checked"] += 1
            for spec in wait.values():
                if _millis(spec):
                    explicit = isinstance(spec, dict) and "rate_limit" in spec
                    sampling["explicit" if explicit else "implicit"] += 1
            if kind in INPUTS:
                totals[kind] += 1
                groups[domain]["inputs"] += 1
                groups[domain]["pre" if pre else "post_only" if post else "neither"] += 1
            elif pre or post:
                groups[domain]["other_waits"] += 1
            if details and (kind in INPUTS or pre or post or custom):
                rows.append({"domain": domain, "source": source.as_posix(), "node": name,
                             "action": custom or kind, **wait})
    report = {"counts": totals, "groups": groups, "wait_sampling": sampling,
              "controller_sites": list(controller_sites())}
    if details:
        report["rows"] = rows
    return report


def quota():
    """分开统计同权益和不同权益的相似度。样本标签来自已核实的历史月卡页。"""
    import cv2
    from tools.measure.quests import crop, read
    from tools.measure.work_quota import load_nodes, loading_pairs, samples

    cv2.setNumThreads(1)
    nodes = load_nodes()
    action = nodes["WorkQuotaPage"]["action"]["param"]
    assert action["custom_action"] == "Flow.WaitStable"
    spec = action["custom_action_param"]
    clock = nodes["PassLowerClock"]["recognition"]["param"]["roi"]
    regions = {"clock": clock, "previous_card": [95, 752, 530, 310]}
    if spec.get("method", 5) != cv2.TM_CCOEFF_NORMED or spec["target"] != clock:
        raise ValueError("月卡等待区域或算法已变，请重新核实稳定区")
    frames = []
    for label, path, active in samples():
        if active is None:
            continue
        image = read(path)
        if image.shape[:2] != (1280, 720):
            raise ValueError(f"画面不是项目的短边 720 基准 {path.name}")
        frames.append((label, path.relative_to(EVIDENCE).as_posix(), active,
                       {key: crop(image, rect).copy() for key, rect in regions.items()}))

    def compare(key):
        values = defaultdict(list)
        for a, b in combinations(frames, 2):
            score = float(cv2.matchTemplate(a[3][key], b[3][key], cv2.TM_CCOEFF_NORMED)[0, 0])
            group = ("active" if a[2] else "inactive") if a[2] == b[2] else "different"
            values[group].append(score)
        return {kind: {"pairs": len(scores), "min": round(min(scores), 6), "max": round(max(scores), 6)}
                for kind, scores in values.items()}

    metrics = {key: compare(key) for key in regions}
    scores = metrics["clock"]
    threshold = spec.get("threshold", 0.95)
    if not scores["different"]["max"] < threshold <= min(scores[k]["min"] for k in ("active", "inactive")):
        raise ValueError(f"当前阈值不能区分样本 {scores}")
    # 正反权益组使用落位样本。转场单独比较同一访问的前后两帧，必须触发重新计时。
    loading = {}
    for case, start, end in loading_pairs():
        early, ready = read(start), read(end)
        pair = {k: round(float(cv2.matchTemplate(crop(early, box), crop(ready, box),
                                                cv2.TM_CCOEFF_NORMED)[0, 0]), 6)
                for k, box in regions.items()}
        if pair["clock"] >= threshold:
            raise ValueError(f"转场 {case} 没有触发稳定区重计 {pair}")
        loading[case] = {"before": start.relative_to(EVIDENCE).as_posix(),
                         "after": end.relative_to(EVIDENCE).as_posix(), "similarity": pair}
    return {"wait": spec, "regions": regions, "scores": metrics, "loading": loading,
            "samples": [{"case": name, "source": path, "active": active} for name, path, active, _ in frames]}


def main():
    options = argparse.ArgumentParser(description=__doc__)
    group = options.add_mutually_exclusive_group()
    group.add_argument("--rows", action="store_true", help="详列输入、等待和自定义动作")
    group.add_argument("--quota", action="store_true", help="只对照月卡稳定区，需要本机样本")
    args = options.parse_args()
    print(json.dumps(quota() if args.quota else inventory(args.rows), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

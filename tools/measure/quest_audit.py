"""回放任务进度的几何位置、颜色、数字和五语标题。只读取存档，不绑定设备。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools.measure.game_languages import EVIDENCE, ROOT, Probe, Tasker, read_frame
from tools.probe_pipeline import attach_readouts
from tools.measure.progress.activity import assess
from tools.measure.progress.audit import Survey
from tools.measure.progress.vision import bars, fraction_box, read_page
from utils.recognition import matcher, node_text, text_reader

ROOT_DIR = EVIDENCE / "story-daily-20261227"


def measure(probe, path, period):
    image = read_frame(path)
    samples = []
    recognize = text_reader(probe, image)

    def read(roi, model, threshold):
        text = recognize(roi, model, threshold)
        samples.append(dict(box=roi, model=model, text=text))
        return text

    lines = bars(image)
    page = read_page(image, period, read)
    report = dict(file=path.relative_to(ROOT_DIR).as_posix(), period=period,
                  bars=[dict(y=b.y, rgb_counts=[b.bright, b.dark, b.grey],
                             fraction=fraction_box(image, b.y)) for b in lines],
                  rows=[r.report() for r in page.rows] if page else [], ocr=samples)
    return page, report


def activity_frames():
    refresh = EVIDENCE / "refresh-20261227"
    for name, indices in (("02-morning-frames/10-QuestDaily", ["004", "007", "014"]),
                          ("22-quest-after-work-frames", ["004", "008", "014"])):
        for index in indices:
            yield next((refresh / name).glob(index + "-*.png")), "Daily"
    for index in ("75", "79", "83"):
        yield next((EVIDENCE / "assistant-20261226").glob(index + "-*.png")), "Weekly"
    for index in ("38", "41", "43", "45", "48"):
        folder = next(ROOT_DIR.glob(index + "-*-frames"))
        for period in ("Daily", "Weekly"):
            yield sorted(folder.glob(f"*-QuestAudit{period}Scan.png"))[0], period
    yield ROOT_DIR / "50-daily-claim-frames/008-QuestDailyFinalClaimed.png", "Daily"


def read_activity(context, image, period):
    match = matcher(context, image)

    def number(node):
        return node_text(context, image, node)

    # 每日 0 的宽框置信度低。窄框只接受单个 0，避免 1150 被截为 150。
    current = number("QuestActivityValue") or number("QuestActivityZero")
    return assess(period, current, number(f"Quest{period}Goal"),
                  green=bool(match("QuestChest5Icon")), locked=bool(match("QuestWeeklyFinalChest")),
                  checked=bool(match(f"Quest{period}ActivityTicks")), glowing=bool(match("QuestChest5Glow")))


def measure_activity(probe, frame, period):
    image = read_frame(frame)
    records = {}

    class Sample:
        def get_node_data(self, key):
            return probe.resource.get_node_data(key)

        def run_recognition(self, key, source, patch=None):
            settings = (patch or {}).get(key, {}).get("recognition", {}).get("param", {})
            detail = probe.node(key, source, **settings)
            best = detail.best_result
            records[key] = {"hit": detail.hit, "text": getattr(best, "text", None),
                            "score": getattr(best, "score", None)}
            return detail

    sample = Sample()
    checked = sample.run_recognition(f"Quest{period}Inspect", image).hit
    activity = read_activity(sample, image, period) if checked else None
    return dict(file=frame.relative_to(EVIDENCE).as_posix(), period=period,
                activity=activity.report() if activity else None, records=records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="*", help="实拍编号或历史任务列表回放编号")
    parser.add_argument("--period", choices=["Daily", "Weekly"], help="单帧诊断时指定页签")
    parser.add_argument("--jsonl", type=Path)
    parser.add_argument("--activity", action="store_true", help="验证活跃度数字、末档与领奖状态")
    parser.add_argument("--last", action="store_true", help="只查最后一帧，适用于取证失败时的停留页面")
    args = parser.parse_args()
    Tasker.set_stdout_level(0)
    Tasker.set_log_dir(str(ROOT / "debug/quest-audit"))
    probe = Probe()
    if args.activity:
        # 仅将历史实拍中的四个单行数字区域附加到内存资源，不向正式 Pipeline 注册诊断入口。
        attach_readouts(probe.resource, Path(__file__).with_name("progress") / "ocr.json")
        results = [measure_activity(probe, path, period) for path, period in activity_frames()]
        records = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results)
        if args.jsonl:
            args.jsonl.write_text(records, encoding="utf-8", newline="\n")
        else:
            print(records, end="")
        if any(not r["activity"] for r in results):
            raise SystemExit("存在活跃度未知的样本")
        return
    results = []
    for source in args.sources or ["01", "03", "29", "30"]:
        directory = list(ROOT_DIR.glob(source + "-*-frames"))
        paths = sorted(directory[0].glob("*-QuestAudit*Scan.png")) if directory and not args.last else []
        survey = {"Daily": Survey(), "Weekly": Survey()}
        replay = bool(paths)
        for path in paths or sorted(ROOT_DIR.glob(source + "-*.png")):
            weekly = "WeeklyScan" in path.name or (not replay and 29 <= int(source) <= 32)
            period = args.period or ("Weekly" if weekly else "Daily")
            page, report = measure(probe, path, period)
            if replay and page:
                report["direction"] = survey[period].scan(page)
            results.append(report)
            if not args.jsonl or not page:
                print(json.dumps(report, ensure_ascii=False))
        if replay:
            for period, state in survey.items():
                if state.finished:
                    print(state.summary(period))
    if not results:
        raise SystemExit("没有找到任务进度样本")
    if args.jsonl:
        args.jsonl.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in results),
                              encoding="utf-8", newline="\n")
    if any(not r["rows"] for r in results):
        raise SystemExit("存在无法完整读取的页面")


if __name__ == "__main__":
    main()

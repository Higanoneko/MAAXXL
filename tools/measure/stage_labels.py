"""以 MaaFramework 离线识别实拍关卡编号和秘境楼层。不会连接 ADB。"""
import json

from tools.device import DEFAULT_RESOURCE, _run_reco, load_bundle
from tools.probe_pipeline import read_frame, LoggingLevelEnum, Tasker
from tools.measure.startup import bind

from tools.paths import EVIDENCE as BASE
STORY = BASE / "story-daily-20261227"
NEW = BASE / "routines-20261228"
EX = BASE / "explore-20261227"
TITLE = [104, 169, 511, 51]  # 棋盘纹之间
RESULT = [71, 898, 363, 49]  # 结算页星标左侧
TOTAL = [142, 1120, 43, 32]  # 秘境底栏总星


def samples():
    for root, indices in ((STORY, (12,17,24,26)), (NEW, (6,9)), (EX, (2,10,30))):
        for index in indices:
            yield next(root.glob(f"{index:02d}-*.png")), TITLE
    for index in (9,):
        yield next(EX.glob(f"{index:02d}-*.png")), RESULT
    yield next((EX / "31-expedition-extra-frames").glob("005-*.png")), RESULT
    for index in (1,13,15,20,28):
        yield next(EX.glob(f"{index:02d}-*.png")), TOTAL
    yield next((EX / "34-expedition-recheck-frames").glob("006-*.png")), TOTAL


def measure():
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    controller, tasker = bind(load_bundle(DEFAULT_RESOURCE), [read_frame(next(samples())[0])])
    for path, roi in samples():
        frame = read_frame(path)
        controller.frame = frame
        row = {}
        for only in (True, False):
            result = _run_reco(tasker, "OCR", dict(roi=roi, only_rec=only, expected=[".+"], threshold=0.1), frame)
            row["rec" if only else "det"] = [[r.text,round(r.score,4)] for r in result.filtered_results]
        yield {"file":path.relative_to(BASE).as_posix(), "roi":roi, **row}


if __name__ == "__main__":
    for match in measure():
        print(json.dumps(match, ensure_ascii=False),flush=True)

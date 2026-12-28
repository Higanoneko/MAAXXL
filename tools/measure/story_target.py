"""重建章节/关卡数字模板，核对同卡的三星、闪电与边框。不连接设备。"""
import argparse
import json
import sys

import cv2
import numpy as np

from tools.paths import ROOT
sys.path.insert(0, str(ROOT / "agent"))
from battle import story
from tools.measure.story_daily import CARD, PARTS, crop, read

NEW = ROOT/"DevDocs/evidence/routines-20261228"
# 倾斜章节号取自完整的星标行，顺序按屏内从上向下。
CHAPTERS = {0:[11,10], 1:[10,9,8], 2:[7,6,5], 3:[5,4,3], 4:[3,2,1]}
STAGES = {0:[4,3,2,1], 1:[7,6,5,4], 2:[9,8,7,6], 3:[12,11,10,9], 4:[15,14,13,12]}


def shot(path):
    return cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)


def verify(path, array, write):
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
        cv2.imencode(".png",array)[1].tofile(path)
    if not np.array_equal(cv2.imdecode(np.fromfile(path,dtype=np.uint8),cv2.IMREAD_UNCHANGED), array):
        raise RuntimeError(f"裁片与原始证据不同 {path}")


def rebuild(write):
    sample = read(16)
    masked = np.full_like(sample, (0,255,0))
    for part in PARTS["normal"][1:]:
        crop(masked,part)[:] = crop(sample,part)
    verify(story.IMAGE/"story_target_row.png", crop(masked,CARD), write)
    # 在相邻两帧中同一张 1-16 卡片的末位数字上下有半个像素的抗锯齿差异。
    # 原模板在稳定帧的误差为 0.18086，与数字 8 的距离差仅 0.04254，直接加入另一份 6 的实拍。
    mask = story.ink(shot(NEW / "15-normal-118.png"))
    verify(story.DIGITS / "stage_6_shift.png", crop(mask, (462, 210, 18, 23)), write)
    for family, labels in (("chapter",CHAPTERS),("stage",STAGES)):
        templates = {}
        for number, values in labels.items():
            path = NEW/("Chapters" if family=="chapter" else "Stages")/f"{number:02d}.png"
            frame = shot(path)
            mask = story.ink(frame)
            boxes = [r[-1] for r in (story.chapter_boxes(frame) if family=="chapter" else story.stage_boxes(frame))]
            assert len(boxes)==len(values),(family,number,boxes)
            for group, value in zip(boxes,values,strict=True):
                digits = f"{value:02d}" if family=="chapter" else str(value)
                for digit, box in zip(digits, group, strict=True):
                    templates.setdefault(digit,crop(mask,box))
        assert len(templates) == 10
        for n, t in templates.items():
            verify(story.DIGITS/f"{family}_{n}.png",t,write)


def measure(frame, family, hard=False):
    results = story.chapters(frame) if family=="chapter" else story.stages(frame)
    mask = story.ink(frame)
    matched = []
    for r in (story.chapter_boxes(frame) if family=="chapter" else story.stage_boxes(frame)):
        for box in sum(r[1:],[]):
            first,second=story.digit_scores(mask,box,family)[:2]
            matched.append((first[0],round(second[0]-first[0],5)))
    return {"labels":[[r.chapter,r.stage] for r in results],
            "eligible":[r.stage for r in results if family=="stage" and story.row_for_label(frame,r,hard)],
            "max_error":max((x for x,_ in matched),default=None),
            "min_margin":min((x for _,x in matched),default=None)}


def observations():
    for name,family in (("Chapters","chapter"),("Stages","stage")):
        for path in sorted((NEW/name).glob("*.png")):
            yield {"frame":name+"/"+path.stem, **measure(shot(path),family)}
    for index in (9,10,11,15,16,22):
        yield {"frame":"old/"+str(index),**measure(read(index),"chapter" if index in (9,10) else "stage",index in (11,15))}
    yield {"frame":"boss",**measure(shot(NEW/"08-upper.png"),"stage")}
    for file in ("15-normal-118-frames/029-StoryTargetStageScan.png", "15-normal-118.png"):
        yield {"frame": file, **measure(shot(NEW / file), "stage")}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write",action="store_true")
    args=parser.parse_args()
    rebuild(args.write)
    for row in observations():
        print(json.dumps(row))

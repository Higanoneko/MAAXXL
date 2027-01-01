"""在 720×1280 原图上复核邮件、香肠伯和常驻单抽。--write 按原像素裁取模板。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np


from tools.paths import EVIDENCE as EVIDENCE_DIR, ROOT

BASE = ROOT / "assets/resource/base"
ICONS = BASE / "image/rewards"
FRAMES = EVIDENCE_DIR / "discovery-20261226"
NAV = FRAMES.parent / "navigation-20261226"
LIVE = FRAMES.parent / "assistant-20261226"
REFRESH = FRAMES.parent / "refresh-20261227"
RESULT = "summon-archive/free-summon-result-raw"
FREE = "summon-archive/summon-entry-ready-raw"

# 截图名与 xywh。位置均为 MaaFW 按短边 720 归一化后的像素。
CROPS = {
    "mail_envelope": ("01-home", (21, 276, 41, 32)),
    "mail_title": ("10-mail-ready", (9, 54, 62, 53)),
    "mail_gray_edge": ("10-mail-ready", (375, 1187, 28, 48)),
    "mail_gold_edge": (ICONS / "get_all_reward.png", (0, 0, 28, 50)),
    "sausage_title": ("07-energy", (9, 50, 60, 61)),
    "sausage_bolt": ("07-energy", (561, 83, 38, 41)),
    "sausage_counter": ("07-energy", (295, 993, 146, 64)),
    "sausage_empty": (LIVE / "08-dice-back.png", (415, 854, 124, 84)),
    "sausage_banner": (LIVE / "08-dice-back.png", (6, 1096, 110, 72)),
    "sausage_gain": (LIVE / "06-dice-closed.png", (225, 981, 52, 82)),
    "sausage_fixed": ("07-energy", (209, 1075, 72, 34)),
    "sausage_dice": ("07-energy", (426, 1075, 117, 34)),
    "gacha_title": ("12-summon", (8, 49, 64, 63)),
    "gacha_info": ("12-summon", (637, 162, 52, 52)),
    # 常驻池只留头像。跳过按钮只取右侧图标，文字复用 StorySkipLatin。
    "gacha_pool": ("12-summon", (329, 1048, 56, 75)),
    "gacha_single": ("12-summon", (115, 888, 48, 69)),
    "gacha_ticket": ("12-summon", (255, 909, 76, 28)),
    "gacha_ten": (RESULT, (517, 1116, 77, 29)),
    "gacha_ten_light": (REFRESH / "07-gacha-end.png", (517, 1116, 77, 29)),
    "gacha_skip": (REFRESH / "03-gacha-live.png", (82, 83, 20, 22)),
    "gacha_close_edge": (RESULT, (282, 1187, 30, 48)),
}


def read(path):
    frame = cv2.imread(str(path))
    if frame is None:
        raise ValueError(path)
    return frame


def crop(image, roi):
    x, y, w, h = roi
    return image[y:y + h, x:x + w]


def verify_icons(write=False):
    for name, (source, rect) in CROPS.items():
        frame = read(source if isinstance(source, Path) else FRAMES / f"{source}.png")
        pixels = crop(frame, rect)
        target = ICONS / f"{name}.png"
        if write and not cv2.imwrite(str(target), pixels):
            raise OSError(target)
        if not np.array_equal(pixels, read(target)):
            raise ValueError(f"{target} 与原图不符")


def mail_references(nodes):
    """原有两张小模板可测角标遮挡和亮色像素，不能替代真实信箱全屏正例。"""
    score = 1 - cv2.matchTemplate(
        read(ICONS / "mail_index.png"), read(ICONS / "mail_envelope.png"), cv2.TM_SQDIFF_NORMED,
    ).min()
    param = nodes["MailGold"]["recognition"]["param"]
    lo, hi = (tuple(param[key][::-1]) for key in ("lower", "upper"))
    button = read(ICONS / "get_all_reward.png")[2:48, 2:155]
    return {
        "image": "mail-icon-references", "MailEnvelope": round(float(score), 6),
        "MailGold": cv2.countNonZero(cv2.inRange(button, lo, hi)),
    }


def samples():
    return [
        *sorted(FRAMES.rglob("*.png")), NAV / "19-collapsed.png",
        NAV / "reward-market.png", NAV / "47-recommendation.png",
        *sorted(LIVE.glob("0[2-9]-*.png")), LIVE / "43-resume.png", LIVE / "53-energy.png",
    ]


def measure(path, nodes):
    return measure_frame(read(path), nodes)


def measure_frame(frame, nodes):
    """复核模板分数与 RGB 像素数。连通模式只取最大前景块，组合识别由 --native 执行。"""
    if frame.shape[:2] != (1280, 720):
        raise ValueError("需要短边 720 的竖屏原图")
    values = {}
    for name, node in nodes.items():
        reco = node.get("recognition", {})
        param = reco.get("param", {})
        if reco.get("type") == "TemplateMatch":
            roi = crop(frame, param["roi"])
            scores = []
            for filename in param["template"]:
                sample = read(BASE / "image" / filename)
                if param["method"] == 10001:
                    scores.append(1 - float(cv2.matchTemplate(roi, sample, cv2.TM_SQDIFF_NORMED).min()))
                else:
                    assert param["method"] == cv2.TM_CCOEFF_NORMED
                    scores.append(float(cv2.matchTemplate(roi, sample, cv2.TM_CCOEFF_NORMED).max()))
            values[name] = round(max(scores), 6)
        if reco.get("type") == "ColorMatch":
            roi = crop(frame, param["roi"])
            lo, hi = (tuple(param[key][::-1]) for key in ("lower", "upper"))
            mask = cv2.inRange(roi, lo, hi)
            if param.get("connected"):
                regions = cv2.connectedComponentsWithStats(mask)[2][1:]
                values[name] = max((int(s[cv2.CC_STAT_AREA]) for s in regions), default=0)
            else:
                values[name] = cv2.countNonZero(mask)
    return values


def bonus_samples():
    today = REFRESH.parent / "routines-20261228"
    first = today / "35-real-extended-frames"
    second = today / "36-real-resume-frames/03-CheckHomepage_Energy"
    return [
        FRAMES / "07-energy.png", LIVE / "03-energy.png", LIVE / "08-dice-back.png",
        *sorted(REFRESH.glob("**/*-RollSausageEnergy.png")), *sorted(REFRESH.glob("**/*-SausageClosed.png")),
        first / "03-CheckHomepage_Energy/015-RollSausageEnergy.png", first / "03-CheckHomepage_Energy.png",
        second / "014-SausageInspect.png", second / "015-RollSausageEnergy.png", second / "018-SausageClosed.png",
    ]


def result_samples():
    """普通掷骰与三同骰在同一条紫色奖励栏内显示体力，包含动画和失败重试帧。"""
    return list(dict.fromkeys([
        *samples(), *bonus_samples(),
        *sorted(EVIDENCE_DIR.glob("**/*-Sausage*.png")),
        *sorted((EVIDENCE_DIR / "sausage-triple-20270101").glob("*.png")),
    ]))


def measure_bonus():
    """两行普通柜台与三行月卡柜台共用两组数值、亮按钮和收摊判据。"""
    nodes = json.loads((BASE / "pipeline/rewards/energy_sausage.json").read_text(encoding="utf-8"))
    keys = ("SausageFixedLabel", "SausageDiceLabel", "SausageFixedButton", "SausageDiceButton",
            "SausageEmptyCounter", "SausageClosedBanner")
    for path in bonus_samples():
        yield {"image": path.relative_to(REFRESH.parent).as_posix(),
               **measure_frame(read(path), {k: nodes[k] for k in keys})}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--bonus", action="store_true", help="复核普通及月卡柜台的按钮、数值和收摊状态")
    parser.add_argument("--results", action="store_true", help="复核普通及三同骰翻倍的结果条和反例")
    parser.add_argument("--native", action="store_true", help="用离线控制器复核可操作状态及 Free 文案")
    parser.add_argument("images", type=Path, nargs="*")
    args = parser.parse_args()
    verify_icons(args.write)
    if args.bonus and not args.native:
        for row in measure_bonus():
            print(json.dumps(row, ensure_ascii=False))
        return
    paths = args.images or (result_samples() if args.results else bonus_samples() if args.bonus else samples())
    if args.native:
        from tools.probe_pipeline import probe
        names = [
            "MailPageReady", "GetMailReward", "MailNothingToClaim", "SausagePageReady",
            "ClickGetEnergy", "RollSausageEnergy", "SausageResultReady", "SausageClosed",
            "SausageChoices", "SausageRewardClose",
            "GachaPageReady", "ClickFreeGacha",
            "GachaTicketOnly", "GachaSkipIcon", "StorySkipLatin", "GachaReveal", "CloseGachaResult", "GachaFreeText",
        ]
        for row in probe(names, paths):
            if row["hit"] or row["node"] == "GachaFreeText" and "summon" in row["image"]:
                print(json.dumps(row, ensure_ascii=False))
        return
    nodes = {}
    for file in ("checkmail", "energy_sausage", "free_gacha"):
        nodes.update(json.loads((BASE / f"pipeline/rewards/{file}.json").read_text(encoding="utf-8")))
    if args.results:
        keys = ("SausageBolt", "SausageGain", "SausageGainBar")
        for path in paths:
            print(json.dumps({"image": path.relative_to(EVIDENCE_DIR).as_posix(),
                              **measure(path, {key: nodes[key] for key in keys})}, ensure_ascii=False))
        return
    print(json.dumps(mail_references(nodes)))
    for path in paths:
        print(json.dumps({"image": path.stem, **measure(path, nodes)}))


if __name__ == "__main__":
    main()

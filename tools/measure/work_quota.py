"""量取商务护照计时牌、图案和按钮。只读离线的正负样本，不连接账号。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from tools.measure.local import crop, measure, read
from tools.measure.quests import BASE
from tools.paths import EVIDENCE, ROOT

sys.path.insert(0, str(ROOT / "agent"))

from work.quota import pass_status

LIVE = EVIDENCE / "gacha-skip-20261229"
INCOME = EVIDENCE / "work-income-20261229"
INACTIVE = INCOME / "08-basic-month.png"
ACTIVE = EVIDENCE / "session-store-20261227/03-month.png"
RECEIVED = EVIDENCE / "work-picker-20261229/81-readonly-six-frames/009-WorkQuotaBack.png"
OVERLAY = EVIDENCE / "routines-20261228/37-month-pass-frames/013-PassReceipt.png"


STABILITY = EVIDENCE / "stability-20261230"
QUOTA_VISIT = STABILITY / "27-pass-read-only-frames"


def loading_pairs():
    """第一帧即便已有足够图标判读权益，计时牌也可能仍在滑入。"""
    yield "moving", QUOTA_VISIT / "004-WorkQuotaPage.png", QUOTA_VISIT / "005-WorkQuotaBack.png"
    visit = STABILITY / "21-quest-recovered-frames"
    yield "empty", visit / "030-PassPage.png", visit / "031-PassRecheck.png"


def samples():
    yield "unsubscribed", INACTIVE, False
    yield "second_frame", INCOME / "09-basic-month.png", False
    yield "after_wait", QUOTA_VISIT / "005-WorkQuotaBack.png", False
    yield "business_unclaimed", ACTIVE, True
    yield "business_claimed", RECEIVED, True
    yield "popup", OVERLAY, None
    yield "different_tab", LIVE / "27-mall.png", None
    # 只对已核实的历史访问标注生效。新样本须单独确认，不能默认访问者都持卡。
    for directory, records in ((LIVE, ("31-half-preview", "32-half-verified")),
                               (EVIDENCE / "guild-20261229", tuple(f"{i}-work-half" for i in range(35, 39))),
                               (EVIDENCE / "work-picker-20261229", ("76-work-half",))):
        for record in records:
            path, = (directory / f"{record}-frames").glob("*-WorkQuotaBack.png")
            yield "pass_visit", path, True


def readings(frame, nodes):
    values = measure(frame, nodes)

    def hit(name):
        obj = nodes[name]["recognition"]
        param = obj["param"]
        return values[name] >= param["count" if obj["type"] == "ColorMatch" else "threshold"]

    # 同时有图案和信息键才能判断下卡。原生回放还必须确认月卡标签和返回锚点。
    page = hit("PassLowerGraphic") and hit("PassLowerInfo")
    subscription = hit("PassLowerGold") and hit("PassLowerReward") or hit("PassLowerGray") and hit("PassLowerTick")
    active = page and hit("WorkQuotaGreen") and hit("PassLowerClock") and subscription
    inactive = page and hit("WorkQuotaYellow") and hit("WorkQuotaOrange") and hit("PassLowerReward")
    rgb = {name: np.median(crop(frame, nodes[name]["recognition"]["param"]["roi"])
                           .reshape(-1, 3), axis=0)[::-1].astype(int).tolist()
           for name in ("WorkQuotaGreen", "WorkQuotaOrange")}
    return {"business": pass_status(active=active, inactive=inactive), "signals": values, "median_rgb": rgb}


def load_nodes():
    month, quota = (json.loads((BASE / "pipeline" / path).read_text(encoding="utf8"))
                    for path in ("rewards/month_pass.json", "daily/work_quota.json"))
    return {k: v for k, v in (month | quota).items() if k.startswith(("PassLower", "WorkQuota"))}


def main():
    nodes = load_nodes()
    for label, path, expected in samples():
        result = readings(read(path), nodes)
        print(json.dumps({"source": Path(path).relative_to(EVIDENCE).as_posix(), "case": label, **result},
                         ensure_ascii=False))
        if result["business"] is not expected:
            raise ValueError(f"商务护照证据不一致 {path}")


if __name__ == "__main__":
    main()

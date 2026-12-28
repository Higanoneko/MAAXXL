"""在已打开的主线列表翻页取样。只允许本机唯一的 XXL 会话，找不到页面锚点时不输入。"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "DevDocs/evidence/routines-20261228"
IMAGE = ROOT / "assets/resource/base/image"
CLI = Path(sys.executable).with_name("maafw-cli.exe")


def call(*args):
    proc = subprocess.run([str(CLI), "--json", *args], cwd=ROOT, encoding="utf-8",
                          capture_output=True, check=True, timeout=50)
    return json.loads(proc.stdout)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("page", choices=["chapter", "stage", "expedition"])
    p.add_argument("direction", choices=["up", "down"])
    p.add_argument("prefix")
    p.add_argument("count", type=int, choices=range(1, 13))
    opts = p.parse_args()
    session, = [s["name"] for s in call("session", "list")
                if s["device"].startswith("XXL-") and s["connected"]]
    path = DEST / opts.prefix
    if path.parent.resolve() != DEST.resolve() or not path.name.isalnum():
        raise ValueError("invalid folder")
    path.mkdir()
    import jsonc
    nodes = {k:v for f in (IMAGE.parent / "pipeline").rglob("*.json")
             for k,v in jsonc.loads(f.read_text(encoding="utf8")).items()}
    def matches(k):
        r = nodes[k]["recognition"]["param"]
        x,y,w,h = r["roi"]
        t = cv2.imread(str(IMAGE / r['template'][0]))
        roi = frame[y:y+h,x:x+w]
        if r.get("method") == 10001:
            val = 1 - cv2.matchTemplate(roi, t, cv2.TM_SQDIFF_NORMED).min()
        else:
            val = cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED).max()
        return val >= r["threshold"]
    guards = {"chapter":["NavGo","BattleChapterCard"], "stage":["BattleLevelArrow"],
              "expedition":["ExpeditionTime","ExpeditionTotal"]}
    for i in range(opts.count + 1):
        file = path / f"{i:02d}.png"
        call("--on",session,"screenshot","-o",str(file))
        frame = cv2.imread(str(file))
        if frame.shape != (1280,720,3) or not all(matches(n) for n in [*guards[opts.page],"NavHome","NavBack"]):
            raise ValueError(f"{file.name}: not a verified list")
        print(file.name,flush=True)
        if i == opts.count:
            return
        begin,end = ("369,931","369,545") if opts.direction == "up" else ("369,545","369,931")
        call("--on",session,"swipe",begin,end,"--duration","660")
        time.sleep(1.15)


if __name__ == "__main__":
    main()

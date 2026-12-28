"""仅开发采样。按实拍锚点在指定 XXL 上切换语言，每步校验，遇意外页面立即停止。

例：.venv/Scripts/python.exe -m tools.capture.locale cn tw --address <地址> --session <会话名> --out debug/locale-cn-tw
前提为已连接命名的 CLI 会话并停在主页。传入来源和目标，避免切错服或误触设置。
"""

from __future__ import annotations

import argparse
from functools import partial
from pathlib import Path
import tempfile
import time

import numpy as np
from PIL import Image

from tools.paths import EVIDENCE as EVIDENCE_DIR
from tools.capture.cli import ROOT, cli, xxl_player

REFERENCE = EVIDENCE_DIR / "languages-20261227"

# 同列依次为主页、设置页、当前语言弹窗和高亮时截图。只匹配目标高亮格，不依赖弹窗语言。
FRAMES = {
    "cn": ("00-cn-home", "01-cn-options", "02-cn-languages", "62-pick-cn", (464, 522)),
    "tw": ("05-tw-home", "15-tw-settings", "16-tw-menu", "03-pick-tw", (256, 522)),
    "en": ("19-en-home", "27-en-settings", "28-en-menu", "17-pick-en", (256, 599)),
    "ja": ("46-ja-home", "47-ja-settings", "48-ja-language", "29-pick-ja", (464, 599)),
    "ko": ("59-ko-checked", "60-ko-settings", "61-ko-language", "49-pick-ko", (256, 675)),
}


def read(path):
    with Image.open(path) as im:
        if im.size != (720, 1280):
            raise ValueError(f"实拍规格不符 {im.size}")
        return np.asarray(im.convert("RGB"), dtype=np.int16)


def matches(frame, ref, areas):
    reference = read(REFERENCE / f"{ref}.png")
    return all(np.abs(frame[y:y+h, x:x+w] - reference[y:y+h, x:x+w]).mean() < 7
               for x, y, w, h in areas)


def is_home(frame, lang):
    return matches(frame, FRAMES[lang][0], [(10, 574, 63, 68), (155, 1156, 62, 57)])


def is_settings(frame, lang):
    return matches(frame, FRAMES[lang][1], [(8, 43, 220, 60), (475, 1056, 142, 42), (1, 1175, 75, 71)])


def is_dialog(frame, current, selected):
    return (matches(frame, FRAMES[current][2], [(171, 410, 388, 51), (289, 737, 142, 48), (330, 807, 60, 59)])
            and matches(frame, FRAMES[selected][3], [(159, 493, 402, 209)]))


def switch(source, target, out, address, session):
    if source == target:
        raise ValueError("来源和目标相同")
    player = xxl_player(address)
    if not any(s["name"] == session and s["connected"] and s["type"] == "adb" and s["device"].startswith(player)
               for s in cli("session", "list")):
        raise RuntimeError("当前会话未连接到选定的 XXL 模拟器")
    command = partial(cli, session=session)
    out.mkdir(parents=True, exist_ok=False)
    steps = [
        ("home", lambda a: is_home(a, source), (42, 610)),
        ("settings", lambda a: is_settings(a, source), (548, 1080)),
        ("dialog", lambda a: is_dialog(a, source, source), FRAMES[target][4]),
        ("selected", lambda a: is_dialog(a, source, target), (360, 765)),
        ("confirmed", lambda a: is_settings(a, target), (37, 1216)),
        ("returned", lambda a: is_home(a, target), None),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        temp = Path(tmp) / "screen.png"
        for label, valid, point in steps:
            for attempt in range(4):
                if attempt:
                    time.sleep(0.7)
                command("screenshot", "-o", str(temp))
                if valid(read(temp)):
                    break
            else:
                (out / f"{label}-unmatched.png").write_bytes(temp.read_bytes())
                raise RuntimeError(f"{label} 未确认，已停止，未点击该步骤")
            (out / f"{label}.png").write_bytes(temp.read_bytes())
            print(label, flush=True)
            if point:
                command("click", f"{point[0]},{point[1]}")
                time.sleep(0.75)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=FRAMES)
    parser.add_argument("target", choices=FRAMES)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--address", required=True)
    parser.add_argument("--session", required=True)
    args = parser.parse_args()
    switch(args.source, args.target, args.out.resolve(), args.address, args.session)

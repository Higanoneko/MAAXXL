"""找商品格里「商品区 / 价格条」的**颜色分界线**（开发期脚本）。

用户指出：价格框包含在商品框内部，与商品区的颜色有明显分界线；
因此价格框应当**由这条颜色分界线定位**，而不是按格高比例去算。

本脚本对第 1 格逐 y 打印「平均色」与「相邻行的色差」，把分界线的候选找出来。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
image = np.array(Image.open(
    ROOT / "DevDocs" / "evidence" / "daily-market" / "market-grid-training.png"
).convert("RGB")).astype(np.int16)

# 第 1 格（实测左上 (14,402)，宽 143），取其**格内**横向范围避免描边
X0, X1 = 24, 150
print(f"逐 y 打印 x {X0}~{X1} 的平均色与相邻色差（第 1 格，格顶 402）")
print(f"{'y':>5}{'相对':>5}   平均 RGB        与上一行色差   说明")

prev = None
for y in range(402, 610):
    row = image[y, X0:X1]
    mean = row.mean(axis=0)
    diff = 0.0 if prev is None else float(np.abs(mean - prev).sum())
    note = ""
    if diff > 60:
        note = "  <== 强分界"
    elif diff > 30:
        note = "  <== 分界"
    if y % 1 == 0 and (diff > 12 or y % 10 == 0):
        print(f"{y:>5}{y-402:>5}   ({int(mean[0]):>3},{int(mean[1]):>3},{int(mean[2]):>3})   {diff:>8.1f}{note}")
    prev = mean

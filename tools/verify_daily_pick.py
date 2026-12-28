#!/usr/bin/env python3
"""实机验证**生产识别路径**：把选品节点按真实配置跑一遍，看它读到了什么、选中了哪一件。

与 `tools/measure/cell_rois.py` 的分工：那个量几何，这个跑生产路径。

**为什么要它**：早先的 `tools/verify_on_device.py` 自己重新实现了一遍识别链（自己定格子、
自己读价格、自己判分区），于是它绿的时候生产路径仍可能是坏的——「验证脚本和生产代码各写
一遍」正是归属错配那类 bug 藏身的地方。这里改为**直接把 `DailyMarketPick` 节点跑起来**：
走的注册表、资源加载、Custom 识别、日志都与 Client 一致。

    .venv\\Scripts\\python.exe tools/verify_daily_pick.py --address 127.0.0.1:16384

默认把动作覆盖成 `DoNothing` 并清空 `next`，所以**只识别、不点击、不购买**。要看完整的
购买流程请用 `tools/device.py run DailyMarket`（那会真的买东西）。

PI 的勾选在回放里不会自动生效（那由 Client 应用），所以这里按 `interface.json` 的
`default_case` 生成 `pick_*` 覆盖注入进去——**跑的就是用户默认配置下的那套规则**。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "agent"))

import jsonc  # noqa: E402

from device import capture, make_tasker, save_image  # noqa: E402

PIPELINE = ROOT / "assets" / "resource" / "base" / "pipeline" / "market" / "daily.json"
INTERFACE = ROOT / "assets" / "interface.json"
LOG_PATH = ROOT / "debug" / "agent.log"

ENTRY = "DailyMarketPick"


def build_override(interface: dict, pipeline: dict) -> dict:
    """按 PI 的默认勾选生成覆盖：只带识别、不带点击。

    `attach` 是**浅合并一层**，所以这里必须把选品节点用到的那几个键一次写全。
    """
    attach: dict = {}
    for key, prefix in (("打折商品", "pick_discount_"), ("金币商品", "pick_coin_")):
        for name in interface["option"][key]["default_case"]:
            attach[f"{prefix}{name}"] = True
    for key, field in (("购买打折商品", "buy_discount"), ("购买金币商品", "buy_coin")):
        attach[field] = interface["option"][key]["default_case"] == "Yes"
    return {
        "DailyMarketConfig": {"attach": attach},
        ENTRY: {"action": {"type": "DoNothing"}, "next": []},
    }


def tail_log(since: int) -> list[str]:
    if not LOG_PATH.exists():
        return []
    lines = LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
    return [line for line in lines[since:] if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--address", default=None)
    parser.add_argument("--device", default="XXL")
    parser.add_argument("--save", default=None)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()

    interface = jsonc.loads(INTERFACE.read_text(encoding="utf-8"))
    pipeline = json.loads(PIPELINE.read_text(encoding="utf-8"))
    override = build_override(interface, pipeline)

    print(f"入口 {ENTRY}；覆盖 {json.dumps(override, ensure_ascii=False)}")
    print(f"商品池 {len(pipeline['DailyMarketConfig']['attach']['pool'])} 项")

    before = len(LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()) if LOG_PATH.exists() else 0

    controller, tasker, address, names = make_tasker(
        args.address, ROOT / "assets" / "resource" / "base", args.device
    )
    print(f"设备 {address}；已注册 Custom {len(names)} 个")
    started = time.time()
    job = tasker.post_task(ENTRY, override)
    ok = job.wait().succeeded
    elapsed = time.time() - started
    if args.save:
        save_image(capture(controller), Path(args.save))

    print(f"\n=== 节点日志（{elapsed:.1f}s，succeeded={ok}）===")
    for line in tail_log(before):
        print(f"  {line}")

    print(f"\n结果：{'生产识别路径跑通' if ok else '失败——看上面的日志'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

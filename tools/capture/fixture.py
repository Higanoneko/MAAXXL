"""用 maafw-cli 采一张当前画面的 OCR 固件（开发期脚本，跑完即弃）。

固件 = 对一张**已归档的证据截图**做一次 OCR 的原始输出。因此本脚本在同一次设备交互里
「先截图归档、再对同一画面 OCR」，两者必然对应：

    uv run python -m tools.capture.fixture market-grid-live.png --session <会话名>

**为什么不在测试里直接对证据图 OCR**：那需要把图片喂进框架的识别接口，而 maafw-cli 的
`ocr` 只认设备画面。截图与 OCR 都走同一条会话即可保证一致性，测试则跑在固件上、不需要设备。
"""

import json
import argparse
from functools import partial
import sys
from pathlib import Path

from tools.paths import EVIDENCE as EVIDENCE_DIR
from tools.capture.cli import ROOT, cli

EVIDENCE = EVIDENCE_DIR / "daily-market"
FIXTURES = ROOT / "tests" / "fixtures"
ROI = (0, 415, 720, 655)
THRESHOLD = 0.7


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", nargs="?", default="market-grid-live.png")
    parser.add_argument("--session", required=True)
    args = parser.parse_args()
    name = args.name
    if Path(name).name != name or not name.endswith(".png"):
        raise ValueError("请在证据目录中填写 PNG 文件名")
    run = partial(cli, session=args.session)
    target = EVIDENCE / name
    EVIDENCE.mkdir(exist_ok=True, parents=True)
    if target.exists():
        raise FileExistsError(target)
    run("screenshot", "-o", str(target))
    print(f"证据图已归档：{target.relative_to(ROOT)}")

    result = run("ocr", "--roi", f"{ROI[0]},{ROI[1]},{ROI[2]},{ROI[3]}")
    tokens = sorted(
        [[item["text"], item["box"]] for item in result["results"] if item["text"]],
        key=lambda item: (item[1][1], item[1][0]),
    )

    fixture = {
        "_comment": (
            f"对 DevDocs/evidence/daily-market/{name} 的商品区"
            f"（roi {ROI[0]},{ROI[1]},{ROI[2]},{ROI[3]}）做一次 OCR 的原始结果"
            "（text 与 box 按 maafw-cli 返回原样记录，与截图取自同一次设备交互）。"
            "测试用它驱动解析逻辑，不依赖设备；-m tools.measure.market tokens 可从它复算。"
        ),
        "image": name,
        "roi": list(ROI),
        "threshold": THRESHOLD,
        "tokens": tokens,
    }
    out = FIXTURES / "market-grid-ocr.json"
    out.write_text(json.dumps(fixture, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
    print(f"{len(tokens)} tokens -> {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""从安装目录的 PI 和语言包生成只读手册，不读取用户配置或待执行队列。"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path

if __package__:
    from .check_interface_i18n import validate
    from .pipeline_catalog import task_options
else:
    from check_interface_i18n import validate
    from pipeline_catalog import task_options


GUIDE = "PIPELINES.html"
TEMPLATE = Path(__file__).with_name("pipeline_guide.html")
MARKER = "@@MAAXXL_DATA@@"


def guide_data(pi: dict, translations: dict) -> dict:
    """只带展示信息。每个任务的默认选项与开发文档使用同一套解析。"""
    keys: set[str] = set()

    def word(label: str) -> str:
        key = label.removeprefix("$")
        keys.add(key)
        return key

    groups = {g["name"]: {"label": word(g["label"]), "tasks": []} for g in pi["group"]}
    options = {}
    for key, option in pi["option"].items():
        options[key] = {
            "label": word(option["label"]),
            "description": word(option["description"]) if "description" in option else "",
            "multi": option["type"] == "checkbox",
            "choices": [word(case["label"]) for case in option.get("cases", [])],
            "children": {word(c["label"]): [word(pi["option"][k]["label"]) for k in c["option"]]
                         for c in option.get("cases", []) if c.get("option")},
            "fields": [{"label": word(i["label"]), "default": i["default"], "hint": word(i["pattern_msg"])}
                       for i in option.get("inputs", [])],
            "icons": {word(c["label"]): c["icon"] for c in option.get("cases", []) if c.get("icon")},
        }
    entries = set()
    for task in pi["task"]:
        group, = task["group"]
        if task["entry"] in entries:
            raise ValueError(f"重复的任务入口 {task['entry']}")
        entries.add(task["entry"])
        defaults = task_options(pi, task)
        groups[group]["tasks"].append({
            "entry": task["entry"],
            "label": word(task["label"]),
            "description": word(task["description"]),
            "defaults": {options[key]["label"]: [word(v) for v in selected] for key, selected in defaults.items()},
        })
    indexed = {value["label"]: value for value in options.values()}
    if len(indexed) != len(options) or len(groups) != len(pi["group"]):
        raise ValueError("任务组或选项标识重复")
    return {
        "groups": list(groups.values()),
        "options": indexed,
        "languages": {lang: {key: words[key] for key in sorted(keys)} for lang, words in translations.items()},
    }


def write_guide(folder: Path, pi: dict) -> None:
    data = guide_data(pi, validate(folder, pi))
    # 商品只用随包的 PNG，手册不向外部请求图片。
    root = folder.resolve()
    for option in data["options"].values():
        for key, name in tuple(option["icons"].items()):
            if not re.fullmatch(r"\./resource/base/image/market/items/[\w.-]+\.png", name):
                raise ValueError("无效商品图路径")
            icon = (root / name).resolve()
            if not icon.is_relative_to(root) or not icon.is_file():
                raise ValueError(f"缺少商品图 {name}")
            option["icons"][key] = "data:image/png;base64," + base64.b64encode(icon.read_bytes()).decode("ascii")
    # 页面只用 textContent 创建文字。转义标签起始符，避免词条提前关闭 JSON 块。
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    html = TEMPLATE.read_text(encoding="utf-8")
    if html.count(MARKER) != 1:
        raise ValueError("手册模板缺少数据插入点")
    if pi.get("icon") != "./MAAXXL.png" or html.count("@@MAAXXL_ICON@@") != 1:
        raise ValueError("手册缺少项目图标")
    icon = (folder / "MAAXXL.png").read_bytes()
    if not icon.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("项目图标必须是 PNG")
    html = html.replace("@@MAAXXL_ICON@@", "data:image/png;base64," + base64.b64encode(icon).decode("ascii"))
    (folder / GUIDE).write_text(html.replace(MARKER, payload), encoding="utf-8", newline="\n")


def write_install_readme(folder: Path, platform: str, version: str) -> None:
    if platform == "android":
        launch = ("此包用于已有 Android 宿主的集成，不能直接当 APK 安装。"
                  "请由宿主加载 [interface.json](interface.json)，并为 Python Agent 提供兼容运行环境。")
    else:
        exe = "MFAAvalonia.exe" if platform == "win" else "./MFAAvalonia"
        client = f"启动 `{exe}`" if (folder / exe).is_file() else "使用已安装的 PI V2 客户端"
        launch = ("安装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 并确保客户端能从 PATH 找到它。"
                  f"首次运行需要联网下载依赖。{client}，选择本目录的 [interface.json](interface.json) 和设备。XXL 仅有官服。")
    guide = f"""# MAAXXL {version}

用浏览器打开 [任务功能清单]({GUIDE})。可以切换简中、繁中、英语、日语和韩语，按分组查找功能、默认值及选项。手册不会操作设备或更改队列。

{launch}

仅支持 9∶16 竖屏。先核对账号和选项。只领免费商品时，关闭每日市集的金币和折扣购买。折扣可能消耗虹石。连续抽取 XP 卡可能用完紫券。活动刷取默认刷到体力不足 10 点，缺票会自动转逐场战斗。

## 从旧版升级

- 队尾可添加「关闭游戏」，默认只关 XXL。可选关闭本机 Windows MuMu 当前实例，或退出 MAAXXL。退出会停止当前客户端的所有队列，请先保存设置。
- 普通任务先返回主页。自动抽取 XP 卡请先打开目标舱室。连续推关、刷当前关和全能试炼从准备页启动。集结之塔先设置两队，进一次战斗再退出到准备页。
- 体力和免费单抽分别添加，直接按游戏画面检查。体力领完所有免费机会，常驻单抽需券时跳过。每日任务只领奖，检查日周活跃度和回到主页由流程内部使用。
- 自动打工先领报酬，默认逐项补到 5 项在岗。开启一键打工也遵守在岗总数，整批超额时改逐项。
- 主线可选难度、章节和关卡。复刷默认用当前体力，场数可手填。工坊和健身各最多 3 场，指定关卡未开放时提示并跳过。推关只在三星后继续。
- 日常培欲先领结算，再按选项用一次 PLAY。只领取不换人、不用卡。秘境结束自动检查星级奖励。

已保存的队列不会自动更新，请核对以上选项。请勿分享含账号信息的配置、userdata 和调试截图。

由 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 驱动，项目基于 MaaPracticeBoilerplate。游戏图标与游戏素材归原权利人所有。本项目为非官方助手。许可见 [LICENSE](LICENSE)。
"""
    (folder / "README.md").write_text(guide, encoding="utf-8", newline="\n")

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
            "defaults": {options[key]["label"]: (selected if options[key]["fields"]
                         else [word(v) for v in selected]) for key, selected in defaults.items()},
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
    # 商品与 PI 共用同一份 PNG。只允许包内的相对路径，避免手册重复嵌入整套资源。
    root = folder.resolve()
    for option in data["options"].values():
        for name in option["icons"].values():
            if not re.fullmatch(r"\./resource/base/image/market/(?:items|fragment/xxl|event)/[\w.-]+\.png", name):
                raise ValueError("无效商品图路径")
            icon = (root / name).resolve()
            if not icon.is_relative_to(root) or not icon.is_file():
                raise ValueError(f"缺少商品图 {name}")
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


def desktop_runtime(folder: Path, platform: str) -> str:
    """从随包客户端读取运行时版本。自包含客户端无需另装 .NET。"""
    config = folder / "MFAAvalonia.runtimeconfig.json"
    if not config.is_file():
        return ""
    options = json.loads(config.read_text(encoding="utf-8-sig"))["runtimeOptions"]
    if not (options.get("framework") or options.get("frameworks")):
        return ""
    match = re.fullmatch(r"net(\d+\.\d+)", options["tfm"])
    if not match:
        raise ValueError(f"无法确定客户端运行时版本 {options['tfm']}")
    version = match[1]
    runtime = "Desktop Runtime" if platform == "win" else "Runtime"
    return (f"请先安装对应架构的 [.NET {version} {runtime}]"
            f"(https://dotnet.microsoft.com/download/dotnet/{version})。")


def write_install_readme(folder: Path, platform: str, version: str) -> None:
    edition = "Android 集成包"
    if platform == "android":
        launch = ("此包用于已有 Android 宿主的集成，不能直接当 APK 安装。"
                  "请由宿主加载 [interface.json](interface.json)，并为 Python Agent 提供兼容运行环境。")
    else:
        mxu = (folder / "MXU-LICENSE").is_file()
        name = "MAAXXL" if mxu else "MFAAvalonia"
        exe = f"{name}.exe" if platform == "win" else f"./{name}"
        bundled = (folder / exe).is_file()
        edition = ("MXU" if mxu else "MFA") if bundled else "PI V2 资源"
        client = f"启动 `{exe}`" if bundled else "使用已安装的 PI V2 客户端"
        runtime = desktop_runtime(folder, platform) if bundled else ""
        if mxu:
            runtime = {"win": "需要 WebView2 和 Windows 11 ARM 的 x64 兼容支持。",
                       "linux": "需要 WebKitGTK 4.1 及 GTK 3。",
                       "macos": "使用终端从解压目录启动。"}[platform]
        launch = (f"{runtime}安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，确保客户端能从 PATH 找到它。"
                  f"首次运行 Agent 需要联网下载依赖。{client}，选择本目录的 [interface.json](interface.json) 和设备。XXL 仅有官服。")
    guide = f"""# MAAXXL {version} · {edition}

{launch}

[打开离线任务手册]({GUIDE})

{usage()}

由 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 驱动，项目基于 MaaPracticeBoilerplate。游戏图标与游戏素材归原权利人所有。本项目为非官方助手。许可见 [LICENSE](LICENSE)。
"""
    (folder / "README.md").write_text(guide, encoding="utf-8", newline="\n")


def usage() -> str:
    path = Path(__file__).resolve().parents[1] / "docs/zh_cn/usage.md"
    return path.read_text(encoding="utf-8").split("\n", 1)[1].strip()


def write_mxu_readme(folder: Path, version: str, mxu: str, framework: str) -> None:
    body = re.sub(r"^## (.+)$", r"【\1】", usage(), flags=re.MULTILINE).replace("**", "")
    text = f"""MAAXXL {version} · MXU {mxu} · MaaFramework {framework}

请完整解压，启动 MAAXXL.exe。需要 Windows x64、WebView2 和设备可用的 ADB。Python、OCR 模型和 Agent 已内置。

{body}

【来源与许可】

本项目为非官方助手。游戏图标与游戏素材归原权利人所有。
基于 MXU {mxu}，MAAXXL 调整了引导、设置、文件名和图标。许可见 MXU-LICENSE，源码与构建说明见 licenses/SOURCES.md。
框架及绑定源码 https://github.com/MaaXYZ/MaaFramework/tree/{framework}
"""
    (folder / "使用说明.txt").write_text(text, encoding="utf-8-sig")

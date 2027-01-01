"""从 PI 分组、任务入口、选项和验收记录生成面向用户的功能目录。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import unicodedata

import jsonc

if __package__:
    from .check_interface_i18n import ASSETS, validate, read_unique
else:
    from check_interface_i18n import ASSETS, validate, read_unique

DOCS = ASSETS.parent / "docs/zh_cn"
OUTPUT = DOCS / "tasks.md"
NOTES = Path(__file__).resolve().parent / "catalog/validation.json"
COMMON = {
    "AtHomepage_Template": "公共主页识别",
    "RewardPopupClose_Template": "已知奖励弹窗",
    "NavSslRetry": "游戏内断线提示，核对 SSL 原文后最多重连两次",
    "NavGuildSignClose": "核对公会签到收据并关闭，支持三件和四件奖励",
    "NavCancelPurchase": "取消已识别的购买面板",
    "FlowRetryFirst": "转场重试与耗尽报错",
    "BattlePreparePage": "战前页面确认",
    "BattleThreeStars": "结算分星，仅三星继续。低星、失败和未知结果停止",
    "StorySkipMenu": "推关遇到剧情时跳过并复核",
    "StoryPotionMainOpen": "推关补体力默认关闭。可选大小药优先或沿用当前选择，确认前可手动换药。虹石兑换只取消，用药后能出击才继续",
    "MarketPanelReady": "四个市集共用开窗等待、取消和收据返回。付款前按各自的名单、币种、数量和优先级核对",
    "WorkDispatch": "逐项搜索、编队和派遣",
    "CheckHomepage_Template": "普通任务开始前返回主页",
    "ExpeditionRewards": "秘境结束后检查并领取星箱",
    "FarmReserve": "首场和后续速通、战斗共用场次计数",
    "StoryTargetChapterScan": "指定主线章节和关卡，按编号翻页复核",
}


def task_options(pi, task, selected=None):
    """返回激活的选项及其值。遍历所有子树检查隐藏分支，拒绝以非激活的选项配置预设。"""
    selected = {} if selected is None else selected
    active = {}

    def walk(keys, chain=(), visible=True):
        for key in keys:
            if key in chain or key not in pi["option"]:
                raise ValueError(f"选项循环或缺失 {chain} -> {key}")
            definition = pi["option"][key]
            if definition["type"] == "input":
                if __package__:
                    from .pi_input import input_patch
                else:
                    from pi_input import input_patch
                values = selected.get(key, {}) if visible else {}
                input_patch(definition, values)
                if visible:
                    if key in active:
                        raise ValueError(f"选项重复 {key}")
                    active[key] = [values.get(item["name"], item["default"]) for item in definition["inputs"]]
                continue
            cases = read_unique((c["name"], c) for c in definition["cases"])
            multi = definition["type"] == "checkbox"
            value = selected.get(key, definition["default_case"]) if visible else definition["default_case"]
            if isinstance(value, list) != multi:
                raise ValueError(f"选项类型错误 {key}")
            values = value if multi else [value]
            if len(set(values)) != len(values) or any(v not in cases for v in values):
                raise ValueError(f"选项取值无效 {key}")
            if visible:
                if key in active:
                    raise ValueError(f"选项重复 {key}")
                active[key] = [cases[v]["label"] for v in values]
            for name, case in cases.items():
                if multi and case.get("option"):
                    raise ValueError(f"MXU 不支持多选项嵌套 {key}")
                walk(case.get("option", []), (*chain, key), visible and name in values)

    walk(task.get("option", []))
    if extra := selected.keys() - active.keys():
        raise ValueError(f"未激活的选项 {sorted(extra)}")
    return active


def group_tasks(pi, translations, nodes, notes):
    groups = read_unique((g["name"], []) for g in pi["group"])
    # MXU AddTaskPanel 为三个内置区域生成固定 id，重名会令折叠按钮指向多个区域。
    if reserved := groups.keys() & {"ungrouped", "special", "pretask"}:
        raise ValueError(f"分组与 MXU 内置区域重名 {sorted(reserved)}")
    names, entries = set(), set()
    for task in pi["task"]:
        name, entry, group = task["name"], task["entry"], task.get("group", [])
        if len(group) != 1 or group[0] not in groups:
            raise ValueError(f"{name} 须且仅须归入一个已声明分组")
        if name in names or entry in entries:
            raise ValueError(f"重复的任务名或 Pipeline 入口 {name} / {entry}")
        if entry not in nodes:
            raise ValueError(f"缺少 Pipeline 入口 {entry}")
        names.add(name)
        entries.add(entry)
        icons = {catalog[task["label"][1:]].split(" ", 1)[0] for catalog in translations.values()}
        icon = next(iter(icons)).removesuffix("\ufe0f")
        if len(icons) != 1 or len(icon) != 1 or unicodedata.category(icon) != "So":
            raise ValueError(f"{entry} 五语 Emoji 不一致或缺失")
        groups[group[0]].append(task)
    if not groups or not all(groups.values()):
        raise ValueError("存在空分组")
    if set(notes) != entries or any(not note.strip() for note in notes.values()):
        raise ValueError(f"验收范围与入口不符 {sorted(entries ^ notes.keys())}")
    return groups

def cell(value):
    return value.replace("|", r"\|").replace("\n", "<br>")


def render():
    # 打包时只复用选项解析，生成源码行号才需要加载模板检查器。
    if __package__:
        from .validate_refs import collect_nodes
    else:
        from validate_refs import collect_nodes

    pi = jsonc.loads((ASSETS / "interface.json").read_text(encoding="utf-8"), object_pairs_hook=read_unique)
    translations = validate(ASSETS, pi)
    labels = translations["zh_cn"]
    notes = json.loads(NOTES.read_text(encoding="utf-8"), object_pairs_hook=read_unique)
    nodes, duplicates, *_ = collect_nodes(ASSETS / "resource/base")
    if duplicates:
        raise ValueError(f"重复节点 {duplicates[0]}")
    groups = group_tasks(pi, translations, nodes, notes)

    def link(key):
        file, line = nodes[key]
        return f"[`{key}`](../../assets/{file.relative_to(ASSETS).as_posix()}#L{line})"

    def tr(value):
        return cell(labels[value[1:]])

    def defaults(task):
        settings = []
        for key, picked in task_options(pi, task).items():
            option = pi["option"][key]
            if option["type"] == "checkbox":
                display = "、".join(tr(v) for v in picked) or "未选择"
            elif option["type"] == "input":
                display = " / ".join(picked)
            else:
                display = tr(picked[0])
            settings.append(tr(option["label"]) + " · " + display)
        return "<br>".join(settings) or "—"

    rows = [
        "# MAAXXL 功能清单",
        "",
        f"「添加任务」有 **{len(groups)} 组、{len(pi['task'])} 个独立入口**。下表按客户端顺序排列，点击入口可查看 Pipeline 源码。",
        "默认值适用于新添加的任务，升级后请在运行旧队列前重新核对任务与资源消耗。仅支持 9∶16 竖屏。",
        "",
        "**运行前先检查消耗。** 每日市集单独添加时默认开启金币和折扣购买，折扣可能消耗虹石。只要免费品请关闭两项。",
        "打工市集默认用贴纸换金酒铃和虹石。碎片市集默认买 M、L、XL。连续刷取即使货架上没有目标也会消耗券，请先看[市集设置](markets.md)。",
        "自动抽取 XP 卡默认可用完紫券。复刷默认批量速通。缺票时体力和挑战次数都足够才转逐场，手填总场数仍生效。各素材任务最多 3 场。",
        "",
        "实测指官服设备上的记录，回放指由框架在离线控制器上执行。仅核价或预览的分支没有实际提交。"
        "测试范围与复核方式见[开发指南](development.md)。",
    ]
    for group in pi["group"]:
        tasks = groups[group["name"]]
        rows.extend(["", f"## {tr(group['label'])}（{len(tasks)}）", "",
                     "| 功能和入口 | 执行内容 | 选项默认值 | 已验证范围 |", "| --- | --- | --- | --- |"])
        for task in tasks:
            key = task["entry"]
            rows.append(f"| **{tr(task['label'])}**<br>{link(key)} | {tr(task['description'])} "
                        f"| {defaults(task)} | {cell(notes[key])} |")
    rows.extend(["", "## 共用模块", "", "以下节点由上面的入口调用，任务列表不会重复显示。", ""])
    rows.extend(f"- {desc} {link(key)}" for key, desc in COMMON.items())
    rows.extend(["", "## 旧队列迁移", "",
                 "本地打包保留原配置。**首次启动前请备份原配置。** MXU 2.5.3 加载时会过滤失效的任务名和选项，"
               "同名任务会保留有效设置并补入新默认值。旧版的单场限制和仅预览可能失效，用药开关仍可能开启。", "",
               "可以先做[只读队列检查](development.md#检查旧队列)，再按下表处理改名和合并。",
                 "",
                 "| 旧功能 | 新版操作 |", "| --- | --- |",
                 "| 体力与免费单抽 | 分别添加领取体力、每日免费单抽，直接查看游戏状态。旧的复查开关已移除 |",
                 "| 每日、每周、里程碑、活动任务、商城月卡 | 队尾仅添加一次「领取奖励」。只领取已激活月卡，不续购。通行证尚未开放，暂未接入 |",
                 "| 刷关前领取每日任务奖励 | 可单独添加「领取每日任务体力」。日活满 20 可领 20 体力，游戏会合领已解锁的后续宝箱 |",
                 "| 按需补日活、检查日周活跃度 | 不再自动补任务。进度检查仅用于内部诊断 |",
                 "| 领取打工产出、打工派遣 | 自动打工在列表内先领奖。默认每日两班，上一班未结束只收报酬。固定 1～6 项按在岗总数补缺，只有全打工可选官方一键 |",
                 "| 公会每日奖励 | 显示名改为公会每日任务，沿用旧队列标识。现在会消耗许愿星，新增碎片需手选 |",
                 "| 打工市集、培欲日常 | 改为打工市集购物、日常培欲。自动抽取 XP 卡须先打开目标舱室 |",
                 "| 碎片市集的 XXL 选择 | 请在购物和刷碎片任务中分别重新勾选角色图标。普通品质和保留量继续生效 |",
                 "| 普通或困难主线刷取 | 添加主线刷取，选择难度和选关方式。默认普通、自动选三星、用当前体力 |",
                 "| 观光工坊、健身中心 | 改为日常观光工坊、日常健身中心。启动即执行，最多各 3 场 |",
                 "| 准备页出击、全能试炼预览 | 连续推关从准备页执行。全能试炼推关可从主页按区域进入，或沿用当前列表、准备页。推关不设场次上限 |",
                 "| 秘境探险星级奖励、回到主页 | 并入相关流程。秘境结束会检查星箱并输出楼层记录 |",
                 "", "目录由 [PI](../../assets/interface.json) 和[验收说明](../../tools/catalog/validation.json)生成。"
                 "更新后运行 `.venv/Scripts/python.exe tools/pipeline_catalog.py --write`。", ""])
    return "\n".join(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = render()
    if args.write:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_text(text, encoding="utf-8", newline="\n")
    elif not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != text:
        raise SystemExit("功能清单已过期，请运行 tools/pipeline_catalog.py --write")
    print("Pipeline 入口、分组、默认选项与功能清单一致")


if __name__ == "__main__":
    main()

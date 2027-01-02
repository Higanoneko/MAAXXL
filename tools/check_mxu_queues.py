"""只读核对 MXU 2.5.3 的旧队列。输出任务位置和变更提示，不改配置或启动程序。"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re

import jsonc

ROOT = Path(__file__).resolve().parents[1]

# 仅允许 PI 名和这些已知的历史名出现在报告里。不回显昵称、设备、备注或自定义选项。
RETIRED = {
    "领取每日任务": "队尾只加一次「领取奖励」，不再补日活。刷关前可单独加「领取每日任务体力」。",
    **dict.fromkeys(("领取每周任务", "领取里程碑", "领取活动任务", "领取商城月卡"),
                    "已并入「领取奖励」。整条队列只需在结尾添加一次。"),
    "领取打工产出": "已并入自动打工。队列中已有自动打工时无需再添加。",
    "打工派遣": "改用自动打工。领取后按在岗总数补派。",
    "打工市集": "按需重新添加打工市集购物，核对打工代币兑换开关。",
    "培欲日常": "改用日常培欲。只想收取时明确选「只领取」。",
    "体力与单抽（跳过已确认）": "分别添加领取体力和每日免费单抽，执行时以游戏页面为准。",
    "体力与免费单抽": "改为领取体力、每日免费单抽两个独立任务。",
    "检查日周进度": "进度检查已内置，无需再加。",
    "检查日周活跃度": "进度检查已内置，无需再加。",
    "领取秘境星级奖励": "星级宝箱已并入秘境探险推关。单领与连续推关的消耗不同。",
    "秘境探险星级奖励": "星级宝箱已并入秘境探险推关。",
    "普通主线刷取": "改用主线刷取，重新选难度、章节和关卡。启动会出击。",
    "困难主线刷取": "改用主线刷取并选困难。会占用关卡次数。",
    "观光工坊": "日常观光工坊会出击，最多三场。只想预览时不要添加。",
    "健身中心": "日常健身中心会出击，最多三场。只想预览时不要添加。",
    "全能试炼检查与预览": "预览已删除。全能试炼推关可从主页进入所选区域并沿用一队出击。",
    "全能试炼预览": "预览已删除。全能试炼推关会出击。",
    "从战斗准备页出击": "改用连续推关，从准备页开始。旧场次上限不再生效。",
    "返回主页": "已并入常规任务。指定起点的任务仍需先打开对应页面。",
    "回到主页": "已并入常规任务，无需再加。",
}
PUSH = {
    "普通主线推图": "主线场次上限", "活动推图": "活动推图场次上限",
    "秘境探险推关": "秘境推关上限", "全能试炼推关": "试炼推关场次",
    "集结之塔推关": "集结之塔场次", "连续推关": "准备页场次上限",
}
FARM = {
    "从准备页刷取同一关": "同关刷取场次上限", "每日活动关卡刷取": "活动刷取场次上限",
    "主线刷取": "主线复刷场次",
}


@dataclass(frozen=True)
class Finding:
    queue: int
    position: int
    name: str
    enabled: bool
    kind: str
    message: str


def _switch(values, key, options):
    value = values.get(key)
    if isinstance(value, dict) and value.get("type") == "switch" and type(value.get("value")) is bool:
        return value["value"]
    return options[key].get("default_case") == "Yes"


def _old_limit(values, key):
    value = values.get(key)
    case = value.get("caseName") if isinstance(value, dict) else None
    if isinstance(case, str) and (case in {"仅预览", "不限场次", "检查后返回"}
                                or re.fullmatch(r"[1-9][0-9]{0,4} 场", case)):
        return f"原设置为「{case}」。"
    return ""


def _changes(name, values, options):
    """只识别本次升级的已知变化，不尝试把旧预览转换为会提交的任务。"""
    if name in RETIRED:
        key = {"从战斗准备页出击": "准备页场次上限", "普通主线刷取": "主线复刷场次"}.get(name)
        return "旧入口", (_old_limit(values, key) if key else "") + RETIRED[name]
    if key := PUSH.get(name):
        note = _old_limit(values, key) + "新版不再限制推关场数。" if key in values else ""
        if note and name == "集结之塔推关":
            note += "旧预览已失效。设好两队并进场退出一次后才可使用。"
        if name in {"普通主线推图", "活动推图", "连续推关"} and _switch(values, "是否使用体力药剂推关", options):
            order = options["体力药剂顺序"]
            saved = values.get("体力药剂顺序")
            choice = saved.get("caseName") if isinstance(saved, dict) and saved.get("type") == "select" else None
            if choice not in [case["name"] for case in order["cases"]]:
                choice = order["default_case"]
            note += f"已开启用药，当前为「{choice}」，可能持续使用库存药剂。确认前可手动换药。"
        if note:
            return "先核对", note
    if (key := FARM.get(name)) and key in values:
        note = _old_limit(values, key)
        if "刷取限制" not in values:
            note += "默认刷到当前体力不足，速通票用完改为逐场。限场请手填。"
        else:
            note += "旧场数选项已删除，请按新版刷取限制核对。"
        return "先核对", note
    if name == "自动打工":
        if "派遣上限" in values:
            return "已调整", "旧派遣上限已移除。默认分两班，每班普通 5 项、商务护照 6 项。上一班未结束只收报酬，固定数量按在岗总数补差。"
        if "一键打工" in values:
            limit = values.get("派遣数量")
            case = limit.get("caseName") if isinstance(limit, dict) else None
            label = case if isinstance(case, str) and re.fullmatch(r"在岗 [1-6] 项", case) else None
            note = f"原定额「{label}」保留。" if label else "请核对派遣数量，默认是列表上限的一半。"
            return "已调整", note + "旧一键开关已移除，定额默认逐项优化并验绿。仅「全打工」可用官方一键。"
    if name == "公会每日奖励":
        return "先核对", "现显示为「公会每日任务」。会消耗许愿星，捐赠许愿池顶部公会卡和准备中的密室。"
    if name == "自动抽取XP卡" and "XP卡房间" in values:
        note = "改为从当前舱室开始。不会选舱或回主页。"
        if _switch(values, "XP卡用券兑换", options):
            note += "用券已开启，可能用尽紫券。"
        return "先核对", note
    if name in {"领取体力", "每日免费单抽"} and "重新检查已记录项目" in values:
        return "已调整", "复查开关已移除。每次按当前柜台或常驻单抽价格判断，不再读取本机记录。"
    if name == "打工市集购物" and _switch(values, "兑换打工商品", options):
        return "先核对", "兑换开启，默认用好宝宝贴纸购买金酒铃和虹石。仅浏览请关闭兑换。"
    if name == "自动赠送许愿池碎片":
        return "先核对", "给其他会员赠送三色许愿星，可能用完库存。需要预留日常用星时请勿启用。"
    if name == "密室逃脱自动探图":
        return "先核对", "请核对每次运行的逃脱能量上限。开图每格 5 点，只打 10 点喽啰。"
    if name == "商城限时金酒铃购物":
        selected = values.get("限时金酒铃礼包", {})
        if isinstance(selected, dict) and selected.get("type") == "checkbox":
            prices = selected.get("caseNames")
            if isinstance(prices, list) and any(p in prices for p in ("300", "400")):
                return "先核对", "已选付费礼包。300 和 400 虹石两档合计最多消耗 700 虹石。"
    if name == "活动市集自动购买":
        return "先核对", "按清单购买，当前档未买完时不降档。默认买齐特殊商品后单向兑换余币，留币请关闭兑换。"
    if name in {"碎片市集购物", "碎片市集刷碎片"} and {"XXL碎片选择", "XXL碎片", "XXL搜索名单"}.intersection(values):
        note = "旧版 XXL 选择不会沿用。请在任务内重新勾选角色图标。只买 XXL 请取消普通碎片。"
        if name == "碎片市集刷碎片":
            note += "请核对刷新券和精华保留量。"
        return "先核对", note
    if name in {"碎片市集刷碎片", "每日市集刷商品"}:
        return "先核对", "即使当前货架没有目标也会用券刷新，请先检查购买名单、券和货币保留量。"
    if name == "每日市集购物":
        if _switch(values, "购买打折商品", options):
            return "先核对", "打折购买开启，可能使用虹石。只收免费品请关闭打折和金币购买。"
        if _switch(values, "购买金币商品", options):
            return "先核对", "金币购买开启。只收免费品请关闭金币购买。"
    return None


def review(config: dict, pi: dict) -> tuple[Finding, ...]:
    if not isinstance(config, dict) or not isinstance(config.get("instances"), list):
        raise ValueError("缺少 MXU 实例列表")
    names = {t["name"] for t in pi["task"]}
    known = names | RETIRED.keys()
    results = []
    for queue, instance in enumerate(config["instances"], 1):
        if not isinstance(instance, dict) or not isinstance(instance.get("tasks"), list):
            raise ValueError(f"队列 {queue} 缺少任务列表")
        for index, row in enumerate(instance["tasks"], 1):
            if not isinstance(row, dict) or not isinstance(row.get("taskName"), str):
                raise ValueError(f"队列 {queue} 第 {index} 项缺少任务名")
            name = row["taskName"]
            if name not in known:
                continue  # MXU 自身的特殊任务或其他项目自定义项
            values = row.get("optionValues", {})
            if not isinstance(values, dict):
                raise ValueError(f"队列 {queue} 第 {index} 项选项格式不符")
            if name in RETIRED and name in names:
                continue
            item = _changes(name, values, pi["option"])
            if item:
                results.append(Finding(queue, index, name, row.get("enabled") is True, *item))
    return tuple(results)


def render(config: dict, pi: dict) -> str:
    notes = review(config, pi)
    removed = sum(n.kind == "旧入口" for n in notes)
    check = sum(n.kind == "先核对" for n in notes)
    lines = [
        "# MAAXXL · MXU 旧队列检查", "",
        f"共 {len(config['instances'])} 条队列，发现 {removed} 个旧入口、{check} 项消耗或起点需要核对。",
        "按配置保存时的顺序编号，从 1 开始。启用列取保存值，切换控制器后可能不同。",
        "只检查本次升级涉及的已知变化，不运行游戏，不修改任务或个人配置。", "",
        "MXU 2.5.3 加载时会过滤失效的任务名和旧选项。同名任务的有效配置会保留，缺失项按新版默认值补齐。",
        "**先核对场次、用药、购买、用券、打工和公会捐赠，再运行旧队列。** 仅预览的设置不会让新任务停在预览页。",
    ]
    for i in range(1, len(config["instances"]) + 1):
        rows = [n for n in notes if n.queue == i]
        lines.extend(["", f"## 队列 {i}", ""])
        resource = config["instances"][i - 1].get("resourceName")
        stale = bool(resource) and resource != "官服"
        if stale:
            lines.extend(["**资源已失效。** XXL 仅有官服。打开旧队列后请核实已选「官服」，再运行任务。", ""])
        if not rows:
            if not stale:
                lines.append("没有发现本次升级涉及的已知变更。")
            continue
        lines += ["| 位置 | 任务 | 启用 | 类型 | 建议 |", "| --- | --- | --- | --- | --- |"]
        for n in rows:
            lines.append(f"| {n.position} | {n.name} | {'是' if n.enabled else '否'} | {n.kind} | {n.message} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path, help="原始 config/mxu-MAAXXL.json 或其备份")
    parser.add_argument("--interface", type=Path, default=ROOT / "assets/interface.json")
    parser.add_argument("--out", type=Path, help="新建 Markdown 文件。默认打印，拒绝覆盖旧文件。")
    args = parser.parse_args()
    try:
        config = json.loads(args.config.read_text(encoding="utf-8-sig"))
        pi = jsonc.loads(args.interface.read_text(encoding="utf-8-sig"))
        rendered = render(config, pi)
        if args.out:
            if args.out.suffix.lower() != ".md":
                parser.error("报告必须另存为 .md")
            with args.out.open("x", encoding="utf-8", newline="\n") as output:
                output.write(rendered)
        else:
            print(rendered, end="")
    except (ValueError, OSError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

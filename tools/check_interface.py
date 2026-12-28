"""核对 PI 任务、预设、选项、Pipeline 覆盖和两份市集商品池。

用 `json-with-comments`（安装名 `jsonc`，见 `tools/requirements.txt`）解析——它认得 `//`
注释且**不会**把字符串里的 `//`（如 `https://…`）当注释，手写正则做不到这一点。
"""

import json
from pathlib import Path

import jsonc
from check_interface_i18n import validate as validate_client_languages
from pipeline_catalog import task_options
from replay_preset import review_claims, review_materials
from pi_input import input_patch
from sync_recognition_i18n import sync
from quests.audit import titles
from validate_refs import collect_nodes, iter_refs

ROOT = Path(__file__).resolve().parents[1]

interface = jsonc.loads((ROOT / "assets" / "interface.json").read_text(encoding="utf-8"))
translations = validate_client_languages(pi=interface)
print("客户端五语", {key: len(texts) for key, texts in translations.items()})
pipeline = json.loads(
    (ROOT / "assets" / "resource" / "base" / "pipeline" / "market" / "daily.json").read_text(
        encoding="utf-8"
    )
)
attach = pipeline["DailyMarketConfig"]["attach"]
pool = attach["pool"]

print("tasks:", [task["name"] for task in interface["task"]])
tasks = {task["name"]: task for task in interface["task"]}
daily = next(task for task in tasks.values() if task["entry"] == "DailyMarket")
print("每日市集的 option:", daily["option"])
print("option 顺序:", list(interface["option"]))
print()

ok = True
case_names = {
    key: [case["name"] for case in interface["option"][key]["cases"]]
    for key in ("打折商品", "金币商品")
}
ok = set(pool) == set().union(*(set(names) for names in case_names.values()))
print("商品池等于两份名单的并集：", ok)

# 总开关（用户 2026-09-20 定稿）：每一类一个 switch，关掉就整类不买，名单原样保留。
# 「免费必买」**不提供开关**——它是白拿的，关掉没有意义。
for key, field in (("购买打折商品", "buy_discount"), ("购买金币商品", "buy_coin")):
    option = interface["option"].get(key)
    if option is None:
        print(f"{key}: ✗ 不存在")
        ok = False
        continue
    cases = {case["name"]: case["pipeline_override"]["DailyMarketConfig"]["attach"] for case in option["cases"]}
    checks = {
        "type 是 switch": option.get("type") == "switch",
        "两个 case（Yes / No）": set(cases) == {"Yes", "No"},
        "Yes 写 True": cases.get("Yes") == {field: True},
        "No 写 False": cases.get("No") == {field: False},
        "default_case 合法": option.get("default_case") in ("Yes", "No"),
        # 默认必须与载体节点里的初值一致，否则「没动过这个开关」和「选过默认项」会给出
        # 不同的结果（attach 是浅合并，两处都得写对）。
        "默认与 attach 一致": (option.get("default_case") == "Yes") == bool(attach[field]),
        "在 task 的 option 里": key in daily["option"],
    }
    print(f"{key}: type={option.get('type')} default={option.get('default_case')}")
    for label, value in checks.items():
        print(f"   {label}：{value}")
        ok = ok and value

print()
for key, field, prefix in (
    ("打折商品", "discount_pick", "discount"),
    ("金币商品", "coin_pick", "coin"),
):
    option = interface["option"][key]
    names = [case["name"] for case in option["cases"]]
    default = option["default_case"]
    missing = [name for name in default if name not in names]
    checks = {
        "cases 是池的有序子集": names == [name for name in pool if name in names],
        "默认项都在池里": not missing,
        "默认项与 attach 一致": default == attach[field],
    }
    print(f"{key}: type={option['type']} cases={len(names)} default={len(default)}")
    for label, value in checks.items():
        print(f"   {label}：{value}")
        ok = ok and value
    if missing:
        print(f"   缺 case 的默认项：{missing}")

    for case in option["cases"]:
        override = case["pipeline_override"]["DailyMarketConfig"]["attach"]
        expected = {f"pick_{prefix}_{case['name']}": True}
        if override != expected:
            print(f"   ✗ {case['name']} 的 override 不是只写自己的键：{override}")
            ok = False

errors = []
work = json.loads((ROOT / "assets/resource/base/pipeline/market/work.json").read_text(
    encoding="utf-8"
))["WorkMarketConfig"]["attach"]
work_list = interface["option"]["打工商品"]
work_switch = interface["option"]["兑换打工商品"]
work_task = next(task for task in tasks.values() if task["entry"] == "WorkMarket")
if set(work_task["option"]) != {"打工商品", "兑换打工商品"}:
    errors.append("打工市集选项未完整绑定")
if work_list["default_case"] != work["work_pick"] or work["work_pick"] != ["金酒铃", "虹石"]:
    errors.append("打工商品预选名单不符")
if work_switch["default_case"] != "No" or work["buy_work"] is not False:
    errors.append("打工兑换开关默认应关闭")
for group in ("打折商品", "金币商品", "打工商品"):
    for case in interface["option"][group]["cases"]:
        path = (ROOT / "assets" / case.get("icon", "")).resolve()
        if path.parent != (ROOT / "assets/resource/base/image/market/items").resolve() or not path.is_file():
            errors.append(f"{group} {case['name']} 商品图标路径错误")
if [item["name"] for item in work_list["cases"]] != work["pool"]:
    errors.append("打工商品名单或顺序与商品池不符")
for item in work_list["cases"]:
    override = item["pipeline_override"]["WorkMarketConfig"]["attach"]
    if len(override) != 1 or override.get(f"pick_work_{item['name']}") is not True:
        errors.append(f"打工商品 {item['name']} 未独立启用对应名称")
if {item["name"] for item in work_switch["cases"]} != {"Yes", "No"}:
    errors.append("打工兑换开关必须包含 Yes 和 No")
for item in work_switch["cases"]:
    override = item["pipeline_override"]["WorkMarketConfig"]["attach"]
    if len(override) != 1 or override.get("buy_work") is not (item["name"] == "Yes"):
        errors.append(f"打工兑换开关 {item['name']} 覆盖值错误")

# 官服是唯一资源。按实际加载路径检查任务和选项引用。
if len(tasks) != len(interface["task"]):
    errors.append("任务重名")
for key, option in interface["option"].items():
    if option["type"] == "input":
        input_patch(option)
        continue
    cases = [case["name"] for case in option["cases"]]
    values = option["default_case"]
    if not isinstance(values, list):
        values = [values]
    if len(cases) != len(set(cases)) or not set(values) <= set(cases):
        errors.append(f"{key} 选项重名或默认值无效")
for resource in interface["resource"]:
    nodes = set()
    for path in resource["path"]:
        nodes.update(collect_nodes(ROOT / "assets" / path)[0])
    for name, task in tasks.items():
        if task["entry"] not in nodes:
            errors.append(f"{resource['name']} / {name} 入口缺失")
        for node, override in task.get("pipeline_override", {}).items():
            for target in [node] + iter_refs(override.get("next")) + iter_refs(override.get("on_error")):
                if target not in nodes:
                    errors.append(f"{name} 任务覆盖引用未定义节点 {target}")
        for key in task.get("option", []):
            if key not in interface["option"]:
                errors.append(f"{name} 未定义选项 {key}")
    for key, option in interface["option"].items():
        checks = option.get("cases", []) if option["type"] != "input" else [
            {"name": "input", "pipeline_override": input_patch(option)}]
        for case in checks:
            for node, override in case.get("pipeline_override", {}).items():
                targets = [node] + iter_refs(override.get("next")) + iter_refs(override.get("on_error"))
                for target in targets:
                    if target not in nodes:
                        errors.append(f"{resource['name']} / {key} / {case['name']} 未定义节点 {target}")
for preset in interface.get("preset", []):
    for item in preset["task"]:
        task = tasks.get(item["name"])
        if not task:
            errors.append(f"{preset['name']} 未定义任务 {item['name']}")
            continue
        try:
            task_options(interface, task, item.get("option", {}))
        except (ValueError, KeyError, TypeError) as error:
            errors.append(f"{preset['name']} / {item['name']} {error}")
try:
    review_materials(interface)
    review_claims(interface)
    labels = sync()
    print(f"日周任务五语标题共 {len(titles())} 条")
    print(f"游戏识别词表已同步，共 {len(labels)} 条")
except (KeyError, ValueError, OSError) as error:
    errors.append(str(error))
for error in errors:
    print(error)
ok &= not errors
print("自洽：", ok)
raise SystemExit(0 if ok else 1)

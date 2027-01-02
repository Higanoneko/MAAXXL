"""核对 PI 任务、预设、选项、Pipeline 覆盖和各市集商品池。"""

import csv
from pathlib import Path

from check_interface_i18n import shard_role_name, validate as validate_client_languages
from pipeline_catalog import task_options
from pipeline_nodes import load_pipeline, read_json
from default_profiles import review_profiles
from reward_review import review_claims
from pi_input import input_patch
from sync_recognition_i18n import sync
from validate_refs import collect_nodes, iter_refs

ROOT = Path(__file__).resolve().parents[1]

interface = read_json(ROOT / "assets/interface.json")
translations = validate_client_languages(pi=interface)
print("客户端五语", {key: len(texts) for key, texts in translations.items()})
pipeline = load_pipeline(ROOT / "assets/resource/base/pipeline")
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
work = pipeline["WorkMarketConfig"]["attach"]
work_list = interface["option"]["打工商品"]
work_switch = interface["option"]["兑换打工商品"]
work_task = next(task for task in tasks.values() if task["entry"] == "WorkMarket")
if set(work_task["option"]) != {"打工商品", "兑换打工商品"}:
    errors.append("打工市集选项未完整绑定")
if work_list["default_case"] != work["work_pick"] or work["work_pick"] != ["金酒铃", "虹石"]:
    errors.append("打工商品预选名单不符")
if work_switch["default_case"] != "Yes" or work["buy_work"] is not True:
    errors.append("打工兑换开关默认应开启")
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

market = ROOT / "assets/resource/base/image/market"
event = pipeline["EventMarketPolicy"]["attach"]
event_task = tasks["活动市集自动购买"]
switches = {"购买活动特殊商品": "buy_special", "兑换剩余活动代币": "exchange_surplus"}
tiers = {
    "活动高价值商品": (event["pool"][:7], event["pool"][:7]),
    "活动中价值商品": (event["pool"][7:12], ["高级营养自选包", "入门营养自选包"]),
    "活动低价值商品": (event["pool"][12:-3], []),
    "活动无限商品": (["金币", "经验果冻", "回忆的古币"], []),
}
if (event_task["entry"] != "EventMarket" or event_task["option"] != [*switches, *tiers]
        or event_task["default_check"] or list(event["pool"][-3:]) != tiers["活动无限商品"][0]
        or len(set(event["pool"])) != len(event["pool"]) or set(event) != {"pool", *switches.values()}):
    errors.append("活动市集任务、独立名单或无限商品顺序不符")
for key, field in switches.items():
    option = interface["option"][key]
    if (option["type"] != "switch" or option["default_case"] != "Yes" or event[field] is not True
            or {c["name"]: c["pipeline_override"] for c in option["cases"]} != {
                name: {"EventMarketPolicy": {"attach": {field: name == "Yes"}}} for name in ("Yes", "No")}):
        errors.append(f"{key} 开关或默认值不符")
event_icons = {}
market_icons = {p.stem: p for group in ("items", "event") for p in (market / group).glob("*.png")}
for directory in (market / "items", market / "event"):
    with (directory / "items.multilingual.filtered.csv").open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            event_icons[row["name_cn"]] = market_icons.get(row["renamed_filename"])
for key, (ordered, defaults) in tiers.items():
    option = interface["option"][key]
    if (option["type"] != "checkbox" or option["default_case"] != defaults
            or [case["name"] for case in option["cases"]] != ordered):
        errors.append(f"{key} 优先级或预选不符")
    for case in option["cases"]:
        name = case["name"]
        icon = (ROOT / "assets" / case.get("icon", "")).resolve()
        if (icon != event_icons.get(name) or not icon.is_file()
                or translations["zh_cn"].get(case["label"].lstrip("$")) != name
                or case["pipeline_override"] != {"EventMarketPolicy": {"attach": {"pick_event_" + name: True}}}):
            errors.append(f"{key} {name} 图标、名称或购买授权不符")

with (market / "work_offers.csv").open(encoding="utf-8-sig", newline="") as source:
    offers = list(csv.DictReader(source))
if (set(work["pool"]) != {o["item"] for o in offers}
        or len(offers) != len({(o["item"], o["unit_price"]) for o in offers})
        or any(int(o[f]) <= 0 for o in offers for f in ("quantity", "unit_price", "weekly_limit"))):
    errors.append("打工商品规格和名单未对齐")

with (market / "fragment/items.multilingual.filtered.csv").open(encoding="utf-8-sig", newline="") as source:
    shards = list(csv.DictReader(source))
grades = interface["option"]["普通碎片"]
xxl = interface["option"]["XXL角色碎片"]
if grades["default_case"] != ["M", "L", "XL"] or xxl["default_case"] != []:
    errors.append("碎片默认清单应仅包括 M、L、XL")
if (grades["type"] != "checkbox" or xxl["type"] != "checkbox"
        or tasks["碎片市集购物"]["option"] != ["普通碎片", "XXL角色碎片"]):
    errors.append("碎片选购应直接显示普通品质与 XXL 角色图标多选")
if [case["name"] for case in xxl["cases"]] != [s["id"] for s in shards if s["tier"] == "XXL"]:
    errors.append("XXL 可选项与图鉴碎片不符")
by_id = {row["id"]: row for row in shards}
if len(by_id) != len(shards):
    errors.append("碎片编号重复")
for tier in grades["cases"]:
    if tier["pipeline_override"] != {"EssenceMarketConfig": {"attach": {"pick_tier_" + tier["name"]: True}}}:
        errors.append(f"普通碎片品质授权错误 {tier['name']}")
for case in xxl["cases"]:
    ident = case["name"]
    if ident not in by_id:
        errors.append(f"未知碎片编号 {ident}")
        continue
    row = by_id[ident]
    if case["label"] != f"$shard.{ident}":
        errors.append(f"XXL 角色翻译键与编号不一致 {ident}")
    for lang, texts in translations.items():
        if texts.get(f"shard.{ident}") != shard_role_name(row, lang):
            errors.append(f"{lang} 角色名称和碎片购买编号不一致 {ident}")
    icon = (ROOT / "assets" / case["icon"]).resolve()
    if (case["pipeline_override"] != {"EssenceMarketConfig": {"attach": {"pick_shard_" + ident: True}}}
            or icon.parent != (market / "fragment/xxl").resolve() or not icon.is_file()
            or icon.stem != row.get("renamed_filename")):
        errors.append(f"XXL 碎片授权或图标错误 {ident}")
for entry, opt, tickets, money in (("DailyMarketRefresh", "每日市集保留量", 50, 500),
                                   ("EssenceMarketRefresh", "碎片保留量", 10, 10000)):
    defaults = {"ticket_reserve": tickets, "balance_reserve": money}
    if (pipeline[entry]["attach"] != defaults or
            input_patch(interface["option"][opt]) != {entry: {"attach": defaults}}):
        errors.append(f"{entry} 保留量不符")
    base, loop = (next(t for t in tasks.values() if t["entry"] == key)
                  for key in (entry.removesuffix("Refresh"), entry))
    if loop["option"] != [*base["option"], opt]:
        errors.append(f"{entry} 未复用单轮购物选项")

# 限时礼包按档位独立授权，未选的检查入口与支付节点都必须保持关闭。
packs = interface["option"]["限时金酒铃礼包"]
prices = ["0", "300", "400"]
if (packs["type"] != "checkbox" or packs["default_case"] != ["0"]
        or [case["name"] for case in packs["cases"]] != prices):
    errors.append("商城限时金酒铃礼包只能提供三个虹石档，默认仅 0 档")
for case in packs["cases"]:
    gates = {prefix + case["name"]: {"enabled": True} for prefix in ("BellCheck", "BellPay")}
    if case["pipeline_override"] != gates or any(pipeline[k].get("enabled", True) for k in gates):
        errors.append(f"限时金酒铃授权与档位不符 {case['name']}")
escape = interface["option"]["密室逃脱能量上限"]
if (pipeline["GuildExplore"]["attach"] != {"energy_limit": 50}
        or input_patch(escape) != {"GuildExplore": {"attach": {"energy_limit": 50}}}
        or input_patch(escape, {"energy": "0"}) != {"GuildExplore": {"attach": {"energy_limit": 0}}}):
    errors.append("密室探图能量应默认 50 点，允许设为 0 点只领取免费道具")
for name, entry, opts, group in (("商城限时金酒铃购物", "BellShop", ["限时金酒铃礼包"], "work_market"),
                                  ("密室逃脱自动探图", "GuildExplore", ["密室逃脱能量上限"], "special_features"),
                                  ("自动赠送许愿池碎片", "GuildGiveWishes", [], "special_features")):
    task = tasks[name]
    if (task["entry"] != entry or task.get("option", []) != opts or task.get("pipeline_override")
            or task.get("default_check") is not False or task["group"] != [group]):
        errors.append(f"{name} 的入口、分组或默认设置不符")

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
    review_profiles(interface)
    review_claims(interface)
    labels = sync()
    print(f"游戏识别词表已同步，共 {len(labels)} 条")
except (KeyError, ValueError, OSError) as error:
    errors.append(str(error))
for error in errors:
    print(error)
ok &= not errors
print("自洽：", ok)
raise SystemExit(0 if ok else 1)

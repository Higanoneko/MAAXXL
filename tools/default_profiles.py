"""核对首次启动的四个队列。客户端使用 PI 预设，不随包分发个人配置。"""

MATERIALS = ("日常观光工坊", "日常健身中心")
DAILY_START = ("启动与登录", "领取邮件", "每日免费单抽", "日常培欲", "领取体力", "领取每日任务体力")
DAILY_END = ("每日活动关卡刷取", "自动打工", "公会每日奖励", "每日市集购物", "打工市集购物",
             "碎片市集购物", "领取奖励", "关闭游戏")
OPTIONAL = ("商城限时金酒铃购物", "自动赠送许愿池碎片", "密室逃脱自动探图")
PROFILES = {
    "日常": (*DAILY_START, *MATERIALS, *DAILY_END),
    "日常Lite": (*DAILY_START, *DAILY_END),
    "推图": ("秘境探险推关", "全能试炼推关", "集结之塔推关", "普通主线推图", "活动推图", "连续推关"),
    "特殊功能": ("自动抽取XP卡", "碎片市集刷碎片", "每日市集刷商品", "活动市集自动购买", *OPTIONAL),
}


def review_profiles(pi: dict) -> None:
    """仅日常队尾覆盖关闭模拟器。其余选项继承单项默认值。"""
    if [p["name"] for p in pi["preset"]] != list(PROFILES):
        raise ValueError("默认配置名称或顺序不符")
    tasks = {t["name"]: t for t in pi["task"]}
    for profile in pi["preset"]:
        name = profile["name"]
        if tuple(t["name"] for t in profile["task"]) != PROFILES[name]:
            raise ValueError(f"{name} 的任务或顺序不符")
        for step in profile["task"]:
            key = step["name"]
            override = {"关闭模拟器": "Yes"} if key == "关闭游戏" else {}
            expected_enabled = key not in OPTIONAL
            if (key not in tasks or step.get("enabled", True) is not expected_enabled
                    or step.get("option", {}) != override
                    or step.keys() - {"name", "enabled", "option"}):
                raise ValueError(f"{name} / {key} 的勾选或任务设置不符")
    for key, entry, category in zip(MATERIALS, ("BattleWorkshopPreview", "BattleGymPreview"), ("工坊", "健身")):
        task = tasks[key]
        if (task["entry"] != entry or task["default_check"] is not False or task.get("pipeline_override")
                or set(task["option"]) != {category + "分类", "日常通关方式", "素材刷取限制"}):
            raise ValueError(f"{key} 入口或选项改变")

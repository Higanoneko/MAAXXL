"""核对两个领奖入口的路由和可执行动作，供预设与打包前检查共用。"""

PHASES = ("QuestDaily", "QuestWeekly", "QuestMilestones", "MonthPass", "QuestEvent")
ENERGY_ANCHORS = {
    "QuestCheckFirst": "QuestEnergyAlready",
    "QuestOnlyFirst": "QuestEnergyInspect",
    "QuestFirstPaid": "QuestEnergyReceived",
}
TAB_ENDS = {
    "QuestDailyFinalClaimed", "QuestDailyFinalLocked",
    "QuestWeeklyFinalClaimed", "QuestWeeklyFinalLocked", "QuestActivityUnverified",
}
ANCHORS = {
    "QuestDailyEnergy": ENERGY_ANCHORS,
    "QuestRegularRewards": {"QuestStayOnTabs": "QuestTabComplete"},
    "PassUpperClaim": {"PassReturn": "PassUpperAfter"},
    "PassLowerClaim": {"PassReturn": "PassLowerAfter"},
}
ANCHOR_READERS = {
    "QuestDailyInspect": "[Anchor]QuestCheckFirst",
    "QuestDailyDone": "[Anchor]QuestOnlyFirst",
    "QuestDailyChest20Confirmed": "[Anchor]QuestFirstPaid",
    "PassReceipt": "[Anchor]PassReturn",
    "QuestCloseReward": "[Anchor]QuestAfterClaim",
    **dict.fromkeys(TAB_ENDS, "[Anchor]QuestStayOnTabs"),
}


def check_rewards(nodes: dict) -> None:
    """跳回、回执和商城按钮都要核实。不能把续购、未激活或无红标当成可领。"""
    def check(name, **fields):
        node = nodes[name]
        if any(node.get(key) != value for key, value in fields.items()) or "on_error" in node:
            raise ValueError(f"{name} 的领奖条件或流程已变化")

    def guard(name, *parts, box=0, **fields):
        check(name, recognition={"type": "And", "param": {"all_of": list(parts), "box_index": box}}, **fields)

    for name, anchors in ANCHORS.items():
        check(name, anchor=anchors)
    for name, anchor in ANCHOR_READERS.items():
        if nodes[name]["next"][:1] != [anchor]:
            raise ValueError(f"{name} 的领奖锚点已变化")
    check("QuestRewards", next=["[JumpBack]TaskStartHome", "[JumpBack]QuestRegularRewards",
                                "[JumpBack]MonthPass", "QuestEvent"])
    check("QuestRegularRewards", max_hit=1, next=["[JumpBack]QuestDaily", "[JumpBack]QuestWeekly", "QuestMilestones"])
    for name in ("QuestDaily", "QuestWeekly", "MonthPass"):
        check(name, max_hit=1)
    for name in TAB_ENDS:
        check(name, next=["[Anchor]QuestStayOnTabs", "CheckHomepage_Template"])
    if nodes["QuestTabComplete"].get("next"):
        raise ValueError("结束页签后不能额外跳转")
    check("QuestDailyEnergy", next=["[JumpBack]TaskStartHome", "QuestDaily"])
    check("QuestEnergyInspect", next=["QuestDailyChest20", "QuestEnergyAlready", "QuestEnergyBelow"])
    guard("QuestEnergyAlready", "QuestDailyInspect", "QuestChest1Plain", next=["CheckHomepage_Template"])
    guard("QuestEnergyBelow", "QuestDailyQuiet", "QuestChest1Locked", next=["CheckHomepage_Template"])
    guard("QuestEnergyReceived", "QuestDailyChest20Confirmed", next=["CheckHomepage_Template"])
    guard("QuestDailyChest20", "QuestDailyPending", "QuestChest1Icon", "QuestChest1Glow",
          max_hit=1, next=["QuestDailyChest20Reward"])
    guard("QuestDailyChest20Confirmed", "QuestDailyDone", "QuestChest1Plain",
          next=["[Anchor]QuestFirstPaid", "QuestDailyDone"])
    guard("QuestDailyChest20Reward", "RewardPopupVisible_Template",
          next=["[JumpBack]QuestDailyChestClose", "QuestDailyChest20Confirmed"])

    guard("PassMallOpen", "AtHomepage_Template", "PassMall", box=1, max_hit=2)
    guard("PassStore", "PassCart", "NavBack")
    guard("PassTab", "PassStore", "PassMonth", box=1, max_hit=2)
    guard("PassPage", "PassStore", "PassMonthSelected", box=1,
          next=["PassBothDone", "PassUpperClaim", "PassLowerClaim", "PassRecheck"])
    guard("PassReceipt", "RewardPopupVisible_Template", next=["[Anchor]PassReturn"], max_hit=2)
    guard("PassBothDone", "PassUpperGot", "PassLowerGot", next=["CheckHomepage_Template"])
    check("PassNoAlerts", inverse=True, recognition={"type": "Or", "param": {
        "any_of": ["PassMonthAlert", "PassUpperAlert", "PassLowerAlert"]}}, next=["PassExit"])
    for prefix, y, tick in (("PassUpper", 648, [308, 643, 39, 36]), ("PassLower", 1003, [345, 998, 39, 36])):
        base = ("PassPage", prefix + "Graphic", prefix + "Info", prefix + "Clock")
        guard(prefix + "Active", *base, prefix + "Reward")
        guard(prefix + "Claim", prefix + "Active", prefix + "Alert", prefix + "Gold", prefix + "Label",
              box=2, max_hit=1, next=["PassReceipt"])
        guard(prefix + "After", prefix + "Got", next=["PassPage"])
        guard(prefix + "Got", *base, prefix + "Tick", prefix + "Gray", box=4)
        check(prefix + "Alert", recognition={"type": "TemplateMatch", "param": {
            "template": ["have_notice.png"], "roi": [565, y - 26, 50, 52], "method": 10001,
            "threshold": 0.71, "green_mask": True}})
        for kind, roi, low, high, count in (
            ("Gold", [435, y, 154, 46], [227, 203, 44], [255, 245, 90], 4900),
            ("Gray", [435, y, 154, 46], [110, 107, 106], [150, 145, 143], 4450),
            ("Tick", tick, [228, 223, 212], [255, 255, 255], 238),
        ):
            check(prefix + kind, recognition={"type": "ColorMatch", "param": {
                "roi": roi, "lower": low, "upper": high, "count": count, "connected": False, "method": 4}})
        check(prefix + "Label", recognition={"type": "Or", "param": {
            "any_of": [prefix + "LabelBase", prefix + "LabelKorean"]}})
        for suffix, labels, extra in (
            ("Base", ["^领取$", "^領取$", "(?i)^Claim$", "^受取る$"], {}),
            ("Korean", ["^수령$"], {"model": "ko_kr"}),
        ):
            check(prefix + "Label" + suffix, recognition={"type": "OCR", "param": {
                "roi": [442, y + 2, 136, 43], "expected": labels, "threshold": 0.83,
                "only_rec": False, **extra}})

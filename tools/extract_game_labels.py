"""从本地 APK 和同一版的五语 Unity 文本包只读核对识别所需的 UI 字段。

只在开发期使用。单独安装 UnityPy，不导入游戏代码，不访问账户数据，不联网。
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile

LANGUAGES = {"zh-CN": "zh_CN", "zh-TW": "zh_TW", "en": "en_US", "ja-JP": "ja_JP", "ko-KR": "ko_KR"}
WORK_KINDS = ("fire", "water", "wood", "fighter", "guard", "healer", "support", "disrupt",
              "stars", "any", "M", "L", "XL", "XXL")
WORK_CONDITIONS = {str(n): kind for n, kind in enumerate(WORK_KINDS, 30008)}
SOURCES = {
    "initial": ("Assets/02.Data/StringTable/InitialLocalizationData/本地文字表", {
        "552": "StartupProxyMessage", "564": "RegionLoginUnavailable",
    }),
    "common": ("Assets/02.Data/StringTable/通用文字表", {
        "115": "SkipStory", "605": "StartupTimeoutMessage",
        "17009": "SessionMemoryText", "17015": "SessionDrawLabel",
        "17017": "SessionFastLabel", "17020": "SessionOutfitText", "17025": "SessionLevelText",
        "21006": "quantity", "21007": "limit", "21008": "sold_out",
        "29002": "GachaFreeText",
        "10001": "playroom", "10003": "guild", "10004": "market", "10005": "summon",
        "10006": "quests", "10007": "work", "13045": "guildQuests",
        "21000": "dailyMarket", "21003": "workMarket", "23000": "mail",
        "24000": "dailyQuests", "24001": "weeklyQuests", "24002": "eventQuests",
        "24003": "milestones", "25001": "mainStory", "25100": "fastRun",
        "25200": "challenge", "30000": "quickSend", "30007": "workRewards",
        **{key: f"WorkCondition.{kind}" for key, kind in WORK_CONDITIONS.items()},
        "33003": "BattleEventGo", "33004": "eventFirst", "33005": "eventSecond",
        "27007": "StorySkipQuestion", "27008": "StoryReplayNotice", "25009": "energyRefill",
        "100": "confirm", "101": "cancel", "104": "PassClaim", "105": "PassClaimed",
        "17002": "SessionSetup", "17004": "SessionBusy", "17008": "SessionRemoveWarning",
        "17010": "SessionCleanNotice", "17024": "SessionBondLevel",
        "22004": "MonthPass", "25101": "EventFarmBuyTitle", "29016": "SessionSelected",
    }),
    "items": ("Assets/02.Data/StringTable/Item/道具名稱表", {
        str(i): f"item.{i}" for i in (
            1, 2, 5, 10, 12, 13, 20001, 20002, *range(21001, 21009), 21013, 21016,
            30005, 30011, 30012, *range(31401, 31406), 32001, *range(32601, 32642, 10),
        )
    }),
    "modes": ("Assets/02.Data/StringTable/Stage/挑戰類型名稱表", {
        "1": "workshop", "2": "gym", "3": "trial", "4": "expedition", "5": "tower",
    }),
    "missions": ("Assets/02.Data/StringTable/Mission/任務名稱表", {
        str(base + i): f"quest.{base + i}"
        for base in (10000, 11000) for i in range(1, 16)
    }),
    "chapters": ("Assets/02.Data/StringTable/Stage/章節名稱表", {
        "禁火屬": "icefield", "全屬-2隊": "towerDuo",
        "金幣": "toys", "經驗": "jelly", "火屬": "fire", "水屬": "water", "木屬": "forest",
        "全屬": "mountain", "戰士": "arena", "守護": "dojo", "妨礙": "spin",
        "治療": "cardio", "輔助": "yoga",
    }),
}
FILENAME = re.compile(
    r"localization-remote-string_assets_(?:locale-(zh-cn|zh-tw|en|ja-jp|ko-kr))?_[a-f0-9]{32}\.bundle"
)


def bundles(index: Path) -> list[str]:
    """按清单选取当前五语和共享表。不能用修改时间推测资源版本。"""
    names = {}
    for entry in json.loads(index.read_text(encoding="utf-8-sig"))["m_InternalIds"]:
        name = entry.split("/")[-1]
        if match := FILENAME.fullmatch(name):
            lang = match.group(1)
            if lang in names and names[lang] != name:
                raise ValueError(f"语言包重复 {lang}")
            names[lang] = name
    if set(names) != {None, *(code.lower() for code in LANGUAGES)}:
        raise ValueError("索引缺少当前五语或共享数据")
    return sorted(names.values())


def translation_rows(tables, section):
    """按共享 ID 联结，忽略顺序、无关条目和没有译文的非目标项。"""
    target = SOURCES[section][1]
    keys, texts = {}, {}
    for table in tables:
        if "m_Entries" in table:
            for row in table["m_Entries"]:
                key = row["m_Key"]
                if key in target:
                    if key in keys:
                        raise ValueError(f"共享键重复 {key}")
                    keys[key] = row["m_Id"]
        elif "m_TableData" in table:
            code = table["m_LocaleId"]["m_Code"]
            if code not in LANGUAGES:
                continue
            if code in texts:
                raise ValueError(f"语言重复 {code}")
            texts[code] = {}
            for row in table["m_TableData"]:
                if row["m_Id"] in texts[code]:
                    raise ValueError(f"{section}/{code} 译文 ID 重复")
                texts[code][row["m_Id"]] = row["m_Localized"]
    if len(set(keys.values())) != len(keys):
        raise ValueError(f"{section} 共享 ID 重复")
    for key, node in target.items():
        result = {"section": section, "id": key, "key": node}
        for code, col in LANGUAGES.items():
            value = texts.get(code, {}).get(keys.get(key))
            if not value:
                raise ValueError(f"缺少 {section}/{key}/{code}")
            result[col] = value
        yield result


def select_tables(env, section):
    prefix = SOURCES[section][0]
    suffixes = {" Shared Data.asset", *(f"_{code}.asset" for code in LANGUAGES)}
    for name, ref in env.container.items():
        if name.startswith(prefix) and name[len(prefix):] in suffixes:
            yield ref.deref().read_typetree()


def unity_version(package: ZipFile) -> str:
    header = package.open("assets/bin/Data/globalgamemanagers").read(128)
    version = re.search(rb"(?:6000|20[12]\d)\.\d+\.\d+[afbp]\d+", header)
    if not version:
        raise ValueError("无法从 APK 确认 Unity 版本")
    return version[0].decode("ascii")


def extract(apk: Path, index: Path, directory: Path):
    import UnityPy

    with ZipFile(apk) as package:
        UnityPy.config.FALLBACK_UNITY_VERSION = unity_version(package)
        env = UnityPy.load(package.read("assets/aa/Android/localization-local_assets_all.bundle"))
        yield from translation_rows(select_tables(env, "initial"), "initial")
    # 每个语言包只打开一次。仅保留本工具使用的表，不加载人物、美术和音频资源。
    tables = {section: [] for section in SOURCES if section != "initial"}
    for name in bundles(index):
        env = UnityPy.load(str(directory / name))
        for section, selected in tables.items():
            selected.extend(select_tables(env, section))
    for section, selected in tables.items():
        yield from translation_rows(selected, section)


def work_rows(rows):
    """从已校验的同一份通用表得到运行时需要的 14 条五语派遣条件。"""
    common = {row["id"]: row for row in rows if row["section"] == "common"}
    for key, kind in WORK_CONDITIONS.items():
        row = common[key]
        if row["key"] != f"WorkCondition.{kind}":
            raise ValueError(f"派遣条件键错误 {key}")
        yield {"id": key, "kind": kind, **{col: row[col] for col in LANGUAGES.values()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True, help="binarydata 内同版本的 BD*.json")
    parser.add_argument("--apk", type=Path)
    parser.add_argument("--bundles", type=Path, help="只读本地目录，默认与索引同目录")
    parser.add_argument("--list", action="store_true", help="只列所需六个文件名，不读取 APK")
    parser.add_argument("--quest-table", type=Path, help="另存每日、每周任务标题的五语子表")
    parser.add_argument("--work-table", type=Path, help="另存自动打工条件的五语子表")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    if args.list:
        print(*bundles(args.index), sep="\n")
        return
    if not args.apk:
        parser.error("请指定本地 --apk")
    rows = list(extract(args.apk, args.index, args.bundles or args.index.parent))
    if args.quest_table:
        with args.quest_table.open("w", encoding="utf-8", newline="") as target:
            titles = csv.DictWriter(target, fieldnames=["id", *LANGUAGES.values()],
                                    extrasaction="ignore", lineterminator="\n")
            titles.writeheader()
            titles.writerows(r for r in rows if r["section"] == "missions")
    if args.work_table:
        with args.work_table.open("w", encoding="utf-8", newline="") as target:
            conditions = csv.DictWriter(target, fieldnames=["id", "kind", *LANGUAGES.values()],
                                        lineterminator="\n")
            conditions.writeheader()
            conditions.writerows(work_rows(rows))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    main()

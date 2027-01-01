"""添加任务的分组、折叠分支、旧任务迁移及入口可追溯性。"""

from copy import deepcopy
import json

import jsonc
import pytest

from tools import pipeline_catalog as catalog

PI = jsonc.loads((catalog.ASSETS / "interface.json").read_text(encoding="utf-8"))
NOTES = json.loads(catalog.NOTES.read_text(encoding="utf-8"))
CATALOGS = catalog.validate()
TASKS = {item["entry"]: item for item in PI["task"]}


def test_catalog_is_up_to_date_and_contains_each_entry_once():
    text = catalog.render()
    assert text == catalog.OUTPUT.read_text(encoding="utf-8")
    for key in TASKS:
        assert text.count(f"[`{key}`](") == 1
    assert set(TASKS) == NOTES.keys()
    assert {"QuestGoal", "StoryFarmNormal", "StoryFarmHard", "WorkDispatch", "WorkClaimRewards", "DailyOnce", "ExpeditionRewards", "CheckHomepage_Template", "QuestAudit", "BattleTrial"}.isdisjoint(TASKS)
    assert {"QuestDailyEnergy", "QuestRewards", "WorkAuto", "StoryFarm"} <= TASKS.keys()
    assert {"QuestDaily", "QuestWeekly", "QuestMilestones", "QuestEvent", "MonthPass"}.isdisjoint(TASKS)
    assert all(group["default_expand"] is True for group in PI["group"])
    assert all(task["name"][0] not in ("$", " ") for task in PI["task"])
    for labels in CATALOGS.values():
        titles = [labels[t["label"][1:]].split(" ", 1) for t in PI["task"]]
        assert len({symbol for symbol, _ in titles}) == len(titles)
        assert len({name for _, name in titles if name.strip()}) == len(titles)


@pytest.mark.parametrize("corrupt", [
    lambda pi: pi["task"][0].pop("group"),
    lambda pi: pi["task"][0].update(group=["typo"]),
    lambda pi: pi["task"][0].update(group=["navigation", "daily"]),
    lambda pi: pi["task"][0].update(entry="Missing"),
    lambda pi: pi["task"][0].update(entry=pi["task"][1]["entry"]),
    lambda pi: pi["task"][0].update(name=pi["task"][1]["name"]),
    lambda pi: pi["group"].append({"name": "Empty"}),
    lambda pi: pi["group"].append(pi["group"][0]),
])
def test_unlisted_and_repeated_tasks_block_catalog(corrupt):
    pi = deepcopy(PI)
    corrupt(pi)
    with pytest.raises(ValueError):
        catalog.group_tasks(pi, CATALOGS, TASKS, NOTES)


def test_group_icons_match_every_language_and_evidence_is_required():
    translations = deepcopy(CATALOGS)
    translations["ja_jp"]["task.Startup.label"] = "起動"
    with pytest.raises(ValueError, match="Emoji"):
        catalog.group_tasks(PI, translations, TASKS, NOTES)
    with pytest.raises(ValueError, match="验收范围"):
        catalog.group_tasks(PI, CATALOGS, TASKS, {**NOTES, "Startup": ""})


@pytest.mark.parametrize("reserved", ["ungrouped", "special", "pretask"])
def test_task_groups_cannot_shadow_mxu_controls(reserved):
    pi = deepcopy(PI)
    group = pi["group"][-1]
    for task in pi["task"]:
        if task["group"] == [group["name"]]:
            task["group"] = [reserved]
    group["name"] = reserved
    with pytest.raises(ValueError, match="MXU 内置区域重名"):
        catalog.group_tasks(pi, CATALOGS, TASKS, NOTES)


def test_dispatch_target_is_independent_of_batch():
    work = TASKS["WorkAuto"]
    assert catalog.task_options(PI, work) == {"计算最优打工方案": ["$case.yes"], "派遣数量": ["$case.jobs.half"]}
    assert catalog.task_options(PI, work, {"计算最优打工方案": "No", "派遣数量": "在岗 2 项"}) == {
        "计算最优打工方案": ["$case.no"], "派遣数量": ["$case.jobs.2"]}
    assert catalog.task_options(PI, work, {"派遣数量": "全打工"}) == {
        "全打工一键派遣": ["$case.yes"], "派遣数量": ["$case.jobs.all"]}
    with pytest.raises(ValueError, match="取值无效"):
        catalog.task_options(PI, work, {"派遣数量": "仅预览"})


@pytest.mark.parametrize("nested", ["计算最优打工方案", "未知选项"])
def test_hidden_branches_are_checked_too(nested):
    pi = deepcopy(PI)
    case, = [c for c in pi["option"]["计算最优打工方案"]["cases"] if c["name"] == "Yes"]
    case["option"] = [nested]
    with pytest.raises(ValueError, match="循环或缺失"):
        catalog.task_options(pi, TASKS["WorkAuto"])


def test_story_inputs_and_hidden_validation():
    task = TASKS["StoryFarm"]
    assert task["name"] == "主线刷取"
    for selected, branch in [({}, "Normal"), ({"主线难度": "困难"}, "Hard")]:
        options = catalog.task_options(PI, task, selected)
        assert options["主线难度"] == ["$case.story" + branch]
        assert options["刷取限制"] == ["$case.staminaOnly"]
        assert "指定主线关卡" not in options and "手填刷取场数" not in options
    fields = {"指定主线关卡": {"chapter": "11", "stage": "4"}}
    with pytest.raises(ValueError, match="未激活"):
        catalog.task_options(PI, task, fields)
    options = catalog.task_options(PI, task, {"主线选关": "指定章节和关卡", "刷取限制": "手动填写场数",
                                               "手填刷取场数": {"runs": "27"}, **fields})
    assert options["指定主线关卡"] == ["11", "4"] and options["手填刷取场数"] == ["27"]
    with pytest.raises(ValueError, match="输入不合法"):
        catalog.task_options(PI, TASKS["BattleGymPreview"],
                             {"素材刷取限制": "手动填写场数", "手填素材场数": {"runs": "4"}})

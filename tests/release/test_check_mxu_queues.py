"""旧队列只读迁移提示。仅使用合成配置，不读取本机用户目录。"""

import json
import sys

import jsonc
import pytest

from tools import check_mxu_queues as audit

PI = jsonc.loads((audit.ROOT / "assets/interface.json").read_text(encoding="utf-8-sig"))


def options(name, **saved):
    return dict(taskName=name, enabled=True, customName="private-label", optionValues={
        key: (dict(type="switch", value=choice) if type(choice) is bool else dict(type="select", caseName=choice))
        for key, choice in saved.items()
    })


def config(*rows):
    return dict(instances=[dict(name="private-name", tasks=list(rows))])


@pytest.mark.parametrize("key", ["XXL碎片选择", "XXL碎片", "XXL搜索名单"])
def test_retired_shard_options_warn_without_revealing_selected_characters(key):
    rows = [options("碎片市集购物"), options("碎片市集刷碎片")]
    for row in rows:
        row["optionValues"][key] = {"type": "input", "values": {"ids": "10425,10446"}}
    notes = audit.review(config(*rows), PI)
    assert len(notes) == 2
    assert all("重新勾选" in n.message and "10425" not in n.message for n in notes)
    assert "保留量" in notes[1].message
    assert not audit.review(config(options("碎片市集购物", XXL角色碎片="10425")), PI)


def test_member_and_paid_gifts_are_flagged_without_exposing_other_values():
    shop = options("商城限时金酒铃购物")
    shop["optionValues"]["限时金酒铃礼包"] = {"type": "checkbox", "caseNames": ["0"]}
    assert not audit.review(config(shop), PI)
    shop["optionValues"]["限时金酒铃礼包"]["caseNames"].extend(["400", "private"])
    notes = audit.review(config(shop, options("自动赠送许愿池碎片")), PI)
    assert len(notes) == 2
    assert "700 虹石" in notes[0].message and "private" not in notes[0].message
    assert "许愿星" in notes[1].message


def test_only_real_queued_items_count_not_the_previous_snapshot():
    doc = config(options("领取打工产出"), options("自动打工", 派遣上限="最多 5 项"), options("领取打工产出"))
    doc["interfaceTaskSnapshot"] = ["领取打工产出", "打工派遣"]
    before = json.dumps(doc)
    notes = audit.review(doc, PI)
    assert [(row.position, row.kind) for row in notes] == [(1, "旧入口"), (2, "已调整"), (3, "旧入口")]
    assert "在岗总数" in notes[1].message
    assert json.dumps(doc) == before


def test_collect_migrates_five_old_tasks_to_one_without_touching_saved_data():
    old = ("领取每日任务", "领取每周任务", "领取里程碑", "领取商城月卡", "领取活动任务")
    doc = config(*(options(n) for n in old), options("领取每日任务体力"), options("领取奖励"))
    before = json.dumps(doc)
    notes = audit.review(doc, PI)
    assert len(notes) == 5 and all(row.kind == "旧入口" and "领取奖励" in row.message for row in notes)
    assert "领取每日任务体力" in notes[0].message
    assert json.dumps(doc) == before


def test_removal_of_limits_does_not_imply_removal_of_active_resource_switches():
    rows = config(options("普通主线推图", 主线场次上限="1 场", 是否使用体力药剂推关=True),
                  options("活动推图", 活动推图场次上限="2 场", 是否使用体力药剂推关=False),
                  options("集结之塔推关", 集结之塔场次="仅预览"),
                  options("从准备页刷取同一关", 同关刷取场次上限="1 场"),
                  options("自动抽取XP卡", XP卡房间="自动选舱", XP卡用券兑换=True))
    main, event, tower, farm, xp = audit.review(rows, PI)
    assert "1 场" in main.message and "持续使用库存药剂" in main.message
    assert "2 场" in event.message and "持续使用库存药剂" not in event.message
    assert "预览已失效" in tower.message and "手填" in farm.message
    assert "当前舱室" in xp.message and "紫券" in xp.message


def test_drink_preference_follows_enabled_switch_and_does_not_echo_unknown_values():
    doc = config(options("普通主线推图", 是否使用体力药剂推关=True),
                 options("活动推图", 是否使用体力药剂推关=True, 体力药剂顺序="大药优先"),
                 options("连续推关", 是否使用体力药剂推关=True, 体力药剂顺序="沿用当前选择"),
                 options("连续推关", 是否使用体力药剂推关=True, 体力药剂顺序="private-selection"),
                 options("连续推关", 是否使用体力药剂推关=False, 体力药剂顺序="大药优先"))
    main, event, current, unknown = audit.review(doc, PI)
    assert "小药优先" in main.message and "大药优先" in event.message
    assert "沿用当前选择" in current.message
    assert "小药优先" in unknown.message and "private-selection" not in unknown.message


def test_respects_explicit_free_selection_and_does_not_echo_arbitrary_values():
    doc = config(options("每日市集购物", 购买打折商品=False, 购买金币商品=False),
                 options("private-task"), options("秘境探险推关", 秘境推关上限="private-selection"),
                 options("每日市集购物", 购买打折商品=False, 购买金币商品=True),
                 options("每日市集购物"))
    doc["instances"][0]["tasks"][3]["enabled"] = False
    summary = audit.render(doc, PI)
    assert "private-" not in summary
    assert "虹石" in summary and "金币购买开启" in summary
    assert [(x.position, x.enabled) for x in audit.review(doc, PI)] == [(3, True), (4, False), (5, True)]


def test_reads_only_the_given_file_and_never_overwrites(tmp_path, monkeypatch):
    p = tmp_path / "saved.json"
    out = tmp_path / "old-queue.md"
    data = json.dumps(config(options("从战斗准备页出击", 准备页场次上限="2 场"))).encode("utf-8-sig")
    p.write_bytes(data)
    monkeypatch.setattr(sys, "argv", ["check_mxu_queues", str(p), "--out", str(out)])
    audit.main()
    assert "2 场" in out.read_text(encoding="utf-8")
    out.write_text("keep me", encoding="utf-8")
    with pytest.raises(SystemExit):
        audit.main()
    assert out.read_bytes() == b"keep me"
    monkeypatch.setattr(sys, "argv", ["check_mxu_queues", str(p), "--out", str(p)])
    with pytest.raises(SystemExit):
        audit.main()
    assert p.read_bytes() == data


@pytest.mark.parametrize("bad", [{}, {"instances": [None]}, config({}), config({"taskName": 3})])
def test_wrong_format_is_rejected(bad):
    with pytest.raises(ValueError):
        audit.review(bad, PI)


@pytest.mark.parametrize("name", ["领取体力", "每日免费单抽"])
@pytest.mark.parametrize("old", [True, False])
def test_legacy_reward_setting_only_needs_a_notice(name, old):
    doc = config(options(name, 重新检查已记录项目=old), options(name))
    note, = audit.review(doc, PI)
    assert note.position == 1 and note.kind == "已调整"
    assert "不再读取本机记录" in note.message


def test_stale_resource_is_reported_without_showing_or_editing_saved_names():
    doc = config()
    for value in ("B 服", "private-resource"):
        doc["instances"][0]["resourceName"] = value
        before = json.dumps(doc)
        report = audit.render(doc, PI)
        assert "资源已失效" in report and "官服" in report and value not in report
        assert "没有发现" not in report and before == json.dumps(doc)
    doc["instances"][0]["resourceName"] = "官服"
    assert "资源已失效" not in audit.render(doc, PI)


def test_legacy_quick_does_not_force_all_and_guild_warns_about_donation():
    doc = config(options("自动打工", 派遣数量="在岗 5 项", 一键打工=True),
                 options("自动打工", 派遣数量="private", 一键打工=False),
                 options("自动打工", 派遣上限="最多 5 项"),
                 options("公会每日奖励"),
                 options("自动打工", 派遣数量="全打工", 全打工一键派遣=True))
    old, unknown, retired, guild = audit.review(doc, PI)
    assert "在岗 5 项" in old.message and "仅「全打工」" in old.message
    assert "上限的一半" in unknown.message and "private" not in unknown.message
    assert "商务护照 6 项" in retired.message
    assert "公会每日任务" in guild.message and "消耗许愿星" in guild.message


def test_market_renewals_and_changed_weekly_default_require_review():
    doc = config(options("打工市集购物"), options("打工市集购物", 兑换打工商品=False),
                 options("碎片市集刷碎片"), options("每日市集刷商品"))
    before = json.dumps(doc)
    notes = audit.review(doc, PI)
    assert [n.position for n in notes] == [1, 3, 4]
    assert "贴纸" in notes[0].message and all("用券" in n.message for n in notes[1:])
    assert json.dumps(doc) == before

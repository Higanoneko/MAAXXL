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

"""原生离线回放。消费后的库存和售罄格只在内存中合成，始终使用拒绝真实输入的控制器。"""

from __future__ import annotations

import argparse
import sys

from tools.measure.market_replay import DEFAULT_RESOURCE, Replay, load_bundle
from tools.measure.wishes import ROOT, SAMPLES, SOLD, read, shot
from tools.pipeline_nodes import load_pipeline, read_json
from tests.native_agent import registered, shorten_static_waits

NODES = load_pipeline(ROOT / "assets/resource/base/pipeline")
PACKS = read_json(ROOT / "assets/interface.json")["option"]["限时金酒铃礼包"]
HOME = shot(36)
REWARD = SAMPLES.parent / "assistant-20261226/16-guild-reward.png"


def settings(prices=None):
    prices = PACKS["default_case"] if prices is None else prices
    return {node: change for case in PACKS["cases"] if case["name"] in prices
            for node, change in case["pipeline_override"].items()}


def sold(*indices):
    shelf = read(shot(20))
    old = read(SOLD)
    for index in indices:
        dx = (0, 178, 357)[index]
        shelf[458:482, 123+dx:160+dx] = old[458:482, 123:160]
        shelf[615:654, 20+dx:163+dx] = old[615:654, 20:163]
    return shelf


def stock(number, amounts):
    """按需拼出 0、1、2。数字裁自 20、17，余额之外保持原样。"""
    frame = read(shot(number))
    for x, value in zip((173, 340, 507), amounts):
        if value is None:
            continue
        left, right = {0: (543, 556), 1: (201, 209), 2: (532, 543)}[value]
        tile = read(shot(1))[200:226, left:right]
        region = frame[200:226, x:x+74]
        region[:] = region[:, :1]
        offset = (74 - (right-left)) // 2
        region[:, offset:offset+right-left] = tile
    return frame


def low_balance(number):
    frame = read(shot(number))
    # 同屏左侧 299 的字形放进右上角虹石余额，保留原虹石图标。
    frame[89:117, 603:688] = read(shot(20))[89:117, 452:537]
    return frame


def exercise(player, label, entry, frames, patch=None, *, success=True, start=HOME):
    # 只压缩等待时钟。保留正式的两轮恢复、提交后的后继和显式失败分支。
    overrides = {name: {"timeout": 580, "rate_limit": 65} for name in ("FlowRetryFirst", "FlowRetrySecond")}
    for name, node in NODES.items():
        if name.startswith(("GuildGift", "GuildGive", "Bell")):
            fields = {"timeout": 1700, "rate_limit": 60}
            if node.get("post_wait_freezes"):
                fields["post_wait_freezes"] = 0
            overrides[name] = fields
    for name, change in (patch or {}).items():
        overrides.setdefault(name, {}).update(change)
    nodes = player.run(label, entry, frames, overrides, start=start, success=success)
    if success:
        assert nodes[-1] == "AtHomepage_Template"
    return nodes


def bells(player):
    available = shot(20)

    def shop(label, prices, frames, *, shelf=available, success=True):
        return exercise(player, label, "BellShop", [shot(18), shot(19), shelf, *frames],
                        settings(prices), success=success)

    first = shop("free", None, [shot(21), REWARD, sold(0), HOME])
    assert "BellPay0" in first and not any(key in first for key in ("BellCheck300", "BellCheck400"))
    assert player.records["free"]["inputs"][3:5] == [(92, 534), (459, 782)]
    all_prices = ["0", "300", "400"]
    both = shop("all", all_prices, [
        shot(21), REWARD, sold(0), shot(23), REWARD, sold(0, 1), shot(25), REWARD, sold(0, 1, 2), HOME,
    ])
    assert [n for n in both if n.startswith("BellPay")] == ["BellPay0", "BellPay300", "BellPay400"]
    assert both.count("BellReceipt") == 3
    assert "BellOpen0" not in shop("disabled", [], [HOME])
    assert "BellOpen0" not in shop("sold", None, [HOME], shelf=SOLD)
    paid = shop("only-400", ["400"], [shot(25), REWARD, sold(2), HOME])
    assert [n for n in paid if n.startswith("BellPay")] == ["BellPay400"]
    for label, prices in (("free-and-small", ["0", "300"]), ("free-and-large", ["0", "400"]),
                          ("paid-only", ["300", "400"]), ("only-300", ["300"])):
        combo, indices = [], []
        for i, price in enumerate(all_prices):
            if price in prices:
                indices.append(i)
                combo.extend((shot(21 + i * 2), REWARD, sold(*indices)))
        trace = shop(label, prices, [*combo, HOME])
        assert [n for n in trace if n.startswith("BellPay")] == ["BellPay" + price for price in prices]
    low = shop("low", ["300", "400"], [HOME], shelf=low_balance(20))
    assert "BellSkip300" in low and "BellSkip400" in low
    assert not any(n.startswith("BellOpen") for n in low)
    # 300 档售罄后要重新核对余额，不得沿用打开上一单前的数字。
    remaining = sold(1)
    remaining[89:117, 603:688] = low_balance(20)[89:117, 603:688]
    changed = shop("balance-changed", ["300", "400"], [shot(23), REWARD, remaining, HOME])
    assert "BellPay300" in changed and "BellSkip400" in changed and "BellOpen400" not in changed
    unknown = read(shot(20))
    unknown[89:117, 603:688] = 0
    assert "BellOpen300" not in shop("unreadable-balance", ["300"], [], shelf=unknown, success=False)
    assert shop("stuck-banner", None, [], shelf=shot(19), success=False).count("BellTurn") == 1
    # 限时横幅已经出现但商品还没载入，此时不可再切一页。
    slow = read(shot(20))
    slow[450:670] = 0
    assert shop("slow", None, [], shelf=slow, success=False).count("BellTurn") == 1
    other = read(shot(19))
    other[1030:1102, 270:431] = other[1030:1102, 270:431][:, ::-1]
    absent = shop("absent", None, [shot(19), HOME], shelf=other)
    assert absent.count("BellTurn") == 2 and "BellCycleDone" in absent
    assert "BellSelect" not in absent
    mismatch = read(shot(23))
    mismatch[725:756, 410:508] = read(shot(25))[725:756, 410:508]
    units = read(shot(25))
    units[542:561, 330:375] = read(shot(23))[542:561, 330:375]
    for label, price, panel in (("wrong-pack", "0", shot(23)), ("wrong-total", "300", mismatch),
                                ("wrong-count", "400", units), ("low-panel", "300", low_balance(23))):
        trace = shop(label, [price], [panel, shot(20)], success=False)
        assert "BellCancel" in trace and not any(n.startswith("BellPay") for n in trace)
    ticket = read(shot(20))
    ticket[620:653, 22:56] = ticket[620:653, 558:592]
    assert "BellOpen0" not in shop("ticket", None, [], shelf=ticket, success=False)
    for label, frames in (("missing", [shot(21), shot(21)]), ("stale", [shot(21), REWARD, shot(20)])):
        trace = shop(label, all_prices, frames, success=False)
        assert trace.count("BellPay0") == 1 and "BellOpen300" not in trace
        assert trace.count("FlowRetryFirst") == trace.count("FlowRetrySecond") == 1
        assert trace[-1] == "FlowTransitionFailed"


def capped_roster():
    capped = read(shot(1))
    cap = read(shot(15))[679:725, 100:220]
    for y in (468, 663, 859):
        for x in ((376,) if y == 468 else (100, 376)):
            capped[y+137:y+183, x:x+120] = cap
    return capped


def has_report():
    return all((SAMPLES / f"report-{name}.png").is_file() for name in ("FlowTransitionFailed", "GuildGiftReview"))


def report_frames(*, with_reward=False):
    # 导出仅含取消后的名单和未调数量的预览。补足首屏、待送数、扣减及下一位。
    page = read(SAMPLES / "report-FlowTransitionFailed.png")
    panel = read(SAMPLES / "report-GuildGiftReview.png")
    six = read(shot(3))
    older = read(SAMPLES.parent / "guild-20261229/27-wish-done.png")

    def select_six(original, y):
        selected = original.copy()
        selected[561:596] = six[561:596]
        selected[868:924] = six[868:924]
        # 保留当前行的个位，右对齐到 +6/20 前，读回减号、进度条和当天合计。
        selected[y-17:y+17, 201:216] = original[y-17:y+17, 227:242]
        selected[y-17:y+17, 216:298] = six[702:736, 216:298]
        for row in (636, 719, 802):
            source = 719 if row == y else 636
            selected[row-20:row+21, 305:608] = six[source-20:source+21, 305:608]
        return selected

    start = capped_roster()
    start[196:231, 173:581] = page[196:231, 173:581]
    after = page.copy()
    after[196:231, 173:247] = older[196:231, 173:247]
    other = read(shot(9))
    other[196:231, 173:581] = after[196:231, 173:581]
    last = read(shot(15))
    last[196:231, 173:581] = after[196:231, 173:581]
    last[196:231, 507:581] = older[196:231, 340:414]
    receipt = [REWARD] if with_reward else []
    return [start, page, panel, select_six(panel, 636), *receipt, after,
            other, select_six(other, 802), *receipt, last, last, last, HOME]


def reported_gifts(player):
    nodes = exercise(player, "reported-progress", "GuildGiveWishes", [shot(37), *report_frames()])
    assert nodes.count("GuildGiftOpen") == nodes.count("GuildGiftAfterSubmit") == 2
    assert nodes.count("GuildGiftAdjust") == nodes.count("GuildGiftSubmit") == 2
    assert "GuildGiftAbort" not in nodes and nodes.count("GuildGiftSwipe") == 3
    assert player.records["reported-progress"]["inputs"][3:9] == [
        (159, 834), (583, 636), (459, 895), (435, 834), (583, 802), (459, 895),
    ]
    return nodes


def guild(player):
    def run(label, frames, *, success=True):
        nodes = exercise(player, label, "GuildGiveWishes", [shot(37), *frames], success=success)
        assert not {"GuildOpenPool", "GuildWishReceive", "GuildOpenEscape", "GuildPoolSubmit"} & set(nodes)
        return nodes

    if has_report():
        reported_gifts(player)
    zero = (0, 0, 0)
    assert "GuildGiftOpen" not in run("empty", [stock(1, zero), HOME])
    # 只保留本人金框。另把蓝星遮住但保留青色会员卡，不能误判为无人。
    roster = read(shot(1))
    background = read(shot(15))[940:1140, 368:628]
    for y in range(468, 1155, 200):
        for x in (90, 366):
            h = min(200, 1155-y)
            roster[y:y+h, x:x+265] = background[:h, :1]
    roster[467:661, 90:355] = read(shot(1))[467:661, 90:355]
    assert "GuildGiftFinish" in run("alone", [roster, HOME])
    unclear = read(shot(1))
    for y in (510, 705, 901, 1096):
        for x in (231, 507):
            if (x, y) != (231, 510):
                unclear[y:y+32, x:x+33] = 0
    assert "GuildGiftFinish" not in run("no-icons", [unclear], success=False)
    pink = (None, 2, None)
    # 第一位只有粉星缺口，点最大并读回 0+6/6。第二位只能收蓝星一枚。
    after = stock(15, pink)
    single = run("one", [shot(1), shot(2), shot(3), REWARD, after, after, after, HOME])
    assert single.count("GuildGiftSubmit") == 1 and single.count("GuildGiftSwipe") == 2
    assert player.records["one"]["inputs"][2:5] == [(435, 628), (583, 719), (459, 895)]
    blue = (1, 0, 0)
    # 无粉星时取消第一张，跳过没有对应库存的会员。第二张只允许点一次加号。
    only = stock(1, blue)
    for x in (100, 376):
        only[798:849, x:x+120] = read(shot(15))[870:921, x:x+120]
    chain = run("skip-then-give", [only, stock(2, blue), only, stock(5, blue), stock(6, blue), stock(15, zero), HOME])
    assert chain.count("GuildGiftNoMatch") == chain.count("GuildGiftSubmit") == 1
    assert "GuildGiftReward" not in chain and "GuildGiftAfterSubmit" in chain
    # 连续两人，第一张卡提交后仍留在原位，靠同一任务内的已处理记录避免重复。
    partial = stock(1, (2, 2, 0))
    partial[798:849] = only[798:849]
    two = run("two", [
        stock(1, (2, None, 0)), stock(2, (2, None, 0)), stock(3, (2, None, 0)),
        partial, stock(5, (2, 2, 0)), stock(6, (2, 2, 0)), stock(15, (1, 2, 0)),
        stock(15, (1, 2, 0)), stock(16, (1, 2, 0)), HOME,
    ])
    assert two.count("GuildGiftAfterSubmit") == two.count("GuildGiftSubmit") == 2
    # 首屏可见卡均满，底部半卡先用作重叠证据。滑动后第二列这张卡才可点击。
    capped = capped_roster()
    cap = read(shot(15))[679:725, 100:220]
    moved = read(shot(8))
    moved[764:810, 100:220] = cap
    # 金色进度借用另一张实拍的 19/20 → 19+1/20，先补 1 金，再用最大补 5 蓝。
    panels = []
    for n in (9, 10, 11):
        panel = read(shot(n))
        panel[785:819, 178:298] = read(shot(5 if n == 9 else 6))[619:653, 178:298]
        panels.append(panel)
    last = read(shot(15))
    older = read(SAMPLES.parent / "guild-20261229/04-wish.png")
    for x in (173, 507):
        last[196:231, x:x+74] = older[196:231, x:x+74]
    mixed = run("scroll-mixed", [capped, moved, *panels, last, last, last, HOME])
    assert mixed.index("GuildGiftSwipe") < mixed.index("GuildGiftOpen")
    assert mixed.count("GuildGiftAdjust") == 2 and mixed.count("GuildGiftSubmit") == 1
    assert player.records["scroll-mixed"]["inputs"][3:6] == [(435, 787), (533, 802), (583, 636)]
    gap = run("scroll-gap", [capped, shot(15)], success=False)
    assert "GuildGiftFinish" not in gap and gap.count("GuildGiftSwipe") == 1
    for label, frames in (
        ("missing-debit", [shot(1), shot(2), shot(3), shot(1)]),
        ("wrong-debit", [shot(1), shot(2), shot(3), stock(1, zero)]),
        ("stale-panel", [shot(1), shot(2), shot(3), shot(3)]),
    ):
        trace = run(label, frames, success=False)
        assert trace.count("GuildGiftSubmit") == 1 and trace.count("GuildGiftOpen") == 1
        assert trace.count("FlowRetryFirst") == trace.count("FlowRetrySecond") == 1
        assert trace[-1] == "FlowTransitionFailed"
    same_shard = read(shot(2))
    same_shard[357:401] = read(shot(5))[357:401]
    for label, frames in (
        ("wrong-name", [shot(1), same_shard, shot(1)]),
        ("wrong-member", [shot(1), shot(5), shot(1)]),
        ("lost-add", [shot(1), shot(2), shot(2), shot(1)]),
        ("wrong-color", [shot(1), shot(2), shot(6), shot(1)]),
    ):
        trace = run(label, frames, success=False)
        assert "GuildGiftSubmit" not in trace and trace.count("GuildGiftAbort") == 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=["bells", "guild", "both"], default="both", nargs="?")
    parser.add_argument("--agent", action="store_true", help="在独立 AgentServer 回放")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / "tools"))
    bundle = load_bundle(DEFAULT_RESOURCE)
    with registered(bundle, args.agent):
        replay = Replay(resource=bundle, initial=HOME)
        shorten_static_waits(replay.resource)
        if args.case != "guild":
            bells(replay)
        if args.case != "bells":
            guild(replay)

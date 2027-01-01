"""活动市集原生回放。仅使用内存控制器，不连接设备或提交真实订单。

python -m tools.measure.event_replay [--case entry|orders|locks|safety|panels|languages] [--out PATH]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from tools.measure.event_market import S, frame, scroll_samples
from market import event_vision as vision


def sample(name, *, sold=(), red=(), no_bar=False):
    """仅在内存中组合实拍。褪色与售罄条取自首屏，红价沿用原数字的形状。"""
    source = frame(name)
    image = source.copy()
    if no_bar:
        image[79:129, 310:710] = 0
    cells = [cell for row in vision._card_rows(source) for cell in row]
    for i in sold:
        x, y = cells[i].x, cells[i].y
        # 0.5 亮度来自实拍售罄金酒铃和已拥有头像框的边框与限购标记。
        image[y:y+168, x:x+122] //= 2
        image[y+134:y+162, x+4:x+118] = frame("top")[756:784, 303:417]
    for i in red:
        x, y = cells[i].x, cells[i].y
        price = image[y+136:y+161, x+36:x+116]
        price[price.min(axis=2) > 160] = (27, 49, 235)
    return image


def inserted_row():
    """中间插入五个不同的未收录品，随后商品整体移一排。换页保留完整重叠行。"""
    first, last = frame("top"), frame("bottom")
    mid = first.copy()
    mid[436:604] = first[622:790]
    mid[622:790] = last[722:890]
    for col, (x, y) in enumerate(((13, 436), (156, 436), (299, 436), (442, 436), (13, 622))):
        left = 13 + col * 143
        mid[652:705, left+27:left+95] = first[y+30:y+83, x+27:x+95]
    before = first.copy()
    before[808:976] = mid[622:790]
    return before, mid, last


def config(*names, special=False, exchange=True):
    return {"EventMarketPolicy": {"attach": {
        "buy_special": special, "exchange_surplus": exchange,
        **{"pick_event_" + name: True for name in names},
    }}}


def clicked(inputs, index, x, y):
    # 格子上沿会随边框采样相差一像素，检查实际落点仍在该格中心。
    a, b = inputs[index]
    return abs(a - x) <= 2 and abs(b - y) <= 2


def languages(replay):
    sources = sorted((S.parent / "event-i18n-20261227").glob("*-frames/*-QuestEventTicket.png"))
    assert len(sources) == 5
    for path in sources:
        case = path.parent.name
        nodes = replay.run(case, "EventMarket", [frame("entered")], {
            "EventMarket": {"next": ["EventMarketEnter"], "on_error": [], "timeout": 5000},
            "EventMarketEnter": {"next": []},
        }, start=path)
        assert nodes[-1] == "EventMarketEnter"
        (x, y), = replay.records[case]["inputs"]
        assert 500 <= x <= 560 and 1040 <= y <= 1075


def entry(replay):
    frames = [frame(n) for n in ("menu", "card", "event", "entered", "bottom", "lobby")]
    nodes = replay.run("from-home", "EventMarket", frames, config(), start=frame("lobby"))
    assert "EventMarketEnter" in nodes and nodes[-1] == "AtHomepage_Template"
    assert "EventMarketOpen" not in nodes
    frames = [frame(n) for n in ("top", "bottom", "lobby")]
    nodes = replay.run("from-bottom", "EventMarket", frames, config(), start=frame("bottom"))
    assert nodes.count("EventMarketToTop") == nodes.count("EventMarketDown") == 1
    frames = [frame(n) for n in ("unhidden", "bottom", "hidden", "lobby")]
    nodes = replay.run("restore-hidden", "EventMarket", frames, config(), start=frame("hidden"))
    assert "EventMarketUnhidden" in nodes and "EventMarketRestored" in nodes
    first, middle, last = inserted_row()
    nodes = replay.run("additional-row", "EventMarket", [
        middle, last, middle, frame("silver"), frame("silver-max"), frame("silver-max"),
    ], {**config("银酒铃", "金币"), "EventMarketPay": {"next": []}}, start=first)
    assert nodes.count("EventMarketToTop") == 1 and nodes.count("EventMarketDown") == 2
    assert nodes[-1] == "EventMarketPay" and clicked(replay.records["additional-row"]["inputs"], 3, 217, 491)


def orders(replay):
    from tools.measure.market_replay import captured
    reward = captured(35)
    lobby = frame("lobby")
    first, last = frame("top"), frame("bottom")
    partial = sample("top", sold=(2,), red=(3, 5), no_bar=True)
    nodes = replay.run("partial-specials", "EventMarket", [
        last, first, frame("special"), reward, partial, lobby,
    ], config("银酒铃", special=True), start=first)
    assert nodes.count("EventMarketPay") == 1 and "EventMarketMax" not in nodes
    assert clicked(replay.records["partial-specials"]["inputs"], 2, 360, 491)

    # 银酒铃兑换前红价，兑换后可买。故意遮住两枚顶栏，确认是否重扫而非沿用历史读数。
    before = sample("top", sold=(2, 3, 5), red=(6,), no_bar=True)
    after = sample("top", sold=(2, 3, 5), red=(1,), no_bar=True)
    paid = sample("top", sold=(2, 3, 5, 6), red=(1,), no_bar=True)
    bottom = sample("bottom", no_bar=True)
    nodes = replay.run("exchange-silver", "EventMarket", [
        bottom, before, frame("exchange"), frame("exchange-max"), reward, after,
        bottom, after, frame("silver"), frame("silver-max"), reward, paid, lobby,
    ], config("银酒铃", special=True), start=before)
    assert nodes.count("EventMarketPay") == nodes.count("MarketRewardClose") == 2
    assert nodes.count("EventMarketDown") == nodes.count("EventMarketMax") == 2
    inputs = replay.records["exchange-silver"]["inputs"]
    assert clicked(inputs, 2, 217, 491) and clicked(inputs, 8, 217, 677)

    nodes = replay.run("last-gold", "EventMarket", [
        last, frame("gold"), frame("gold-max"), reward,
        sample("bottom", red=(11, 12), no_bar=True), lobby,
    ], config("经验果冻", "金币"), start=first)
    assert nodes.count("EventMarketPay") == 1
    assert clicked(replay.records["last-gold"]["inputs"], 1, 217, 963)


def locks(replay):
    """各档仍有库存时不越级。故意保留下档的白价和可用余额。"""
    from tools.measure.market_replay import captured
    reward = captured(35)
    first, last, home = frame("top"), frame("bottom"), frame("lobby")
    for label, top, bottom, choices in (
        ("high-red", sample("top", red=(6,)), last, ("银酒铃", "精华", "初级营养自选包", "金币")),
        ("high-last-page", first, sample("bottom", red=(10,)), ("好宝宝贴纸", "速通票")),
        ("low-red", first, sample("bottom", red=(6,)), ("中级营养自选包", "回忆的古币")),
    ):
        nodes = replay.run(label, "EventMarket", [bottom, home], config(*choices), start=top)
        assert "EventMarketOpen" not in nodes and nodes[-1] == "AtHomepage_Template"

    # 同一笔银酒铃买到面板上限，回到货架后分别为红价和售罄。仅售罄能接着买精华。
    silver = [last, first, frame("silver"), frame("silver-max"), reward]
    choices = config("精华", "银酒铃")
    nodes = replay.run("high-partial", "EventMarket", [
        *silver, sample("top", red=(6,)), home,
    ], choices, start=first)
    assert nodes.count("EventMarketPay") == nodes.count("EventMarketOpen") == 1
    nodes = replay.run("high-sold", "EventMarket", [
        *silver, sample("top", sold=(6,)), frame("essence"), frame("essence-max"), reward,
        sample("top", sold=(6, 9)), home,
    ], choices, start=first)
    assert nodes.count("EventMarketPay") == nodes.count("MarketRewardClose") == 2

    # 同档速通票红价时仍可买精华，但不能继续买低价值商品。
    medium = sample("top", red=(8,))
    nodes = replay.run("medium-same-tier", "EventMarket", [
        last, medium, frame("essence"), frame("essence-max"), reward,
        sample("top", red=(8,), sold=(9,)), home,
    ], config("速通票", "精华", "初级营养自选包"), start=medium)
    assert nodes.count("EventMarketPay") == 1 and clicked(replay.records["medium-same-tier"]["inputs"], 2, 646, 677)

    # 换完特殊币后仍买不起银酒铃，重扫后保持高价值锁。
    before = sample("top", sold=(2, 3, 5), red=(6,))
    after = sample("top", sold=(2, 3, 5), red=(1, 6))
    nodes = replay.run("locked-after-exchange", "EventMarket", [
        last, before, frame("exchange"), frame("exchange-max"), reward, after, last, home,
    ], config("银酒铃", "精华", special=True), start=before)
    assert nodes.count("EventMarketPay") == 1 and nodes.count("EventMarketDown") == 2


def _invalid_panels(replay, cases):
    first, last = frame("top"), frame("bottom")
    for name, panels in cases:
        nodes = replay.run(name, "EventMarket", [
            last, first, *panels, first,
        ], {**config("银酒铃"), "MarketPanelReady": {"timeout": 700},
            "EventMarketMax": {"timeout": 700}}, start=first, success=False)
        assert "EventMarketPay" not in nodes and nodes.count("MarketPanelCancel") == 1


def panels(replay):
    # 分别只改变标题、总价或价格颜色，其他证据均正确也不能付款。
    wrong_title, wrong_total, red_total = (frame("silver-max") for _ in range(3))
    wrong_title[355:430, 130:590] = frame("essence-max")[355:430, 130:590]
    wrong_total[749:784, 378:542] = frame("essence-max")[749:784, 378:542]
    price = red_total[749:784, 435:542]
    price[price.min(axis=2) > 160] = (27, 49, 235)
    _invalid_panels(replay, [
        ("wrong-title", [frame("silver"), wrong_title]),
        ("wrong-total", [frame("silver"), wrong_total]),
        ("red-total", [frame("silver"), red_total]),
    ])
    # 取消过隐藏，且短滑后底排渐暗。回找须用当前货位，拒付后仍须复原设置。
    middle = next(scroll_samples([60]))
    nodes = replay.run("short-scroll-cancel-restore", "EventMarket", [
        frame("unhidden"), middle, frame("bottom"), middle, frame("silver"),
        wrong_title, middle, frame("hidden"),
    ], {**config("银酒铃"), "EventMarketMax": {"timeout": 700}}, start=frame("hidden"), success=False)
    assert clicked(replay.records["short-scroll-cancel-restore"]["inputs"], 4, 217, 617)
    assert "EventMarketPay" not in nodes and nodes.count("MarketPanelCancel") == 1
    assert nodes.count("EventMarketRestored") == 1 and nodes[-1] == "DailyMarketAborted"


def safety(replay):
    from tools.measure.market_replay import captured
    first, last = frame("top"), frame("bottom")
    options = config("银酒铃")
    _invalid_panels(replay, [
        ("wrong-product", [frame("essence")]),
        ("lost-max", [frame("silver"), frame("silver")]),
        ("wrong-quantity", [frame("silver"), frame("memory-27")]),
    ])

    # 已经点过购买，确认弹窗丢失时不能再点。收据出现、原货位未变化也不能再买。
    for name, followup in (
        ("lost-receipt", [frame("silver-max"), first]),
        ("unchanged-after-receipt", [captured(35), first]),
    ):
        nodes = replay.run(name, "EventMarket", [
            last, first, frame("silver"), frame("silver-max"), *followup,
        ], {**options, "EventMarketPay": {"timeout": 800}, "EventMarketVisible": {"timeout": 1000}},
            start=first, success=False)
        assert nodes.count("EventMarketPay") == 1

    # 没有足够的特殊币，绝不能用资源币反向购入。错误的顶栏余额不应授权红价项。
    red = sample("top", red=(2, 3, 5, 6))
    nodes = replay.run("red-special-and-resource", "EventMarket", [last, frame("lobby")],
                       config("银酒铃", special=True), start=red)
    assert "EventMarketOpen" not in nodes


def exercise_options(client_run):
    """原样使用 MXU 生成的默认值和跨组选择，不给付款节点打补丁。"""
    from tools.measure.market_replay import captured
    reward = captured(35)
    first, last, home = frame("top"), frame("bottom"), frame("lobby")
    partial = sample("top", sold=(2,), red=(3, 5), no_bar=True)
    nodes = client_run("event-default", "EventMarket", [
        first, last, first, frame("special"), reward, partial, home,
    ], start=frame("event"))
    assert nodes.count("EventMarketPay") == nodes.count("MarketRewardClose") == 1
    assert "EventMarketMax" not in nodes and nodes[-1] == "AtHomepage_Template"
    # 组合关闭两个开关，选银酒铃、中级自选包、古币，留在售的特殊商品不动。
    remaining = sample("bottom", red=(6,), no_bar=True)
    nodes = client_run("event-custom", "EventMarket", [
        remaining, first, frame("silver"), frame("silver-max"), reward,
        sample("top", sold=(6,), no_bar=True), home,
    ], "组合", start=first)
    assert nodes.count("EventMarketPay") == 1 and nodes[-1] == "AtHomepage_Template"


CASES = (entry, orders, locks, safety, panels, languages)


def main():
    from tools.measure.market_replay import Replay
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=[f.__name__ for f in CASES])
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    replay = Replay(initial=frame("top"))
    for case in CASES:
        if not args.case or args.case == case.__name__:
            case(replay)
    if args.out:
        args.out.write_text(json.dumps(replay.records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

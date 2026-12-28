"""用五语实拍走生产 OCR、模板和订单校验。全程离线，控制器拒绝发出输入。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from tools.paths import EVIDENCE, ROOT

sys.path.insert(0, str(ROOT / "agent"))
from maa.define import LoggingLevelEnum
from maa.pipeline import JOCR
from maa.tasker import Tasker

from tools.device import DEFAULT_RESOURCE, _run_reco, load_bundle
from market.actions import DailyMarketPanelGuard
from market.currency import COIN
from market.daily import make_ocr
from market.infra.layout import detect_layout
from market.infra.text import is_sold_out, parse_limit
from market.items import DEFAULT_THRESHOLD, cell_regions
from market.payment import Order, price_matches, read_quantity
from tools.probe_pipeline import OfflineController, read_frame

LANG = EVIDENCE / "languages-20261227"
EVENT = EVIDENCE / "event-i18n-20261227"
# 标题、主页、满卡、单抽需券、售完列表、金币面板。首列是新流程验证用帧。
CAPTURES = {
    "zh_CN": ("70-cn-start", "71-cn-checked", "65-cn-complete-frames/005-SessionXPComplete",
              "69-cn-gacha", "66-cn-market", "67-cn-panel"),
    "zh_TW": ("13-tw-start", "14-tw-checked", "07-tw-fast", "12-tw-gacha", "09-tw-market", "10-tw-panel"),
    "en_US": ("26-en-start", "19-en-home", "20-en-fast", "25-en-gacha", "22-en-market", "23-en-panel"),
    "ja_JP": ("45-ja-guarded", "46-ja-home", "32-ja-fast", "37-ja-gacha", "34-ja-market", "35-ja-panel"),
    "ko_KR": ("58-ko-start", "59-ko-checked", "52-ko-fast", "57-ko-gacha", "54-ko-market", "55-ko-panel"),
}


class Probe:
    def __init__(self, root=DEFAULT_RESOURCE):
        self.resource = load_bundle(root)
        self.controller = OfflineController()
        self.controller.frame = read_frame(LANG / "71-cn-checked.png")
        self.tasker = Tasker()
        if not self.controller.post_connection().wait().succeeded or not self.tasker.bind(self.resource, self.controller):
            raise RuntimeError("离线控制器绑定失败")

    def run_recognition_direct(self, kind, param, image):
        return self.tasker.post_recognition(kind, param, image).wait().get().nodes[0].recognition

    def node(self, name, image, **override):
        r = self.resource.get_node_data(name)["recognition"]
        return _run_reco(self.tasker, r["type"], {**r.get("param", {}), **override}, image)

    def hit(self, name, image):
        return bool(self.node(name, image).hit)


def matched_frame(folder, run, node):
    path, = (folder / (run + "-frames")).glob(f"*-{node}.png")
    return read_frame(path)


# 活动入口、任务、剧情和确认框，全部为五语实机画面。返回图不作为点击前的依据。
ADVENTURE = {
    "zh_CN": ("01-cn-go", "03-cn-tasks", "07-cn-dialogue", "08-cn-skip"),
    "zh_TW": ("22-tw-go", "27-tw-tasks", "23-tw-dialogue", "24-tw-skip"),
    "en_US": ("30-en-go", "35-en-tasks", "31-en-dialogue", "32-en-skip"),
    "ja_JP": ("38-ja-go", "44-ja-quest-retry", "40-ja-story", "41-ja-skip-frames/003-SkipEventStoryConfirm"),
    "ko_KR": ("47-ko-go", "51-ko-tasks", "48-ko-dialogue", "49-ko-skip-frames/003-SkipEventStoryConfirm"),
}


def adventure_checks(ctx, locale):
    entry, quest, skip, confirm = ADVENTURE[locale]
    lobby = matched_frame(EVENT, entry, "IntoEventBattlePage*")
    quests = matched_frame(EVENT, quest, "QuestEventTicket")
    story = read_frame(EVENT / (skip + ".png"))
    dialog = read_frame(EVENT / (confirm + ".png"))
    model = "Korean" if locale == "ko_KR" else "Base"
    words = {}
    for name, page in (("BattleEventGo", lobby), ("BattleEventTicket", quests), ("StorySkipQuestion", dialog)):
        label = ctx.node(name + model, page)
        words[name] = [(t.text, round(t.score, 4)) for t in label.filtered_results]
    checks = {
        "go_text": bool(words["BattleEventGo"]),
        "go": ctx.hit("BattleEventLobby", lobby),
        "quest_text": bool(words["BattleEventTicket"]),
        "quest": ctx.hit("QuestEventTicket", quests),
        "skip": ctx.hit("StorySkipReady", story),
        "question_text": bool(words["StorySkipQuestion"]),
        "confirm": ctx.hit("StorySkipVerified", dialog),
        "skip_has_no_confirmation": not ctx.hit("StorySkipVerified", story),
        "no_double_skip": not ctx.hit("StorySkipReady", dialog),
        "not_skip_on_lobby": not ctx.hit("StorySkipReady", lobby),
    }
    return checks, words


def check_work_home(ctx, locale):
    """用五语原图遮住旧昵称栏，分别移除拳头、饮料、打工定位针作反例。"""
    home = CAPTURES[locale][1]
    image = read_frame(LANG / (home + ".png")).copy()
    image[68:104, 118:263] = 0
    main = ctx.node("AtHomepage_Template", image)
    opened = ctx.node("WorkAutoOpen", image)
    anchors = {}
    checks = {}
    for key in ("MainPage_Template", "NavDrink", "WorkHomePin"):
        hit = ctx.node(key, image)
        if not hit or not hit.hit or hit.box is None:
            raise ValueError(f"{locale} 遮挡昵称后缺少 {key}")
        x, y, w, h = list(hit.box)
        anchors[key] = {"score": round(hit.best_result.score, 6), "box": [x, y, w, h]}
        without = image.copy()
        without[y:y+h, x:x+w] = 0
        checks[f"work_reject_without_{key}"] = not ctx.hit("WorkAutoOpen", without)
    checks["home_without_name"] = bool(main and main.hit and list(main.box) == anchors["MainPage_Template"]["box"])
    checks["work_without_name"] = bool(opened and opened.hit and list(opened.box) == anchors["WorkHomePin"]["box"])
    return {"locale": locale, "home": home, "checks": checks, "anchors": anchors}


def check_language(ctx, locale):
    start, home, fast, gacha, market, panel = CAPTURES[locale]
    room = read_frame(LANG / (fast + ".png"))
    listing = read_frame(LANG / (market + ".png"))
    dialog = read_frame(LANG / (panel + ".png"))
    single = matched_frame(LANG, gacha, "GachaTicketOnly")
    model = "Korean" if locale == "ko_KR" else "Base"
    label = ctx.node("SessionFastLabel" + model, room)
    titles = DailyMarketPanelGuard.read_titles(ctx, dialog)
    layout = detect_layout(listing)
    roi = cell_regions(listing, layout, layout.cells[0])[1]
    sold = [t.text for t in make_ocr(ctx, listing)(roi, [".+"], DEFAULT_THRESHOLD)]
    # 只用于核对实际 0/1 与五语布局。生产选品使用同格价格条和图标。
    limit = ctx.run_recognition_direct(
        "OCR", JOCR(roi=[48, 445, 84, 23], expected=[".+"], threshold=.7), listing
    )
    order = Order("心得兑换券", COIN, 100000, "DailyMarketBuyClick", 1)
    checks = {
        "title": ctx.hit("TapToStart", matched_frame(LANG, start, "TapToStart")),
        "home": ctx.hit("AtHomepage_Template", read_frame(LANG / (home + ".png"))),
        "full": ctx.hit("SessionXPComplete", room),
        "reject_draw": not ctx.hit("SessionRemaining", room),
        "ticket": ctx.hit("GachaTicketOnly", single),
        "reject_ticket_spend": not ctx.hit("ClickFreeGacha", single),
        "market": ctx.hit("DailyMarketPageReady", listing),
        "sold_out": any(map(is_sold_out, sold)),
        "limit": any(parse_limit(t.text) == (0, 1) for t in limit.filtered_results),
        "dialog": ctx.hit("MarketPurchaseDialog", dialog),
        "item": bool(DailyMarketPanelGuard.match_unique(titles, order.name)),
        "reject_wrong_item": not DailyMarketPanelGuard.match_unique(titles, "金酒铃"),
        "quantity": read_quantity(ctx, dialog) == (1, 1),
        "amount": price_matches(ctx, dialog, order, 1),
        "cancel": ctx.hit("NavCancelPurchase", dialog),
        "reject_paid": not ctx.hit("DailyMarketBuyFreeClick", dialog),
    }
    checks.update(check_work_home(ctx, locale)["checks"])
    adventure, words = adventure_checks(ctx, locale)
    return {"locale": locale, "checks": {**checks, **adventure}, "adventure": words, "sold": sold, "titles": titles,
            "fast": [(t.text, round(t.score, 4)) for t in label.filtered_results]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=DEFAULT_RESOURCE)
    parser.add_argument("--locale", choices=CAPTURES)
    parser.add_argument("--work-home", action="store_true", help="只检查主页与打工入口的五语图标及反例")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    ctx = Probe(args.bundle)
    for locale in ([args.locale] if args.locale else CAPTURES):
        row = check_work_home(ctx, locale) if args.work_home else check_language(ctx, locale)
        print(json.dumps(row, ensure_ascii=False), flush=True)
        if not all(row["checks"].values()):
            raise RuntimeError(f"{locale} 未通过 {[k for k, ok in row['checks'].items() if not ok]}")


if __name__ == "__main__":
    main()

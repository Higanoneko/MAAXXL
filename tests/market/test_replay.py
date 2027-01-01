"""每日、打工市集及支付保护回放。控制器只有内存图片和动作记录。"""

import pytest
import json
import subprocess
import sys
from tests import ROOT

pytestmark = pytest.mark.evidence


EVIDENCE = ROOT / "DevDocs/evidence"


def test_offline_work_market_tasks(monkeypatch):
    monkeypatch.setenv("MAAXXL_LOG_LEVEL", "DEBUG")
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-m", __name__],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=210,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "仅预览 18 件，候选商品：['特卖型录']" in result.stdout, result.stdout[-1600:]
    assert "已收全当日 18 件商品" in result.stdout
    assert "读货架第 1 屏" in result.stdout and "其中价格 OCR" in result.stdout
    assert "打工市集已核齐勾选商品的全部规格" in result.stdout
    assert "已售完：['能量饮料']" in result.stdout, result.stdout[-2200:]
    line, = [line for line in result.stdout.splitlines() if "打工市集去重清单（17 格）" in line]
    assert "#2 金酒铃" in line and "#8 金酒铃" in line and line.count("已售完") == 2
    assert "#16 精华 打工代币 12,500" in line and "#17 符纹墨水 打工代币 10,000" in line
    assert "没读出来" not in line and line.count("#") == 17


def replay():
    sys.path[:0] = [str(ROOT / "tools"), str(ROOT)]
    from tools.measure.market_replay import sold_work_shelf
    from device import DEFAULT_RESOURCE, load_bundle, register_agent_customs
    from probe_pipeline import OfflineController, read_frame
    from maa.define import LoggingLevelEnum
    from maa.tasker import Tasker

    class Market(OfflineController):
        def get_features(self):
            return 0

        def click(self, x, y):
            self.clicks.append((x, y))
            self.frame = next(self.frames, self.frame)
            return True

        def swipe(self, x1, y1, x2, y2, duration):
            self.clicks.append((x1, y1, x2, y2, duration))
            self.frame = next(self.frames, self.frame)
            return True

    Tasker.set_stdout_level(LoggingLevelEnum.Off)
    resource = load_bundle(DEFAULT_RESOURCE)
    assert "Market.PaymentGuard" in register_agent_customs(resource)
    home = read_frame(EVIDENCE / "navigation-20261226/01-start.png")
    daily = read_frame(EVIDENCE / "navigation-20261226/02-market.png")
    work = read_frame(EVIDENCE / "work-market-20261226/historical-work.png")
    panel = read_frame(EVIDENCE / "work-market-20261226/historical-work-5of5.png")
    controller, tasker = Market(), Tasker()
    controller.frame = home
    assert controller.post_connection().wait().succeeded and tasker.bind(resource, controller)

    # 商务护照：第一屏的特卖型录分别是八折和原价，唯一的金币版在下一屏。
    # 分别以仅预览金币和只领免费运行，实拍免费格已售罄。两条路径都不应点开任何商品。
    evidence = EVIDENCE / "gacha-skip-20261229"
    for preview in (True, False):
        controller.frame = read_frame(evidence / "10-home.png")
        controller.frames = iter(read_frame(evidence / filename) for filename in (
            "11-market.png", "12-market-bottom.png", "14-market-return.png"))
        controller.clicks = []
        job = tasker.post_task("DailyMarket", {"DailyMarketConfig": {"attach": {
            "preview_only": preview, "buy_discount": False,
            "buy_coin": preview, "pick_coin_特卖型录": preview,
        }}}).wait()
        names = [node.name for node in job.get().nodes]
        assert job.succeeded and names[-1] == "AtHomepage_Template", (names, controller.clicks)
        assert names.count("DailyMarketSwipe") == 1 and names.count("DailyMarketPick") == 2
        assert len(controller.clicks) == 3 and controller.clicks[1] == (360, 1000, 360, 640, 400)
        assert controller.clicks[-1][0] < 87 and "MarketPanelReady" not in names

    def run(start, frames, **settings):
        controller.frame, controller.frames, controller.clicks = start, iter(frames), []
        override = {
            "WorkMarketConfig": {"attach": {"allow_scroll": False, **settings}},
            "WorkMarketBuyClick": {"next": []},  # 仅截断离线输入中缺失的奖励层
        }
        job = tasker.post_task("WorkMarket", override).wait()
        names = [node.name for node in job.get().nodes]
        assert job.succeeded, (controller.clicks, names)
        return names, controller.clicks

    # 即使保留名单，关闭兑换后仍然只预览。只有入口、页签和返回三个点击。
    names, clicks = run(home, [daily, work, home], buy_work=False, pick_work_金酒铃=True)
    assert len(clicks) == 3
    assert names[-1] == "AtHomepage_Template"
    assert "MarketPanelReady" not in names
    assert "WorkMarketHideSoldFix" not in names

    # 三件装错价只取消该格。单件装从 1/5 直达 5/5，合计 75,000 才能提交。
    one = read_frame(EVIDENCE / "work-market-20261226/historical-work-1of5.png")
    names, clicks = run(work, [home, daily, work, panel, work, one, panel], buy_work=True, pick_work_金酒铃=True)
    assert names.count("MarketPanelCancel") == 1
    assert names.count("WorkMarketBuyClick") == 1
    assert names[-1] == "WorkMarketBuyClick"
    assert names.index("TaskStartHome") < names.index("WorkMarketOpen")
    assert clicks[0][0] < 87
    assert clicks[3:6] == [(216, 497), (259, 811), (359, 683)]
    assert clicks[6] == (583, 712) and len(clicks) == 8
    x, y = clicks[-1]
    assert 380 <= x < 545 and 780 <= y < 840

    # 真实打工首末页。首屏 15 格，末屏仅 12 格完整，重叠 10 格。
    top = read_frame(EVIDENCE / "assistant-20261226/62-work-top.png")
    bottom = read_frame(EVIDENCE / "assistant-20261226/63-work-bottom.png")
    names, inputs = run(home, [daily, top, bottom, home], allow_scroll=True)
    assert names.count("WorkMarketSwipe") == 1 and names[-1] == "AtHomepage_Template", names
    assert inputs[2] == (360, 1000, 360, 640, 400)
    assert len(inputs) == 4 and inputs[-1][0] < 87

    # 03:23 的勾选组合。两种金酒铃与虹石都售罄，只需进市集、切页签、返回。
    sold = sold_work_shelf()
    settings = dict(allow_scroll=True, buy_work=True, pick_work_金酒铃=True, pick_work_虹石=True)
    names, inputs = run(home, [daily, sold, home], **settings)
    assert names.count("WorkMarketPick") == 1 and names[-1] == "AtHomepage_Template"
    assert "MarketPanelReady" not in names and "WorkMarketSwipe" not in names and len(inputs) == 3

    # 初始勾选隐藏时，从实拍复用勾选框区域。提前收尾仍要还原并复核原设置。
    checked = work.copy()
    pipeline = ROOT / "assets/resource/base/pipeline/market/daily.json"
    checkbox = json.loads(pipeline.read_text(encoding="utf8"))["DailyMarketCheckedBox"]
    x, y, w, h = checkbox["recognition"]["param"]["roi"]
    source = read_frame(EVIDENCE / "daily-market/checkbox-checked.png")
    checked[y:y+h, x:x+w] = source[y:y+h, x:x+w]
    names, inputs = run(home, [daily, checked, sold, checked, home], **settings)
    assert names.count("WorkMarketHideSoldFix") == names.count("WorkMarketHideSoldRestore") == 1
    assert names.index("WorkMarketHideSoldRestore") < names.index("WorkMarketRestoreConfirmed")
    assert names[-1] == "AtHomepage_Template" and len(inputs) == 5
    assert "WorkMarketSwipe" not in names and "MarketPanelReady" not in names

    # 再选末排的符纹墨水就必须滑动。故意给出不相符的金酒铃面板，核对取消后不提交。
    names, inputs = run(home, [daily, sold, bottom, panel, bottom, home], pick_work_符纹墨水=True, **settings)
    assert names.count("WorkMarketSwipe") == names.count("MarketPanelCancel") == 1
    assert names.index("WorkMarketSwipe") < names.index("MarketPanelCancel")
    assert names[-1] == "AtHomepage_Template" and "WorkMarketBuyClick" not in names
    assert len(inputs) == 6 and inputs[2] == (360, 1000, 360, 640, 400)


if __name__ == "__main__":
    replay()

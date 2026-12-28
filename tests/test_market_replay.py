"""打工市集入口和付款确认的真实框架回放。控制器只有内存图片和动作记录。"""

from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "DevDocs/evidence"


def test_offline_work_market_tasks():
    result = subprocess.run(
        [sys.executable, "-X", "utf8", __file__],
        cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=210,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    line, = [line for line in result.stdout.splitlines() if "打工市集去重清单（17 格）" in line]
    assert "#2 金酒铃" in line and "#8 金酒铃" in line and line.count("已售完") == 2
    assert "#16 精华 打工代币 12,500" in line and "#17 符纹墨水 打工代币 10,000" in line
    assert "没读出来" not in line and line.count("#") == 17


def replay():
    sys.path.insert(0, str(ROOT / "tools"))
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

    # 有名单但缺少明确授权，默认仍只预览。只有入口、页签和返回三个点击。
    names, clicks = run(home, [daily, work, home], pick_work_金酒铃=True)
    assert len(clicks) == 3
    assert names[-1] == "AtHomepage_Template"
    assert "WorkMarketPanelReady" not in names
    assert "WorkMarketHideSoldFix" not in names

    # 同一张 75,000、5/5 面板对第一格金酒铃单价 35,000 不符，对第二格 15,000 符合。
    names, clicks = run(work, [home, daily, work, panel, work, panel], buy_work=True, pick_work_金酒铃=True)
    assert names.count("WorkMarketPanelCancel") == 1
    assert names.count("WorkMarketBuyClick") == 1
    assert names[-1] == "WorkMarketBuyClick"
    assert names.index("TaskStartHome") < names.index("WorkMarketOpen")
    assert clicks[0][0] < 87
    assert clicks[3:6] == [(216, 497), (259, 811), (359, 683)]
    assert len(clicks) == 7
    x, y = clicks[-1]
    assert 380 <= x < 545 and 780 <= y < 840

    # 真实打工首末页。首屏 15 格，末屏仅 12 格完整，重叠 10 格。
    top = read_frame(EVIDENCE / "assistant-20261226/62-work-top.png")
    bottom = read_frame(EVIDENCE / "assistant-20261226/63-work-bottom.png")
    names, inputs = run(home, [daily, top, bottom, bottom, bottom, home], allow_scroll=True)
    assert names.count("WorkMarketSwipe") == 3 and names[-1] == "AtHomepage_Template", names
    assert inputs[2:5] == [(360, 1000, 360, 640, 400)] * 3
    assert len(inputs) == 6 and inputs[-1][0] < 87


if __name__ == "__main__":
    replay()

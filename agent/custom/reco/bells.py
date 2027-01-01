"""限时礼包的轮播去重与同帧虹石余额检查。"""

import cv2
from maa.custom_recognition import CustomRecognition

from market.wallet import balance
from utils.session import session_of


class BellFunds(CustomRecognition):
    name = "Bell.Funds"

    def analyze(self, context, argv):
        price = {"BellEnough300": 300, "BellEnough400": 400, "BellShort300": 300, "BellShort400": 400}.get(argv.node_name)
        if price is None:
            return None
        amount = balance(argv.image, "diamond")
        if amount is None or (amount < price) != argv.node_name.startswith("BellShort"):
            return None
        return self.AnalyzeResult(box=[603, 89, 85, 28], detail={"price": price, "balance": amount})


class BellCarousel(CustomRecognition):
    name = "Bell.Carousel"

    def analyze(self, context, argv):
        seen = session_of(argv.task_detail.task_id).bell_banners
        banner = argv.image[1030:1102, 270:431]
        if banner.shape[:2] != (72, 161) or banner.std() < 20:
            return None
        # 上一张还没切走时既不重复点，也不当作已转完。跨过不同礼包后再次遇到旧图才结束。
        def same(item):
            return cv2.matchTemplate(banner, item, cv2.TM_CCOEFF_NORMED)[0, 0] >= 0.95

        if seen and same(seen[-1]):
            return None
        repeated = any(same(item) for item in seen)
        if argv.node_name == "BellNewBanner" and not repeated:
            seen.append(banner.copy())
        elif argv.node_name != "BellSeenBanner" or not repeated:
            return None
        return self.AnalyzeResult(box=[270, 1030, 161, 72], detail={"banners": len(seen)})

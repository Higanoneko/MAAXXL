"""只适用于已取证的 21 层秘境。宝箱档位独立于通关判断。"""
from __future__ import annotations

from dataclasses import dataclass, replace
import re
import unicodedata

LAST_FLOOR = 21
MAX_STARS = LAST_FLOOR * 3
RESULTS = {f"Expedition{word}Star{'s' if index != 1 else ''}": index
           for index, word in enumerate(("Zero", "One", "Two", "Three"))}


def read_value(detail, *, total=False) -> int | None:
    """仅读取本节点指定的 OCR 子结果。忽略底图、其他文字及不确定的值。"""
    result = getattr(detail, "best_result", None)
    if detail and detail.hit and detail.algorithm == "OCR":
        text = unicodedata.normalize("NFKC", getattr(result, "text", "")).strip()
        match = (re.fullmatch(r"([0-9]{1,2})", text) if total
                 else re.search(r"[-—–－]\s*([0-9]{1,2})$", text))
        if match:
            value = int(match[1])
            if (0 <= value <= MAX_STARS if total else 1 <= value <= LAST_FLOOR):
                return value
        return None
    for child in getattr(result, "sub_results", ()):
        if child.hit and (value := read_value(child, total=total)) is not None:
            return value
    return None


@dataclass(frozen=True)
class Expedition:
    floor: int | None = None
    stars: int | None = None
    total: int | None = None

    def advance(self, node: str, value: int | None) -> Expedition:
        if node == "ExpeditionReady":
            if value is None or not 1 <= value <= LAST_FLOOR:
                raise ValueError("无法确认秘境楼层")
            if self.floor is not None and (self.stars != 3 or value != self.floor + 1):
                raise ValueError("下一层与上次三星结算不连续")
            return Expedition(floor=value)
        if node == "ExpeditionSettled":
            return replace(self, total=value)
        if node not in RESULTS or self.floor is None or self.stars is not None:
            raise ValueError("缺少对应的秘境准备页")
        if value is not None and self.floor != value:
            raise ValueError("结算楼层与准备页不一致")
        return replace(self, stars=RESULTS[node])

    @property
    def cleared(self) -> bool | None:
        if self.total == MAX_STARS:
            return True
        if self.floor == LAST_FLOOR and self.stars is not None:
            return self.stars > 0
        if self.floor is None:
            return None
        return False if self.stars is not None else None

    def summary(self, language: str) -> str:
        # 总星不足 63 且本轮没打关，无法推断之前打到第几层。
        floor = self.floor or (LAST_FLOOR if self.total == MAX_STARS else "?")
        stars = self.stars if self.stars is not None else "—"
        total = self.total if self.total is not None else "?"
        template, outcomes = {
            "zh_cn": ("秘境探险 · 第 {} 层 · 本轮末战 {} 星 · 合计 {}/63 星 · {}", ("未通关", "已通关", "通关状态待确认")),
            "zh_tw": ("秘境探險 · 第 {} 層 · 本輪末戰 {} 星 · 合計 {}/63 星 · {}", ("未通關", "已通關", "通關狀態待確認")),
            "en_us": ("Expedition · Floor {} · Last battle {}★ · Total {}/63★ · {}", ("Not cleared", "Cleared", "Clear status unknown")),
            "ja_jp": ("秘境探検 · 第{}層 · 最終戦 {}★ · 合計 {}/63★ · {}", ("未クリア", "クリア済み", "クリア状況不明")),
            "ko_kr": ("비경 탐험 · {}층 · 마지막 전투 {}★ · 합계 {}/63★ · {}", ("미완료", "완료", "완료 여부 미확인")),
        }.get(language.lower().replace("-", "_"), ("Expedition · Floor {} · {}★ · {}/63★ · {}", ("Not cleared", "Cleared", "Unknown")))
        return template.format(floor, stars, total, outcomes[2 if self.cleared is None else int(self.cleared)])

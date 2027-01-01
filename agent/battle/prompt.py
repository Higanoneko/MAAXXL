"""按跳过确认框内的剧情概要识别重复。只比较同一任务、同一战斗进度的连续确认。"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np


GUARDS = frozenset(("StoryMainPrompt", "StoryEventPrompt", "StoryBattlePrompt"))
# 只有战斗开始或实际结算才能重置同名剧情。翻页、重新点 NEW 和转场重试都不算通关。
MILESTONES = frozenset((
    "StartBattle_Auto_Main_Story", "StartBattle_Auto_Event_Story", "StartBattleCheckIfAtBattleLevel_Auto_Battle_Only",
    "CheckBattleFinish_Auto_Main_Story", "CheckBattleFinish_Auto_Event_Story", "CheckBattleFinish_Auto_Battle_Only",
))


def summary_ink(frame: np.ndarray) -> np.ndarray:
    """复用 StorySkipSummary 的内容区，二值化后只保留深色字形，不读语言和背景。"""
    gray = cv2.cvtColor(frame[508:662, 122:600], cv2.COLOR_BGR2GRAY)
    return cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[1]


def similarity(before: np.ndarray, after: np.ndarray) -> float:
    return float(cv2.matchTemplate(before, after, cv2.TM_CCORR_NORMED)[0, 0])


@dataclass
class PromptHistory:
    """只存一张概要字形，同一段允许首次确认及两轮重试。"""

    previous: np.ndarray | None = field(default=None, repr=False)
    key: tuple[str, int] | None = None
    attempts: int = 0

    def allow(self, mask: np.ndarray, branch: str, milestone: int) -> bool:
        key = (branch, milestone)
        if self.key != key or self.previous is None or similarity(self.previous, mask) < 0.92:
            self.previous = mask
            self.key = key
            self.attempts = 0
        self.attempts += 1
        return self.attempts <= 3

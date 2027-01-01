"""一次打开选人页的临时计划。只返回节点和当前帧点击框，不操作控制器。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from numpy import ndarray

from .offers import Requirement
from .catalog import TITLE_ROI
from .picker_vision import (
    COLUMNS, OFFSET, Card, agrees, available, picker_page, picker_slots, read_card, seated, similarity,
    single_unexpected_member,
)
from .rounds import Draft, Job, Pool

READ = "DispatchPickRead"
ADD = "DispatchPickMember"
STALE = "DispatchPickStale"
MORE = "DispatchPickMore"
TOP = "DispatchPickTop"
CONFIRM = "DispatchPickConfirm"
CANCEL = "DispatchPickCancel"
# 首排和后续候选按实际卡面去重。无可识别组合时交给单项编队再验绿，不能滚动整座角色库。
MAX_ROWS = 5
# 分班首次观察最多 8 排，已确认在岗的伙伴不加入名单。按内容停止，不以固定滑动距离判底。
SURVEY_ROWS = 8
# tools.measure.work_picker 复核打开空队和回顶时首排徽章的中心。只用于决定是否先回顶一次。
FIRST_BADGE_Y = 782
MAX_MOVES = MAX_ROWS * 3
FRAME = [0, 0, 720, 1280]


def _locate(card: Card, row: tuple[Card, ...]) -> Card | None:
    hits = [other for other in row if card.same(other)]
    return hits[0] if len(hits) == 1 else None


def _same_row(a, b):
    return len(a) == len(b) and all(x.same(y) for x, y in zip(a, b))


def _same_position(previous, current):
    return (bool(previous) and _same_row(previous, current)
            and all(abs(a.x-b.x) <= 2 and abs(a.y-b.y) <= 2 for a, b in zip(previous, current)))


def _title(image):
    x, y, w, h = TITLE_ROI
    return image[y+OFFSET:y+OFFSET+h, x:x+w]


@dataclass
class Picker:
    need: Requirement
    upcoming: tuple[Requirement, ...]
    note: Callable[[str], None]
    draft: Draft | None = None
    route: str = ""
    rows: list[tuple[Card, ...]] = field(default_factory=list)
    pending: tuple[Card, ...] = ()
    selected: tuple[Card, ...] = ()
    focus: Card | None = None
    window_title: ndarray | None = field(default=None, repr=False)
    lost_window: bool = False
    waiting_for_card: bool = False
    moving_card: Card | None = field(default=None, repr=False)
    moves: int = 0
    retries: int = 0
    clicked_at: float | None = None
    confirmed: bool = False
    survey: bool = False
    whole_shift: bool = False
    stalled: int = 0
    settling: bool = True
    last_row: tuple[Card, ...] | None = field(default=None, repr=False)
    unexpected: ndarray | None = field(default=None, repr=False)
    empty_since: float | None = None

    @property
    def interrupted(self) -> bool:
        return self.survey and (self.unexpected is not None or self.empty_since is not None)

    def _lose_window(self, reason: str) -> None:
        self.lost_window = True
        self.note(f"{'只读预览' if self.survey else '选人'}{reason}，停止操作并保留现场")

    @property
    def move_limit(self) -> int:
        return SURVEY_ROWS * 3 if self.survey or self.whole_shift else MAX_MOVES

    def __post_init__(self):
        if self.draft is None:
            self.draft = Draft(Pool(), (Job(self.need, (0, 0), None),), self.note, reserve=self.upcoming)

    def _matches(self, image, cards, *, ready=False):
        count = sum(c.member.matches(self.need.kind) for c in cards)
        return seated(image, cards) and agrees(image, self.need, count, ready=ready)

    def _same_picker(self, image) -> bool:
        """每次开窗只认领一次。先看清原任务空槽，再接受后续翻排或选人。"""
        title = _title(image)
        if self.window_title is None:
            if (self.survey and self.moves) or not self._matches(image, ()):
                if picker_slots(image):
                    self._lose_window("初见窗口已有成员")
                return False
            self.window_title = title.copy()
        elif similarity(title, self.window_title) < 0.98:
            self._lose_window("的任务标题已变化")
            return False
        return True

    @property
    def _before_first_click(self) -> bool:
        return not self.selected and self.clicked_at is None and not self.retries

    def _untouched(self, image) -> bool:
        """仅允许本班首个角色尚未点过时，退出同一个空队编辑页。"""
        return (self.whole_shift and not self.survey and self.waiting_for_card
                and self._before_first_click and self.focus is not None
                and picker_slots(image) == () and self._matches(image, ()))

    def _member(self, image, now):
        """滑动结束后卡排仍可能回弹。只追踪原列的同一张卡，坐标取自最后一次确认。"""
        target = self.focus
        if target is None or self.clicked_at is not None:
            self.moving_card = None
            return None
        column = min(COLUMNS, key=lambda cx: abs(cx - target.x))
        hit = read_card(image, column)
        same = hit is not None and hit.same(target)
        if self.waiting_for_card or not same or abs(hit.y - target.y) > 2:
            if not self.waiting_for_card:
                if hit is None:
                    reason = f"原纵坐标 {target.y}，未读到完整卡片"
                elif not same:
                    reason = f"卡面或加成不符，原纵坐标 {target.y}，当前 {hit.y}"
                else:
                    reason = f"纵坐标从 {target.y} 变为 {hit.y}"
                self.note(f"选人第 {COLUMNS.index(column) + 1} 列{reason}，等待原卡稳定")
                self.waiting_for_card = True
            previous, self.moving_card = self.moving_card, hit if same else None
            if not same or previous is None or not _same_position((previous,), (hit,)):
                return None
            self.note(f"已复核原卡，按当前卡位选择，纵坐标 {hit.y}")
        self.focus, self.clicked_at = hit, now
        self.waiting_for_card, self.moving_card = False, None
        return hit.click

    def _settled(self, row: tuple[Card, ...]) -> bool:
        """开窗和翻排后都要连续看到相同的卡和位置。无完整行时不采样、不假定已到底。"""
        if not self.settling:
            return True
        prior, self.last_row = self.last_row, row
        if not _same_position(prior, row):
            return False
        self.settling, self.last_row = False, None
        return True

    def _plan(self, row):
        fresh = row and not any(_same_row(row, old) for old in self.rows)
        strict = self.whole_shift or self.survey
        if fresh:
            self.rows.append(row)
            self.stalled = 0
        elif strict and self.stalled < 1 and self.moves < self.move_limit:
            # 一次滑动可能落回同一排。补滑一次，只按不同卡面计数，不重复记人。
            self.stalled += 1
            return MORE
        last = not fresh or len(self.rows) >= (SURVEY_ROWS if strict else MAX_ROWS)
        if self.survey:
            # 整班预览只读卡面，绝不选人。关闭后在同一列表中执行一次联合求解。
            for card in row:
                self.draft.pool.remember(card, self.draft.jobs[0].category)
            if fresh and len(self.rows) == 1:
                self.note(f"预览首排已记录 {len(row)} 位候选，复核原排后再翻页")
            if not last:
                return MORE
            self.draft.pool.scouted = True
            self.note(f"本次分班预览 {len(self.rows)} 排，核实 {len(self.draft.pool.people)} 位伙伴")
            return CANCEL
        advice = self.draft.decide(row, len(self.rows), last=last)
        if self.whole_shift and advice.missing:
            return CANCEL if last else MORE
        if advice.more:
            return MORE
        picked = advice.cards
        if advice.missing:
            self.note(f"已见伙伴仍缺 {advice.missing} 个条件名额，后续队伍按实机重核")
        if not picked:
            return CANCEL
        backup = sum(not c.member.worker for c in picked)
        self.note(f"核实 {len(self.draft.seen)} 位候选，选用 {len(picked)} 人，"
                  f"同人双加成 {sum(c.member.double for c in picked)}，"
                  f"基础加成 {sum(c.member.base for c in picked)}，XL/XXL 条件补位 {backup} 人")
        self.pending = picked
        return self._seek(row)

    def _seek(self, row):
        """先用当前可见的目标。回到首排后按需向下，不重复预选和计分。"""
        for card in self.pending:
            if hit := _locate(card, row):
                self.focus = hit
                return ADD
        if self.moves >= self.move_limit:
            return CANCEL
        targets = [i for i, old in enumerate(self.rows)
                   if any(_locate(card, old) for card in self.pending)]
        here = next((i for i, old in enumerate(self.rows)
                     if any(_locate(card, old) for card in row)), None)
        if not targets or not row:
            return TOP if self.route != TOP else CANCEL
        return MORE if here is not None and here < min(targets) else TOP

    def _observe(self, image, now):
        if self.clicked_at is not None:
            # 卡片是切换键。只有原卡仍可选且已选槽完全没变，才能认定这次点击丢失。
            expected = (*self.selected, self.focus)
            if not self._matches(image, expected):
                if now - self.clicked_at < 1.2:
                    return ""
                if (self.retries < 2 and self._matches(image, self.selected)
                        and _locate(self.focus, available(image))):
                    self.retries += 1
                    self.clicked_at = None
                    return ADD
                return CANCEL
            self.selected = expected
            self.pending = tuple(c for c in self.pending if not c.same(self.focus))
            self.focus, self.clicked_at, self.retries = None, None, 0
            if not self.pending:
                return CONFIRM if self._matches(image, self.selected, ready=True) else CANCEL
        elif not self._matches(image, self.selected):
            # 首帧已经有人或实际选人过程中出现冲突，均不能走只读取消。
            if (self.survey and self.settling and self.route == MORE and self.moves
                    and not self.selected and not self.pending and self.focus is None):
                self.unexpected = single_unexpected_member(image, self.need)
                if self.unexpected is not None:
                    self.note("只读翻排后首槽意外出现一人，停止采集，复核原窗口后仅取消")
                    return CANCEL
            if self.survey:
                self._lose_window("的空槽或加成条件不符")
            return ""
        row = available(image)
        if not self.rows and any(abs(card.x - x) > 2 for card, x in zip(row, COLUMNS)):
            # 空队初见时卡片从左到右连续排列。缺首格或中间漏卡时不能把残排记作首排。
            row = ()
        if self.survey and not row:
            # 仍在原空队但卡片迟迟未就绪。沿用选人回执的等待，不能凭空排判底。
            if self.empty_since is None:
                self.empty_since = now
            if now - self.empty_since >= 1.2:
                self.note("预览等待后仍无完整卡片，取消并丢弃本次采集")
                return CANCEL
            self.last_row = None
            return ""
        self.empty_since = None
        if not self._settled(row):
            return ""
        if not self.rows and not self.moves and row and all(c.y != FIRST_BADGE_Y for c in row):
            self.note("打开选人页时卡排偏离顶部，先回顶一次再读首排")
            return TOP
        if self.pending:
            return self._seek(row)
        return self._plan(row)

    def check(self, name, image, now) -> list[int] | None:
        """第一帧决策，下一帧独立确认所在页面和动作对象。确认后不再接受任何选人动作。"""
        if self.confirmed or self.lost_window:
            return None
        if not picker_page(image):
            # 动画中短暂缺少分隔栏或按钮时不作决定。再次出现仍须核对原任务和空队。
            # 已决定取消时不能跨窗口继续操作，必须保持原有的失效保护。
            self.last_row = None
            self.moving_card = None
            if self.route == CANCEL and (self.survey or self.waiting_for_card):
                self._lose_window("取消前窗口已消失")
            return None
        if self.window_title is None and name != READ:
            return None
        if not self._same_picker(image):
            self.last_row = None
            return None
        if (self._before_first_click and (self.route == ADD or self.waiting_for_card)
                and picker_slots(image)):
            self._lose_window("点击首位前已有成员")
            return None
        if name == READ:
            if self.route == CANCEL:
                return None
            route = self._observe(image, now)
            if not route:
                return None
            self.route = route
            return FRAME
        if name == STALE:
            if self.route != ADD or not self._untouched(image):
                return None
            self.note("首个目标未能复核，未点击任何成员，复查原空队后取消本项")
            self.route = CANCEL
            return FRAME
        if name != self.route:
            return None
        if name == CANCEL:
            if self.waiting_for_card and not self._untouched(image):
                return None
            if self.unexpected is not None:
                face = single_unexpected_member(image, self.need)
                if face is None or similarity(face, self.unexpected) < 0.97:
                    self._lose_window("取消前首槽成员已变化")
                    return None
            elif self.survey and not self._matches(image, ()):
                self._lose_window("取消前空队状态已变化")
                return None
            self.confirmed = True
            return [191, 1188, 153, 46]
        if not self._matches(image, self.selected, ready=name == CONFIRM):
            self.moving_card = None
            return None
        if name == ADD:
            return self._member(image, now)
        if name == CONFIRM and self.selected and not self.pending and self.clicked_at is None:
            self.confirmed = True
            return [376, 1188, 153, 46]
        if name in (MORE, TOP) and self.moves < self.move_limit:
            if name == MORE and len(self.rows) == 1 and not self.selected and not self.pending:
                # 首排登记后列表若仍在移动，不能把该帧当成继续上滑的许可。
                if not _same_position(self.rows[0], available(image)):
                    return None
            self.moves += 1
            self.settling, self.last_row = True, None
            return FRAME
        return None

    def matches_detail(self, image) -> bool:
        return (self.confirmed and self.route == CONFIRM and bool(self.selected)
                and seated(image, self.selected, detail=True))

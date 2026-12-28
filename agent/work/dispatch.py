"""打工的全表扫描、空队预选与逐项派遣回执。只决定下一节点，不操作设备。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Callable

from numpy import ndarray

from utils.game_day import server_day

from .offers import STICKER, TICKETS, condition_name, expected, prize_name
from .planner import WorkItem, demand, dominated, merge_pages, plan
from .vision import RowSample, TeamInfo, WorkRow

Page = tuple[WorkItem, ...]


def page_items(rows: tuple[WorkRow, ...]) -> Page:
    if not rows or any(b.top - a.top not in range(162, 167) for a, b in zip(rows, rows[1:])):
        raise ValueError("列表存在缺行或间距异常")
    return tuple(WorkItem(r.fingerprint, r.reward, r.status, r.grade) for r in rows)


def locate(board: Page, page: Page) -> int:
    starts = [i for i in range(len(board) - len(page) + 1) if board[i:i+len(page)] == page]
    if len(starts) != 1 or not page:
        raise ValueError("当前页无法在全表中唯一定位")
    return starts[0]


def short_advance(page: Page, before: tuple[int, ...], after: tuple[int, ...]) -> bool:
    """同一组完整行整体上移不到一行。只能再滑动复核，不能当成新页或末页。"""
    if len(page) < 2 or len(before) != len(after) or len(after) != len(page):
        return False
    # 相同内容若也能拼出部分重叠，可能是别处的重复行。
    if any(page[-n:] == page[:n] for n in range(1, len(page))):
        return False
    shifts = tuple(a - b for a, b in zip(before, after, strict=True))
    pitch = min(b - a for tops in (before, after) for a, b in zip(tops, tops[1:]))
    return 0 < min(shifts) and max(shifts) < pitch and max(shifts) - min(shifts) <= 1


def verify_receipt(previous: Page, current: Page, index: int) -> bool:
    """派遣后可能重排。除目标的一次 available → running 外，整表必须相同。"""
    expected = list(previous)
    item = expected[index]
    if item.status != "available":
        return False
    expected[index] = replace(item, status="running")
    return Counter(expected) == Counter(current)


def batch_receipt(previous: Page, current: Page, vacancies: int) -> int:
    """只认可原表中若干个可派实例变为在岗。官方只勾选一部分时逐项补齐。"""
    def by_status(items, status):
        return Counter(replace(item, status="available") for item in items if item.status == status)

    before, after = by_status(previous, "available"), by_status(current, "available")
    if (not after <= before or not 0 < len(previous) == len(current)
            or not 0 < (before - after).total() <= vacancies
            or by_status(previous, "running") + (before - after) != by_status(current, "running")
            or by_status(previous, "completed") != by_status(current, "completed")):
        raise ValueError("一键打工前后列表不符或未确认派遣，不重试提交")
    return (before - after).total()


@dataclass
class Dispatch:
    limit: int
    note: Callable[[str], None]
    quick: bool = False
    day: str = field(default_factory=server_day)
    phase: str = "top"
    previous: Page = ()
    pages: list[Page] = field(default_factory=list)
    board: Page = ()
    details: dict[int, TeamInfo] = field(default_factory=dict)
    rejected: set[int] = field(default_factory=set)
    scarce: set[str] = field(default_factory=set)
    selected: TeamInfo | None = None
    pending_formation: TeamInfo | None = None
    empty_since: float | None = None
    target: int | None = None
    planned: int | None = None
    sent: int = 0
    confirming: bool = False
    batching: bool = False
    unknown_conditions: dict[tuple[int, bool], ndarray] = field(default_factory=dict, repr=False)
    # 只给安全的滑动操作重试。方向和到目标行的距离用全表行号计算。
    seek_gap: int = 0
    scroll_retries: int = 0
    team: TeamInfo | None = None
    crop: object = None
    rows: tuple[WorkRow, ...] = ()
    pending_rows: tuple[WorkRow, ...] = ()
    pending_partial: bool = False
    trailing_partial: bool = False
    previous_tops: tuple[int, ...] = ()
    summary: str = ""
    samples: dict[str, tuple[str | None, RowSample]] = field(default_factory=dict, init=False, repr=False)
    aliases: dict[str, str] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self):
        if type(self.limit) is not int or not 1 <= self.limit <= 5 or type(self.quick) is not bool:
            raise ValueError("请设置 1 至 5 项打工目标以及有效的编队方式")

    @property
    def running(self) -> int:
        return sum(item.status == "running" for item in self.board)

    def report(self, language: str = "zh_cn", *, shortfall: bool = False) -> str:
        """展示最近一次完整列表确认的数量。首次扫描和派遣复查共用同一口径。"""
        formats = {
            "zh_cn": ("在岗 {} 项，目标 {} 项，本次新派 {} 项", "，还差 {} 项，无可确认的候选"),
            "zh_tw": ("在崗 {} 項，目標 {} 項，本次新派 {} 項", "，還差 {} 項，未找到可確認的候選"),
            "en_us": ("Active jobs {}/{} · Newly assigned {}", ". {} more needed. No eligible jobs confirmed."),
            "ja_jp": ("稼働中{}件、目標{}件、今回の派遣{}件", "。あと{}件必要ですが、候補を確認できませんでした。"),
            "ko_kr": ("진행 중 {}건, 목표 {}건, 이번 파견 {}건", ". {}건이 더 필요하지만 가능한 후보를 확인하지 못했습니다."),
        }
        header, missing = formats.get(language.lower().replace("-", "_"), formats["zh_cn"])
        active = self.running
        result = header.format(active, self.limit, self.sent)
        return result + (missing.format(self.limit - active) if shortfall and active < self.limit else "")

    def guard(self):
        if self.day != server_day():
            raise ValueError("打工列表已跨服日，停止本次操作")

    def _page(self, rows: tuple[WorkRow, ...]) -> Page:
        """仅初次建表能新增参照。之后点行、空队预选、提交复核都对照同一个原样本。"""
        result = []
        learn = self.phase in ("top", "bottom") and not self.confirming and not self.board
        for item, row in zip(page_items(rows), rows):
            if row.sample is None:  # 仅有离散指纹时沿用严格相等
                result.append(item)
                continue
            matches = [key for key, (reward, sample) in self.samples.items()
                       if reward == row.reward and sample.matches(row.sample)]
            if len(matches) > 1:
                raise ValueError("打工行匹配多个参照，无法确认身份")
            known = self.aliases.get(item.key)
            if known is not None and matches != [known]:
                raise ValueError("打工行指纹与奖励或原始投影冲突")
            if matches:
                key, = matches
            elif learn:
                key = item.key
                self.samples[key] = (row.reward, row.sample)
            else:
                raise ValueError("出现全表以外的打工行，不继续派遣")
            if learn:
                self.aliases[item.key] = key
            result.append(replace(item, key=key))
        return tuple(result)

    def observe(self, rows: tuple[WorkRow, ...], partial: bool) -> bool:
        """连续两帧同一位置、内容、状态、下缘，才让扫描动作使用本帧。未停稳的行不参与建表。"""
        previous, was_partial = self.pending_rows, self.pending_partial
        self.pending_rows, self.pending_partial = rows, partial
        if not rows or len(rows) != len(previous) or was_partial != partial:
            return False
        for a, b in zip(previous, rows, strict=True):
            if a.top != b.top or a.reward != b.reward or a.grade != b.grade or a.status != b.status or b.status == "unknown":
                return False
            if a.sample is not None and b.sample is not None:
                if not a.sample.matches(b.sample):
                    return False
            elif a.fingerprint != b.fingerprint:
                return False
        self.pending_rows = ()
        self.rows, self.trailing_partial = rows, partial
        return True

    def _retry_scroll(self, node: str, reason: str) -> str:
        if self.scroll_retries >= 2:
            raise ValueError(f"{reason}，两次重试未前进，停止打工")
        self.scroll_retries += 1
        self.note(f"{reason}，重试滑动 {self.scroll_retries}/2")
        return node

    def _reuse(self, board: Page) -> None:
        """只迁移空队资料。重复行只有全部资料相同才可跨重排复用。"""
        known: dict[WorkItem, list[TeamInfo]] = {}
        for i, team in self.details.items():
            known.setdefault(self.board[i], []).append(team)
        counts = Counter(self.board)
        reusable = {item: options[0] for item, options in known.items()
                    if counts[item] == len(options) and len(set(options)) == 1
                    and options[0].need.kind is not None and options[0].need.count is not None}
        self.details = {i: reusable[item] for i, item in enumerate(board)
                        if item.status == "available" and item in reusable}
        self.rejected.clear()
        self.planned = None
        self.unknown_conditions.clear()
        self.pending_formation = self.team = self.selected = None
        self.empty_since = None
        self.crop = None
        if self.details:
            self.note(f"已按行内容复用 {len(self.details)} 项空队条件，丢弃上一轮的人员与加成")

    def _missing(self):
        return [i for i, row in enumerate(self.board) if row.status == "available" and i not in self.details]

    def _select(self) -> int | None:
        if self.planned is not None:
            return self.planned
        options = {i: t for i, t in self.details.items() if i not in self.rejected}
        order = plan(options, self.limit - self.running, scarce=frozenset(self.scarce))
        if not order:
            return None
        self.planned = order[0]
        needs = [options[i].need for i in order]
        named = {n.kind for n in needs}
        demands = "、".join(f"{condition_name(k)} {n} 人" for k, n in demand(needs).items() if k in named)
        self.note(f"预选顺序 {[i+1 for i in order]}，条件需求 {demands or '未读全'}")
        return self.planned

    def _next_row(self, start: int, length: int) -> int | None:
        missing = self._missing()
        if missing:
            # 从当前屏扫起，优先读同屏空队，减少重复滑动。
            return min(missing, key=lambda i: (max(start-i, i-(start+length-1), 0), i))
        return self._select()

    def observe_formation(self, team: TeamInfo, now: float) -> bool:
        """慢动画不能把过渡中的一人误当作最终成员。成队复读，空队再给一次完整转场时间。"""
        if self.phase != "forming" or self.target is None or self.target not in self.details:
            return False
        previous, self.pending_formation = self.pending_formation, team
        if team.formed is not False:
            self.empty_since = None
        if team.formed is None or not team.matches_empty(self.details[self.target]):
            return False
        if team.formed is False:
            if self.empty_since is None:
                self.empty_since = now
            return previous == team and now - self.empty_since >= 5
        return previous == team and team.eligible

    def scan(self, rows: tuple[WorkRow, ...]) -> str:
        self.guard()
        page = self._page(rows)
        tops = tuple(r.top for r in rows)
        previous_tops, self.previous_tops = self.previous_tops, tops
        stable = tops == previous_tops
        if any(item.status == "unknown" for item in page):
            raise ValueError("存在未确认的打工状态，保留现场")
        if self.phase == "top":
            # 首行完整且再次向上翻页内容不变，才从这里开始累计。
            if self.previous != page:
                self.previous = page
                self.scroll_retries = 0
                return "DispatchUp"
            if not stable or abs(rows[0].top - 226) > 3:
                return self._retry_scroll("DispatchUp", "未回到列表顶部")
            self.scroll_retries = 0
            self.pages = [page]
            self.phase = "bottom"
            return "DispatchDown"
        if self.phase == "bottom":
            if page != self.pages[-1]:
                if page in self.pages:
                    raise ValueError("翻页顺序异常")
                self.pages.append(page)
                self.scroll_retries = 0
                return "DispatchDown"
            if not stable:
                # 实拍 095→097 同页回弹一像素。此时不建表，不计入派遣，要求额外复读到完全稳定。
                if max(abs(a - b) for a, b in zip(tops, previous_tops, strict=True)) <= 1:
                    return self._retry_scroll("DispatchDown", "末屏位置仍有一像素偏移")
                # 第 45 组 014→016 的五行同向移动 21～22 像素，尚需再滑一次确认到底。
                if not self.trailing_partial and short_advance(page, previous_tops, tops):
                    return self._retry_scroll("DispatchDown", "末屏仍在向上移动，继续核对")
                raise ValueError("末屏内容相同但位置未稳定，拒绝建表和派遣")
            if self.trailing_partial:
                return self._retry_scroll("DispatchDown", "末屏还有截断行，无法判底")
            self.scroll_retries = 0
            board = merge_pages(self.pages, first=self.previous, last=page)
            if self.confirming:
                if self.batching:
                    self.sent += batch_receipt(self.board, board, self.limit - self.running)
                    self.batching = False
                elif self.target is None or not verify_receipt(self.board, board, self.target):
                    raise ValueError("未确认目标已变为进行中，不重试提交")
                else:
                    self.sent += 1
                self.confirming = False
            # 列表与回执只属于本次 task_id，不读写用户档案。
            self.guard()
            self.note(f"本轮已核实完整打工列表，共 {len(board)} 行")
            self._reuse(board)
            self.board = board
            self.phase = "inspect"
            self.target = None
            self.summary = self.report()
            self.note(self.summary)
            if self.running >= self.limit:
                return "DispatchFinish"
            if any(item.status == "completed" for item in board):
                raise ValueError("扫描期间出现已完成任务，请重新领取后派遣")
            available = sum(item.status == "available" for item in board)
            if self.quick and available:
                self.quick = False
                if available <= self.limit - self.running:
                    self.phase, self.previous = "top", ()
                    self.confirming = self.batching = True
                    return "WorkAutoMatch"
                self.note("整批会超过在岗目标，改为逐项挑选")
        if self.phase == "leaving":
            # 详情关闭并重新看到真实列表后，才释放刚才的全表行号。
            self.target = None
            self.phase = "inspect"
        if self.phase != "inspect":
            raise ValueError("不应在编队中继续扫描")
        start = locate(self.board, page)
        if self.seek_gap and self.previous == page:
            return self._retry_scroll("DispatchUp" if self.seek_gap < 0 else "DispatchDown",
                                      "仍停在原页，未找到预定打工")
        self.scroll_retries = 0
        self.previous = page
        if self.target is None:
            self.target = self._next_row(start, len(page))
            if self.target is None:
                self.summary = self.report(shortfall=True)
                return "DispatchShortfall"
        if not start <= self.target < start + len(page):
            gap = self.target - (start if self.target < start else start + len(page) - 1)
            if self.seek_gap and (gap * self.seek_gap < 0 or abs(gap) >= abs(self.seek_gap)):
                raise ValueError("滑动方向异常或越过目标打工，停止定位")
            self.seek_gap = gap
            return "DispatchUp" if gap < 0 else "DispatchDown"
        self.seek_gap = 0
        self.phase = "open"
        return "DispatchOpenRow"

    def batch_allowed(self) -> bool:
        """整批只允许紧接完整扫描，且清单中所有可派实例合计不会超额。"""
        self.guard()
        available = sum(item.status == "available" for item in self.board)
        return (self.batching and self.confirming and self.phase == "top" and self.sent == 0
                and len(self.board) == available + self.running
                and 0 < available <= self.limit - self.running)

    def batch_matches(self, rows: tuple[WorkRow, ...]) -> bool:
        # 可整批时所有在岗和可派项合计至多五条，打开面板前必须在一屏重新看全。
        return self.batch_allowed() and bool(rows) and self._page(rows) == self.board

    def row_for_click(self, rows: tuple[WorkRow, ...]) -> WorkRow | None:
        page = self._page(rows)
        if self.phase != "open" or page != self.previous or self.target is None:
            return None
        index = self.target - locate(self.board, page)
        if 0 <= index < len(rows) and rows[index].status == "available":
            return rows[index]
        return None

    def review(self, team: TeamInfo) -> str:
        self.guard()
        index = self.target
        if index is None or self.phase not in ("open", "forming"):
            raise ValueError("没有待核对的打工")
        item = self.board[index]
        if (team is None or team.formed is None or team.reward != item.reward
                or item.status != "available" or not team.has_core_rewards
                or item.grade is not None and team.prizes[1].grade != item.grade):
            raise ValueError("奖励或队伍状态发生变化")
        if self.phase == "open":
            if team.formed is not False or len(team.prizes) != 2 or team.matched not in (0, None):
                raise ValueError("预选只读取空队，禁止覆盖已有编队")
            if self.details.setdefault(index, team) != team:
                raise ValueError("同名打工的空队条件、概率或奖励与预览不符")
            main = team.prizes[1]
            if self.planned is None:
                self.note(f"第 {index+1} 项空队，{condition_name(team.need.kind)} {team.need.count or '?'} 人，"
                          f"{prize_name(main)} {main.chance if main.chance is not None else '?'}% × {main.amount or '?'}")
            if self._missing() or self._select() != index:
                self.phase = "leaving"
                return "DispatchLeaveTeam"
            self.phase = "forming"
            self.pending_formation = None
            self.empty_since = None
            return "DispatchForm"

        if not team.matches_empty(self.details[index]):
            raise ValueError("派遣条件或奖励与空队不符")
        if team.need.kind == "four" and team.matched is not None and team.need.count:
            if team.matched < team.need.count:
                self.scarce.add("four")
        if team.formed and not team.eligible:
            raise ValueError("编队人数或加成未确认，不派遣")
        alternatives = [t for i, t in self.details.items() if i != index and i not in self.rejected]
        if (team.formed is False or
                len(team.prizes) < 5 and len(alternatives) >= self.limit - self.running
                and dominated(team, alternatives)):
            # 仅可确定没有截断格，且保底更好、另有足够候选时放弃实测项。
            self.planned = None
            self.rejected.add(index)
            reason = "一键编队后仍未成队" if not team.formed else "存在已确认的更高保底"
            self.note(f"第 {index+1} 项{reason}，本轮不重复编队")
            self.phase = "leaving"
            return "DispatchLeaveTeam"
        totals = []
        for name in (*TICKETS, STICKER):
            value = expected(team.prizes, name)
            if value:
                totals.append(f"{name} {value / 100:g}")
        main = team.prizes[1]
        self.note(f"第 {index+1} 项，{team.members} 人，{condition_name(team.need.kind)} "
                  f"{team.matched if team.matched is not None else '?'}/{team.need.count or '?'}，"
                  f"加成 {team.base}+{team.extra}，{prize_name(main)} {main.chance if main.chance is not None else '?'}%"
                  f" × {main.amount or '?'}，可见格期望 {'、'.join(totals) or '未读全'}")
        self.selected = team
        self.phase = "submit"
        return "DispatchSubmit"

    def can_send(self, team: TeamInfo) -> bool:
        self.guard()
        return (self.phase == "submit" and not self.confirming and self.running < self.limit
                and self.target in self.details and self.target not in self.rejected
                and team == self.selected and team.eligible
                and team.matches_empty(self.details[self.target])
                and team.reward == self.board[self.target].reward)

    def arm_receipt(self, team: TeamInfo) -> bool:
        if not self.can_send(team):
            return False
        self.phase = "top"
        self.previous = ()
        self.confirming = True
        return True

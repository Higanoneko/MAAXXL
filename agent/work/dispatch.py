"""打工的列表与空队同趟采集、整班预选及派遣回执。只决定下一节点。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Callable

from numpy import ndarray

from utils.game_day import server_day

from .offers import condition_name, prize_name
from .planner import PageOverlapError, WorkItem, demand, merge_pages, plan, shortlist
from .picker import CANCEL, Picker
from .rounds import Draft, Job, Pool
from .quota import resolve_limit
from .vision import RowHint, RowSample, TeamInfo, Vector, WorkRow, counts_match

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


def same_window(before: tuple[int, ...], after: tuple[int, ...]) -> bool:
    """仅用于复核同内容的已定位窗口。#7 实拍 026→末帧有两条边框回弹 1px。"""
    return len(before) == len(after) and all(abs(a - b) <= 1 for a, b in zip(before, after))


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


def local_receipt(board: Page, before: Page, after: Page, target: int) -> Page | None:
    """同一窗口只允许目标行从可派变为在岗。重复行需由相邻行唯一定位。"""
    if not before or len(before) != len(after) or not 0 <= target < len(board):
        return None
    try:
        start = locate(board, before)
    except ValueError:
        return None
    if not start <= target < start + len(before) or board[target].status != "available":
        return None
    updated = (*board[:target], replace(board[target], status="running"), *board[target + 1:])
    if updated[start:start + len(before)] != after:
        return None
    try:
        return updated if locate(updated, after) == start else None
    except ValueError:
        return None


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
    limit: int | str
    note: Callable[[str], None]
    quick: bool = False
    shifts: bool = False
    waiting: bool = False
    day: str = field(default_factory=server_day)
    phase: str = "top"
    previous: Page = ()
    pages: list[Page] = field(default_factory=list)
    tails: list[RowHint | None] = field(default_factory=list, repr=False)
    preceding: list[frozenset[str] | None] = field(default_factory=list, repr=False)
    tail: RowHint | None = field(default=None, repr=False)
    # 已由相邻窗口拼出的前缀只供读空队。board 只在独立判底后发布。
    prefix: Page = ()
    prefix_partial: bool = False
    rescanned: bool = False
    board: Page = ()
    details: dict[int, TeamInfo] = field(default_factory=dict)
    rejected: set[int] = field(default_factory=set)
    scarce: set[str] = field(default_factory=set)
    selected: TeamInfo | None = None
    pending_formation: TeamInfo | None = None
    empty_since: float | None = None
    target: int | None = None
    planned: int | None = None
    queue: tuple[int, ...] = ()
    receipt_page: Page = ()
    quick_page: Page = ()
    sent: int = 0
    confirming: bool = False
    picker: Picker | None = None
    interrupted_surveys: int = 0
    pool: Pool = field(default_factory=Pool, repr=False)
    categories: dict[int, str] = field(default_factory=dict)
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
        if self.limit != "all":
            resolve_limit(self.limit)
        if self.shifts and self.limit not in (5, 6):
            raise ValueError("双班模式每班只允许 5 或 6 项")
        if type(self.quick) is not bool:
            raise ValueError("请设置有效的编队方式")

    @property
    def goal(self) -> int:
        return len(self.board) if self.limit == "all" else self.limit

    @property
    def running(self) -> int:
        return sum(item.status == "running" for item in self.board)

    def report(self, language: str = "zh_cn", *, shortfall: bool = False) -> str:
        """展示最近一次完整列表确认的数量。首次扫描和派遣复查共用同一口径。"""
        locale = language.lower().replace("-", "_")
        if self.waiting:
            messages = {
                "zh_cn": "上一班还有 {} 项在岗。本次不补派，全部结束并领取报酬后再开下一班。",
                "zh_tw": "上一班還有 {} 項進行中。本次不補派，全部結束並領取報酬後再開下一班。",
                "en_us": "{} jobs from the previous shift are still active. Start the next shift after collecting all payouts.",
                "ja_jp": "前のシフトがまだ{}件進行中です。すべて完了し、報酬を受け取ってから次のシフトを開始します。",
                "ko_kr": "이전 조의 업무 {}개가 진행 중입니다. 전부 끝나고 보상을 받은 후 다음 조를 파견하세요.",
            }
            return messages.get(locale, messages["zh_cn"]).format(self.running)
        formats = {
            "zh_cn": ("在岗 {} 项，目标 {} 项，本次新派 {} 项", "，还差 {} 项，无可确认的候选"),
            "zh_tw": ("在崗 {} 項，目標 {} 項，本次新派 {} 項", "，還差 {} 項，未找到可確認的候選"),
            "en_us": ("Active jobs {}/{} · Newly assigned {}", ". {} more needed. No eligible jobs confirmed."),
            "ja_jp": ("稼働中{}件、目標{}件、今回の派遣{}件", "。あと{}件必要ですが、候補を確認できませんでした。"),
            "ko_kr": ("진행 중 {}건, 목표 {}건, 이번 파견 {}건", ". {}건이 더 필요하지만 가능한 후보를 확인하지 못했습니다."),
        }
        header, missing = formats.get(locale, formats["zh_cn"])
        active = self.running
        result = header.format(active, self.goal, self.sent)
        return result + (missing.format(self.goal - active) if shortfall and active < self.goal else "")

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

    def _following_key(self, tail: RowHint | None) -> str | None:
        if tail is None:
            return None
        matches = [key for key, (_, sample) in self.samples.items() if tail.matches(sample)]
        return matches[0] if len(matches) == 1 else None

    def observe(self, rows: tuple[WorkRow, ...], partial: bool) -> bool:
        """连续两帧同一位置、内容、状态、下缘，才让扫描动作使用本帧。未停稳的行不参与建表。"""
        previous, was_partial = self.pending_rows, self.pending_partial
        self.pending_rows, self.pending_partial = rows, partial
        if not rows or len(rows) != len(previous) or was_partial != partial:
            return False
        before, after = previous[0].preceding_count, rows[0].preceding_count
        if (before is None) != (after is None):
            return False
        if before is not None and after is not None and not counts_match(before, after):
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
        # 重排后不沿用旧行号。仅在身份唯一时迁移类别，不复用上次人员。
        by_item = {self.board[i]: category for i, category in self.categories.items()
                   if counts[self.board[i]] == 1}
        self.categories = {i: by_item[board[i]] for i in self.details if board[i] in by_item}
        self.pool = Pool()
        # 同一轮已确认不达标的条目不能因回执重排再次占用名额。
        skipped = {self.board[i] for i in self.rejected}
        self.rejected = {i for i, item in enumerate(board) if item in skipped and counts[item] == 1}
        self.picker = None
        self.planned = None
        self.queue = ()
        self.unknown_conditions.clear()
        self.pending_formation = self.team = self.selected = None
        self.empty_since = None
        self.crop = None
        if self.details:
            self.note(f"已按行内容复用 {len(self.details)} 项空队条件，丢弃上一轮的人员与加成")

    def _missing(self):
        if self.planned is not None or self.queue:
            return []
        vacancies = self.goal - self.running
        if vacancies > 1 and not self.quick:
            # 多队分配前读完可派任务的空队条件。单一空位或单项系统编队没有跨队借人。
            return [i for i, item in enumerate(self.board) if item.status == "available"
                    and i not in self.details and i not in self.rejected]
        needed = shortlist(self.board, self.rejected, vacancies)
        return [i for i in needed if i not in self.details]

    def _select(self) -> int | None:
        if self.planned is not None:
            return self.planned
        if self.queue:
            self.planned, self.queue = self.queue[0], self.queue[1:]
            return self.planned
        options = {i: t for i, t in self.details.items() if i not in self.rejected}
        vacancies = "all" if self.limit == "all" else self.goal - self.running
        if self.shifts and not self.quick:
            known = {i: team for i, team in options.items() if team.need.kind and team.need.count}
            if len(known) < vacancies:
                self.note(f"已确认条件的候选只有 {len(known)} 项，不足整班剩余的 {vacancies} 项")
                return None
            if not self.pool.scouted:
                # 最后读到的空队若可用，就直接在当前详情页观察，避免另开一趟。
                self.planned = next(reversed(known))
                return self.planned
            result = self.pool.schedule(known, self.categories, vacancies, two_shifts=self.sent == 0)
            if result is None:
                self.note(f"已见伙伴无法同时满足 {vacancies} 支队伍，不提交不完整的班次")
                return None
            order = result.now.order
            if result.later:
                self.note(f"全天可行分班 {result.splits} 种，本班 {[i + 1 for i in order]}，"
                          f"下一班建议 {[i + 1 for i in result.later.order]}，"
                          f"预计双箭头 {result.now.doubles} + {result.later.doubles}。下次领取后重新核实")
            else:
                if not self.sent and len(known) > vacancies:
                    self.note("未能核实两班都能排满，仅比较当前可派的整班组合")
                self.note(f"按本次已见伙伴安排 {len(order)} 项，预计双箭头 {result.now.doubles}，"
                          f"可行组合 {result.feasible} 种")
        else:
            order = plan(options, vacancies, scarce=frozenset(self.scarce))
        if not order:
            return None
        self.planned, self.queue = order[0], order[1:]
        needs = [options[i].need for i in order]
        named = {n.kind for n in needs}
        demands = "、".join(f"{condition_name(k)} {n} 人" for k, n in demand(needs).items() if k in named)
        self.note(f"预选顺序 {[i+1 for i in order]}，条件需求 {demands or '未读全'}")
        return self.planned

    def finish_cancel(self) -> None:
        """取消选人后必须重见原任务空队，才允许回表。分班模式不使用系统随机补位。"""
        if (not self.shifts or self.phase != "forming" or self.target is None
                or self.picker is None or not self.picker.confirmed or self.picker.route != CANCEL
                or (self.picker.survey and not self.pool.scouted and not self.picker.interrupted)):
            raise ValueError("未确认退回空队，不能改排班")
        if self.picker.interrupted:
            self.interrupted_surveys += 1
            self.pool = Pool()
            self.note("已核实原空队，丢弃未采全的候选，重开一次预览" if self.interrupted_surveys == 1
                      else "只读预览再次中断，回到列表后停止派遣")
        elif not self.picker.survey:
            self.rejected.add(self.target)
            self.note(f"第 {self.target + 1} 项未能复现已达标队伍，返回原表重算剩余名额")
        self.phase = "leaving"
        self.planned = self.picker = None
        self.queue = ()

    def _next_row(self, start: int, length: int) -> int | None:
        missing = self._missing()
        if missing:
            # 从当前屏扫起，优先读同屏空队，减少重复滑动。
            return min(missing, key=lambda i: (max(start-i, i-(start+length-1), 0), i))
        return self._select()

    def _merged(self, page: Page) -> Page:
        return merge_pages(self.pages, first=self.previous, last=page,
                           following=tuple(map(self._following_key, self.tails)), preceding=self.preceding)

    def _preview_visible(self, page: Page) -> str:
        """每次只开一个新行。未看到截断行时留最后一行给重叠页或判底后的选人预览。"""
        self.phase = "bottom"
        if not self.prefix:
            return "DispatchDown"
        self.target = None
        running = sum(item.status == "running" for item in self.prefix)
        if ((self.shifts and running) or (self.limit != "all" and self.limit - running <= 1)
                or any(item.status == "completed" for item in self.prefix)):
            return "DispatchDown"
        start = locate(self.prefix, page)
        end = len(self.prefix) if self.trailing_partial else len(self.prefix) - 1
        for i in range(start, end):
            if self.prefix[i].status == "available" and i not in self.details:
                self.phase, self.target = "open", i
                self.prefix_partial = self.trailing_partial
                return "DispatchOpenRow"
        return "DispatchDown"

    def _record_page(self, page: Page, tail: RowHint | None, preceding_count: Vector | None) -> str:
        self.pages.append(page)
        self.tails.append(tail)
        # 数量相同的参照全保留，由完整行重叠决定哪个位置成立。
        keys = None
        if preceding_count is not None:
            keys = frozenset(key for key, (_, sample) in self.samples.items()
                             if counts_match(sample.count, preceding_count))
        self.preceding.append(keys)
        self.scroll_retries = 0
        # 单页先判底即可。只缺一队和系统编队按全表奖励筛选，回执重扫期间不点行。
        if (self.prefix or (len(self.pages) == 1 and self.trailing_partial and not self.quick and not self.rescanned
                            and not self.confirming and not self.board and self.limit != 1)):
            merged = self._merged(page)
            if merged[:len(self.prefix)] != self.prefix:
                raise ValueError("已读打工行发生变化，停止预选")
            self.prefix = merged
        return self._preview_visible(page)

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
        return previous == team and team.readable

    def scan(self, rows: tuple[WorkRow, ...]) -> str:
        self.guard()
        try:
            return self._scan(rows)
        except PageOverlapError as exc:
            if self.rescanned or self.board or self.confirming or self.sent:
                raise
            # 旧行号还没有经过判底，连同预读资料一起丢弃。第二趟只翻页，拼出全表后才打开详情。
            self.note(f"{exc}，回到顶部重新读取一次打工列表")
            self.rescanned = True
            self.phase = "top"
            self.prefix_partial = False
            self.previous = self.previous_tops = self.prefix = ()
            self.pages.clear()
            self.tails.clear()
            self.preceding.clear()
            self.samples.clear()
            self.aliases.clear()
            self.details.clear()
            self.categories.clear()
            self.unknown_conditions.clear()
            self.team = self.crop = self.target = None
            return "DispatchUp"

    def _scan(self, rows: tuple[WorkRow, ...]) -> str:
        page = self._page(rows)
        tail, self.tail = self.tail, None
        tops = tuple(r.top for r in rows)
        previous_tops, self.previous_tops = self.previous_tops, tops
        stable = tops == previous_tops
        if any(item.status == "unknown" for item in page):
            raise ValueError("存在未确认的打工状态，保留现场")
        if self.phase == "leaving" and self.prefix:
            # 关详情后仍在原窗口，不能把这次回页误算成滑动到底。
            if (page != self.pages[-1] or not same_window(previous_tops, tops)
                    or self.trailing_partial != self.prefix_partial):
                raise ValueError("预读后打工列表窗口发生变化，停止派遣")
            return self._preview_visible(page)
        if self.confirming and self.receipt_page:
            pending, self.receipt_page = self.receipt_page, ()
            updated = local_receipt(self.board, pending, page, self.target) if self.target is not None else None
            if updated and len(tops) == len(previous_tops) and all(
                    abs(a - b) <= 3 for a, b in zip(tops, previous_tops, strict=True)):
                self._accept_local(updated)
                if self.running >= self.goal:
                    return "DispatchFinish"
            else:
                self.note("回执所在页发生变化，重扫列表确认派遣，不重发提交")
        if self.phase == "top":
            # 首行完整且再次向上翻页内容不变，才从这里开始累计。
            if self.previous != page:
                self.previous = page
                self.scroll_retries = 0
                return "DispatchUp"
            if not stable or abs(rows[0].top - 226) > 3:
                return self._retry_scroll("DispatchUp", "未回到列表顶部")
            self.pages, self.tails, self.preceding = [], [], []
            return self._record_page(page, tail, rows[0].preceding_count)
        if self.phase == "bottom":
            if page != self.pages[-1]:
                if page in self.pages:
                    raise ValueError("翻页顺序异常")
                return self._record_page(page, tail, rows[0].preceding_count)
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
            board = self._merged(page)
            if self.confirming:
                if self.target is None or not verify_receipt(self.board, board, self.target):
                    raise ValueError("未确认目标已变为进行中，不重试提交")
                else:
                    self.sent += 1
                self.confirming = False
            # 列表与回执只属于本次 task_id，不读写用户档案。
            self.guard()
            self.note(f"本轮已核实完整打工列表，共 {len(board)} 行")
            if self.prefix:
                if self.prefix != board:
                    raise ValueError("末屏确认时列表与预读记录不符")
                self.note(f"同趟已读 {len(self.details)} 项空队条件，完成末屏复核")
                self.prefix = ()
            elif self.board:
                self._reuse(board)
            self.board = board
            self.phase = "inspect"
            self.target = None
            # 上次运行留下的队伍未交班时只收已完成的报酬，不能拿新任务填空。
            # 本次已逐笔确认的提交属于当班，不得误判成上一班。
            self.waiting = self.shifts and self.sent == 0 and self.running > 0
            self.summary = self.report()
            self.note(self.summary)
            if self.waiting or self.running >= self.goal:
                return "DispatchFinish"
            if self.shifts and self.running + sum(x.status == "available" for x in board) < self.goal:
                return "DispatchShortfall"
            if any(item.status == "completed" for item in board):
                raise ValueError("扫描期间出现已完成任务，请重新领取后派遣")
        if self.phase == "leaving":
            # 详情关闭并重新看到真实列表后，才释放刚才的全表行号。
            self.target = None
            self.phase = "inspect"
        if self.phase != "inspect":
            raise ValueError("不应在编队中继续扫描")
        start = locate(self.board, page)
        if self.interrupted_surveys > 1:
            return "DispatchShortfall"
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

    def _accept_local(self, updated: Page) -> None:
        """只更新本次派出的状态，保留其它行的空队条件、奖励和预先排好的顺序。"""
        index = self.target
        self.board = updated
        self.sent += 1
        self.pool.accept(self.picker.selected if self.picker else ())
        self.categories.pop(index, None)
        self.details.pop(index, None)
        self.unknown_conditions.pop((index, False), None)
        self.unknown_conditions.pop((index, True), None)
        self.planned = self.target = self.picker = None
        self.selected = self.pending_formation = self.team = self.crop = None
        self.empty_since = None
        self.phase, self.confirming = "inspect", False
        self.summary = self.report()
        self.note(f"原表第 {index+1} 项已转为在岗，{self.summary}")

    def batch_allowed(self) -> bool:
        """只有全打工的独立一键选项可以绕过逐项绿字检查。"""
        self.guard()
        return (self.limit == "all" and self.quick and bool(self.quick_page)
                and self.phase == "top" and self.sent == 0)

    def batch_matches(self, rows: tuple[WorkRow, ...]) -> bool:
        if (self.limit != "all" or not self.quick or not rows
                or any(r.status not in ("running", "available") for r in rows)):
            return False
        self.quick_page = self._page(rows)
        return self.batch_allowed()

    def verify_all(self, rows: tuple[WorkRow, ...], *, idle: bool) -> bool:
        """全打工只核对一键按钮、首屏在岗和系统勾选，不预读每项队伍。"""
        self.guard()
        if self.limit != "all" or not self.quick or not rows or self.phase != "top":
            return False
        if any(r.status not in ("running", "available") for r in rows):
            return False
        if not self.quick_page:
            return idle and all(r.status == "running" for r in rows)
        page = self._page(rows)
        if len(page) != len(self.quick_page):
            return False
        if any(replace(item, status="running") != replace(old, status="running")
               or old.status == "running" and item.status != "running"
               for old, item in zip(self.quick_page, page, strict=True)):
            return False
        if idle:
            return all(r.status == "running" for r in rows)
        if self.quick_page == page:
            return False
        # 官方只处理一部分时，只有确认有新在岗行才允许转逐项，不第二次点一键。
        self.quick = False
        self.quick_page = ()
        self.samples.clear()
        self.aliases.clear()
        return True

    def row_for_click(self, rows: tuple[WorkRow, ...]) -> WorkRow | None:
        page = self._page(rows)
        expected = self.pages[-1] if self.prefix else self.previous
        if self.phase != "open" or page != expected or self.target is None:
            return None
        if self.prefix and not same_window(self.previous_tops, tuple(r.top for r in rows)):
            return None
        index = self.target - locate(self.prefix or self.board, page)
        if 0 <= index < len(rows) and rows[index].status == "available":
            return rows[index]
        return None

    def review(self, team: TeamInfo) -> str:
        self.guard()
        index = self.target
        if index is None or self.phase not in ("open", "forming"):
            raise ValueError("没有待核对的打工")
        item = (self.prefix or self.board)[index]
        if (team is None or team.formed is None or team.reward != item.reward
                or item.status != "available" or not team.has_core_rewards
                or item.grade is not None and team.prizes[1].grade != item.grade):
            raise ValueError("奖励或队伍状态发生变化")
        if self.phase == "open":
            if team.formed is not False or len(team.prizes) != 2 or team.matched not in (0, None):
                raise ValueError("预选只读取空队，禁止覆盖已有编队")
            if self.details.setdefault(index, team) != team:
                raise ValueError("同名打工的空队条件或奖励与预览不符")
            main = team.prizes[1]
            if self.planned is None:
                self.note(f"第 {index+1} 项空队，{condition_name(team.need.kind)} {team.need.count or '?'} 人，"
                          f"{prize_name(main)} × {main.amount or '?'}")
            if self.prefix or self._missing() or self._select() != index:
                self.phase = "leaving"
                return "DispatchLeaveTeam"
            self.phase = "forming"
            self.pending_formation = None
            self.empty_since = None
            self.picker = None
            if self.quick or not team.need.kind or not team.need.count:
                self.note("本项使用系统编队，成队后仍须验证达标绿字")
                return "DispatchForm"
            upcoming = tuple(self.details[i].need for i in self.queue)
            jobs = tuple(Job(t.need, t.prizes[1].rank, self.categories.get(i))
                         for i in (index, *self.queue) if (t := self.details[i]).need.kind and t.need.count)
            draft = Draft(self.pool, jobs, self.note, reserve=upcoming)
            self.picker = Picker(team.need, upcoming, self.note, draft=draft,
                                 survey=self.shifts and not self.pool.scouted,
                                 whole_shift=self.shifts)
            return "DispatchPickOpen"

        if not team.matches_empty(self.details[index]):
            raise ValueError("派遣条件或奖励与空队不符")
        if team.need.kind == "four" and team.matched is not None and team.need.count:
            if team.matched < team.need.count:
                if "four" not in self.scarce:
                    self.queue = ()
                self.scarce.add("four")
        if team.formed and not team.readable:
            raise ValueError("编队人数或加成未确认，不派遣")
        if not team.eligible:
            self.planned = self.picker = None
            self.queue = ()
            self.rejected.add(index)
            self.note(f"第 {index+1} 项未确认达标绿字和有效编队，跳过并从原表补位")
            self.phase = "leaving"
            return "DispatchLeaveTeam"
        main = team.prizes[1]
        self.note(f"第 {index+1} 项，{team.members} 人，{condition_name(team.need.kind)} "
                  f"{team.matched if team.matched is not None else '?'}/{team.need.count or '?'}，"
                  f"条件绿字，同人双加成 {team.paired}，基础（黄）{team.base}，专属（绿）{team.extra}，"
                  f"{prize_name(main)} × {main.amount or '?'}")
        self.selected = team
        self.phase = "submit"
        return "DispatchSubmit"

    def can_send(self, team: TeamInfo) -> bool:
        self.guard()
        return (self.phase == "submit" and not self.prefix and not self.confirming and self.running < self.goal
                and (not self.shifts or (not self.waiting and self.running == self.sent
                                         and len(self.queue) + self.running + 1 == self.goal))
                and self.target in self.details and self.target not in self.rejected
                and team == self.selected and team.eligible
                and team.matches_empty(self.details[self.target])
                and team.reward == self.board[self.target].reward)

    def arm_receipt(self, team: TeamInfo) -> bool:
        if not self.can_send(team):
            return False
        self.phase = "top"
        self.receipt_page, self.previous = self.previous, ()
        self.confirming = True
        return True

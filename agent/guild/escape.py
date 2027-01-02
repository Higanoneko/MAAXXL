"""密室内一次任务的选格、能量核对及跨屏扫描。无控制器操作。"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from guild.escape_map import (
    Board, OPEN_COST, ROOM_COST, TEAM_COST, Point, cleared, energy, enemy_row, picked_up, revealed, same_enemies,
    transition,
)

HIT = (0, 0, 1, 1)


@dataclass(frozen=True)
class Step:
    kind: str
    price: int = 0
    point: Point | None = None


@dataclass(frozen=True)
class Sweep:
    """先定位底边和任一侧边，再逐排往上，左右交替。没有边界证据不换向。"""

    direction: str = ""
    saw_mob: bool = False
    hunting: bool = False
    rises: int = 0

    def advance(self, edges: frozenset[str]) -> tuple[Step, Sweep]:
        direction = self.direction
        if not direction:
            if "bottom" not in edges:
                return Step("Down"), self
            if not ({"left", "right"} & edges):
                return Step("Left"), self
            direction = "right" if "left" in edges else "left"
        if direction not in edges:
            return Step(direction.title()), replace(self, direction=direction)
        if "top" in edges:
            return Step("Done"), self
        return Step("Up"), replace(self, direction="left" if direction == "right" else "right",
                                   rises=self.rises + 1)


def select(view: Board, remaining: int, sweep: Sweep) -> tuple[Step, Sweep]:
    """优先前往下一层。只有整层扫过且没有可开格，才允许再次定位喽啰。"""
    # 实际余额为零直接收尾。只把本次上限设为零时，仍可搜寻免费袋。
    if view.energy == 0:
        return Step("Done"), Sweep()
    if view.forward:
        return Step("NextFloor", 0, view.forward), Sweep()
    available = min(view.energy, remaining)
    if available >= 5 and view.rooms:
        return Step("Room", 5, min(view.rooms, key=lambda p: (p[1], p[0]))), Sweep()
    if view.bags:
        return Step("Bag", 0, view.bags[0]), sweep
    # 首轮只记录是否见过喽啰，不保存旧屏坐标。预算不足时仍会找免费袋。
    if available >= 10 and view.minions:
        sweep = replace(sweep, saw_mob=True)
    step, cursor = sweep.advance(view.edges)
    if step.kind == "Done" and not sweep.hunting and sweep.saw_mob and available >= 10:
        sweep = Sweep(hunting=True)
        step, cursor = sweep.advance(view.edges)
    if sweep.hunting and available >= 10 and view.minions:
        # 胜利会解锁相邻格。下次必须先重新全层找暗房，不能连着清怪。
        return Step("Mob", 10, min(view.minions, key=lambda p: (p[1], p[0]))), Sweep()
    return step, cursor


def near(first: Point, second: Point) -> bool:
    return max(abs(a-b) for a, b in zip(first, second)) <= 5


def same_target(first: Step, second: Step) -> bool:
    if first.kind != second.kind or first.price != second.price:
        return False
    if first.point is None or second.point is None:
        return first.point == second.point
    return near(first.point, second.point)


@dataclass
class Explore:
    limit: int
    receipts: list[Step] = field(default_factory=list, init=False)
    balance: int | None = None
    sweep: Sweep = Sweep()
    choice: Step | None = None
    pending: Step | None = None
    enemies: tuple = ()
    submitted: bool = False
    origin: frozenset[int] = frozenset()
    floors: int = 0
    last_pan: tuple[str, Board] | None = None
    unchanged: int = 0

    def __post_init__(self):
        if type(self.limit) is not int or not 0 <= self.limit <= 150:
            raise ValueError("密室能量上限必须是 0 至 150 的整数")

    @property
    def spent(self) -> int:
        return sum(step.price for step in self.receipts)

    def summary(self) -> str:
        kinds = [step.kind for step in self.receipts]
        reason = "逃脱能量已用完，停止探图" if self.balance == 0 else "密室探图完成"
        return (f"{reason}，前进 {self.floors} 层，开图 {kinds.count('Room')} 格，击败喽啰 {kinds.count('Mob')} 个，"
                f"拾取免费束口袋 {kinds.count('Bag')} 个。消耗 {self.spent}/{self.limit} 点，剩余 {self.balance} 点。")

    def observe(self, view: Board) -> bool:
        if self.pending or (self.balance is not None and view.energy not in (self.balance, 0)):
            return False
        self.balance = view.energy
        self.choice, _ = select(view, self.limit - self.spent, self.sweep)
        return True

    def changed(self, view: Board) -> bool:
        """行动前出现新楼层或新暗房时，作废旧选择。提交后不允许从这里重选。"""
        if self.pending or not self.choice:
            return False
        if view.energy != self.balance:
            return view.energy == 0
        step, _ = select(view, self.limit - self.spent, self.sweep)
        return not same_target(step, self.choice)

    def confirm(self, kind: str, view: Board):
        """只允许相邻两帧一致的目标，点击框来自第二帧。"""
        if self.pending or not self.choice or self.choice.kind != kind or view.energy != self.balance:
            return None
        step, cursor = select(view, self.limit - self.spent, self.sweep)
        if not same_target(step, self.choice):
            return None
        if not step.point and kind != "Done":
            # 60、76 两次都从底边上移 3 次到顶。留出同样次数供拖动丢失时恢复。
            # 顶边被遮挡时会横向折返，不能只看相邻两次拖动是否同向。
            if kind == "Up" and cursor.rises > 6:
                return None
            # 60 号实录横穿、纵穿各 3 次。连续 4 次同向拖动后仍没有格子或边缘变化，
            # 只等新画面，不再盲滑，更不能据此判定已扫完整层。
            last = self.last_pan
            unchanged = (last and last[0] == kind and last[1].edges == view.edges
                         and len(last[1].floor_cells ^ view.floor_cells) < 10)
            if unchanged and self.unchanged >= 3:
                return None
            self.unchanged = self.unchanged + 1 if unchanged else 0
            self.last_pan = kind, view
        else:
            self.last_pan, self.unchanged = None, 0
        self.choice, self.sweep = None, cursor
        if not step.point:
            return HIT
        self.pending = step
        self.submitted = kind == "Bag"
        if kind == "NextFloor":
            self.origin = view.floor_cells
        x, y = step.point
        return x - 20, y - 20, 40, 40

    def arrived(self, view: Board) -> bool:
        """切层不重置消费。原图滞留、按钮光效和同层动画都不算成功。"""
        if not self.pending or self.pending.kind != "NextFloor" or view.energy != self.balance:
            return False
        # #7 旧层连续实拍差异至多 5 块，切到二层差异 140 余块。
        if len(self.origin ^ view.floor_cells) < 20:
            return False
        self.origin, self.pending = frozenset(), None
        self.floors += 1
        return True

    def approve(self, kind, image, read) -> bool:
        """仅在 Pipeline 同帧核对弹窗、费用图标及按钮后调用。"""
        step = self.pending
        if (not step or self.submitted or self.balance is None or self.balance != energy(read)
                or self.spent + step.price > self.limit or self.balance < step.price):
            return False
        if step.kind == "Room" and kind == "Open":
            if read(OPEN_COST).strip() != "5":
                return False
        elif step.kind == "Mob" and kind == "Preview":
            if self.enemies or read(ROOM_COST).strip() != "10":
                return False
            self.enemies = enemy_row(image)
            return True
        elif step.kind == "Mob" and kind == "Fight":
            if read(TEAM_COST).strip() != "10" or not same_enemies(image, self.enemies):
                return False
        else:
            return False
        self.submitted = True
        return True

    def receipt(self, image, read) -> bool:
        step = self.pending
        if not self.submitted or not step or not step.point or self.balance is None:
            return False
        expected = self.balance - step.price
        if transition(image) or energy(read) != expected:
            return False
        check = {"Room": revealed, "Mob": cleared, "Bag": picked_up}[step.kind]
        if not check(image, step.point):
            return False
        self.balance = expected
        self.receipts.append(step)
        self.pending, self.enemies, self.submitted = None, (), False
        return True

"""在内存控制器上重放合并领奖。每次点击对应一张后继实拍，绝不向设备发送输入。"""

from tools.paths import EVIDENCE
REFRESH = EVIDENCE / "refresh-20261227"
STORE = EVIDENCE / "session-store-20261227"
MORNING = REFRESH / "02-morning-frames/10-QuestDaily"
COLD = REFRESH / "41-cold-extended-frames"
LATER = REFRESH / "99-receipt-extended-frames"


def captured(folder, *numbers):
    for n in numbers:
        file, = folder.glob(f"{n:03d}-*.png")
        yield file


def daily_energy(mode):
    """前两种情况使用 75 活跃度的箱子和合领收据。20 档的实际输入点另行核对。"""
    choices = {
        "claim": (2, 5, 6, 8, 9, 12, 17),
        "available": (2, 8, 9, 12, 17),
        "claimed": (2, 12, 17),
    }
    return list(captured(MORNING, *choices[mode]))


def energy_frames(mode, read):
    """未满 20 的灰态反例只在内存中合成。不修改取证图。"""
    if mode == "below":
        home, locked, quiet, end = map(read, captured(MORNING, 2, 4, 12, 17))
        image = locked.copy()
        image[1090:] = quiet[1090:]
        return [home, image, end]
    return list(map(read, daily_energy(mode)))


def rewards(mode):
    """普通三页用同一次进页。任务、商城、活动各自的实拍在内存里衔接。"""
    if mode == "claim":
        daily = captured(MORNING, 2, 5, 6, 8, 9, 12)
        weekly = captured(COLD / "11-QuestWeekly", 6, 7, 9)
        pass_frames = [
            STORE / "03-month.png", STORE / "33-pass-upper/006-PassReceipt.png",
            STORE / "34-upper-after.png", STORE / "35-pass-lower/004-PassReceipt.png",
            STORE / "35-pass-lower/007-PassBothDone.png",
        ]
        event = captured(STORE / "27-quest-event", 2, 3, 4, 5, 6, 8, 9)
    elif mode in ("repeat", "final"):
        daily = (captured(LATER / "10-QuestDaily", 2, 6) if mode == "repeat" else
                 captured(REFRESH / "22-quest-after-work-frames", 2, 5, 6, 8, 10, 12))
        weekly = captured(LATER / "11-QuestWeekly", 7)
        pass_frames = [STORE / "35-pass-lower/007-PassBothDone.png"]
        event = captured(STORE / "30-quest-recheck", 2, 3, 4, 5, 6)
    else:
        raise ValueError(mode)
    home, = captured(STORE / "30-quest-recheck", 10)
    return [*daily, *weekly, *captured(LATER / "12-QuestMilestones", 6),
            STORE / "01-current.png", STORE / "02-store.png", *pass_frames, *event, home]


def four_claims(read):
    """合成里程碑可领的页签与一键按钮。第四次收据验证共享节点的上限。"""
    paths = rewards("claim")
    frames = list(map(read, paths))
    i = next(i for i, path in enumerate(paths) if "QuestMilestones" in path.parent.name)
    active = frames[i].copy()
    active[1170:] = frames[1][1170:]
    return [*frames[:i], active, frames[2], *frames[i:]]


def five_claims(read):
    """前四次复用既有链。接上开放的下期，再用实拍灰键模拟第五次关闭后的状态。"""
    frames = four_claims(read)
    folder = EVIDENCE / "wishes-20270101"
    first = read(folder / "31-first.png")
    second = read(folder / "32-second.png")
    second_done = second.copy()
    second_done[1178:1245, 270:450] = first[1178:1245, 270:450]
    frames[-4][1100:1160, 360:] = first[1100:1160, 360:]
    return [*frames[:-2], first, second, frames[-3], second_done, frames[-1]]


def localized_tabs():
    """首档已领但一键领取仍可用。五语实拍共用相同的收据和后续页面，按语言逐组读入。"""
    receipt, = captured(MORNING, 6)
    _, quiet, _, *after_weekly = rewards("repeat")
    for lang, run in (("zh_cn", "38-audit-cn"), ("zh_tw", "41-audit-tw"), ("en_us", "43-audit-en"),
                      ("ja_jp", "45-audit-ja"), ("ko_kr", "48-audit-ko")):
        folder = EVIDENCE / "story-daily-20261227" / (run + "-frames")
        home = sorted(folder.glob("*-AtHomepage_Template.png"))[-1]
        daily, weekly = (sorted(folder.glob(f"*-QuestAudit{period}Scan.png"))[0] for period in ("Daily", "Weekly"))
        yield lang, [home, daily, home], [home, daily, receipt, quiet, weekly, *after_weekly]

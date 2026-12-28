"""只读量取奖励页候选图标和按钮。输出测量值，不连接设备或执行动作。"""


import cv2


from tools.paths import EVIDENCE as EVIDENCE_DIR, ROOT

FRAMES = EVIDENCE_DIR / "discovery-20261226"
ASSETS = ROOT / "assets/resource/base/image"


def read(path):
    frame = cv2.imread(str(path))
    if frame is None:
        raise ValueError(f"图片解码失败 {path}")
    if frame.shape[:2] != (1280, 720):
        raise ValueError(f"需要 720×1280 图片 {path}")
    return frame


def score(roi, icon):
    return 1 - float(cv2.matchTemplate(roi, icon, cv2.TM_SQDIFF_NORMED).min())


def main():
    # 页头仅截取图案，绕开标题文字。按钮两边各 30 像素，绕开中文。
    quest = read(FRAMES / "03-daily.png")
    event = read(FRAMES / "17-activity-quests.png")
    daily_icon = quest[49:114, 9:69]
    event_icon = event[49:114, 9:69]
    button = cv2.imread(str(ASSETS / "rewards/get_all_reward.png"))
    if button is None or button.shape[:2] != (50, 157):
        raise ValueError("请复核一键领取模板尺寸")
    print("image,quest_icon,event_icon,button_full,button_left,button_right")
    for path in sorted(FRAMES.glob("*.png")):
        frame = read(path)
        header = frame[32:132, :85]
        bottom = frame[1178:1245, 270:450]
        values = (
            score(header, daily_icon),
            score(header, event_icon),
            score(bottom, button),
            score(bottom[:, :50], button[:, :30]),
            score(bottom[:, -50:], button[:, -30:]),
        )
        print(path.stem, *(f"{s:.5f}" for s in values), sep=",")


if __name__ == "__main__":
    main()

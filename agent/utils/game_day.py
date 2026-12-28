"""游戏采用北京时间 05:00 刷新。跨日扫描不能沿用上一天的内容。"""

from datetime import datetime, timedelta, timezone

BEIJING = timezone(timedelta(hours=8))


def server_time(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(BEIJING)
    if now.utcoffset() is None:
        raise ValueError("采集时刻必须带时区")
    return now.astimezone(BEIJING)


def server_day(now: datetime | None = None) -> str:
    return (server_time(now) - timedelta(hours=5)).date().isoformat()

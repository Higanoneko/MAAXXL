"""半数模式只采用当次商店下卡权益。无判断结果时不创建派遣。"""

from __future__ import annotations

BASIC_QUOTA = 10
BUSINESS_QUOTA = 12
MAX_JOBS = BUSINESS_QUOTA // 2


def pass_status(*, active: bool, inactive: bool) -> bool | None:
    """无匹配、矛盾结果都不能等同于普通账号。"""
    return active if active != inactive else None


def resolve_limit(setting: int | str, business: bool | None = None) -> int:
    if setting == "half":
        if type(business) is not bool:
            raise ValueError("未确认本次商务护照状态，不派遣")
        return (BUSINESS_QUOTA if business else BASIC_QUOTA) // 2
    if type(setting) is not int or not 1 <= setting <= MAX_JOBS:
        raise ValueError(f"打工在岗目标应为 1 至 {MAX_JOBS} 项")
    return setting

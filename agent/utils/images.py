"""Agent 统一从文件字节解码模板，避开 Windows 下 OpenCV 的路径编码限制。"""

from pathlib import Path

import cv2
import numpy as np


def read_image(path: Path, flags: int = cv2.IMREAD_COLOR) -> np.ndarray:
    """默认读为 BGR。需要保留透明通道时传入 IMREAD_UNCHANGED。"""
    try:
        data = np.frombuffer(path.read_bytes(), dtype=np.uint8)
        image = cv2.imdecode(data, flags) if data.size else None
    except (OSError, cv2.error) as exc:
        raise ValueError(f"无法读取模板 {path}") from exc
    if image is None:
        raise ValueError(f"无法解码模板 {path}")
    return image

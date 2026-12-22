"""鼠标位置高亮：直接合成进录制帧的一小圈蓝色光斑（品牌蓝，跟着鼠标走）。

为什么不做成屏幕上的置顶窗口：
- 一方面要么被抓屏抓一次、再被我们合成一次，出现「双份」；
- 另一方面 `WDA_EXCLUDEFROMCAPTURE` 只在 Windows 10 2004+ 且走 GDI 抓屏时有效，
  换个抓法就漏。
直接在帧上讲像素做 alpha 混合，成片里必然有、位置也必然是真实的鼠标坐标。
另外 mss / BitBlt 本来就不抓鼠标指针，没有这层高亮，观众根本不知道光标在哪。
"""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from typing import Optional

import numpy as np

_DEFAULT_COLOR = (0, 103, 192)      # 品牌蓝 #0067C0，和软件图标同色
DEFAULT_COLOR_HEX = "#0067C0"


def parse_color(value) -> tuple:
    """把 `#RRGGBB` / `#RGB` / `(r, g, b)` 解析成 RGB 三元组；认不出来就退回品牌蓝。"""
    if isinstance(value, str):
        text = value.strip().lstrip("#")
        if len(text) == 3:
            text = "".join(ch * 2 for ch in text)
        try:
            if len(text) == 6:
                return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
        except ValueError:
            pass
    elif isinstance(value, (tuple, list)) and len(value) >= 3:
        try:
            return tuple(max(0, min(255, int(v))) for v in value[:3])
        except (TypeError, ValueError):
            pass
    return _DEFAULT_COLOR


def cursor_position() -> Optional[tuple]:
    """当前鼠标的物理像素坐标（Qt 6 默认 Per-Monitor DPI 感知，与抓屏坐标一致）。"""
    if os.name != "nt":
        return None
    try:
        point = wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
            return int(point.x), int(point.y)
    except Exception:
        pass
    return None


class CursorSpotlight:
    """预渲染一张径向渐变的光晕圆，每帧只对圆的包围盒做整数 alpha 混合。"""

    def __init__(self, radius: int = 66, color: tuple = _DEFAULT_COLOR):
        self.radius = max(24, int(radius))
        size = self.radius * 2
        yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
        center = (size - 1) / 2.0
        dist = np.hypot(xx - center, yy - center) / float(self.radius)
        alpha = np.clip(1.0 - dist, 0.0, 1.0) ** 0.65 * 0.46
        alpha[dist > 1.0] = 0.0
        # 外缘加一圈更实的琥珀色描边，白底文档上也看得清边界
        ring = (dist > 0.78) & (dist <= 1.0)
        alpha[ring] = np.maximum(alpha[ring], 0.34)
        # 圆心再垫一个小实心点，光标精确位置一眼可辨
        dot = dist < 0.05
        alpha[dot] = 0.9

        self._size = size
        self._alpha = (alpha * 255.0).astype(np.uint16)
        self._mask = self._alpha > 0
        # 帧是 BGRA，颜色按 BGR 落位；外部传进来的是 RGB，这里反过来
        self._rgb = np.empty((size, size, 3), dtype=np.uint16)
        self._rgb[:, :, 0] = int(color[2])
        self._rgb[:, :, 1] = int(color[1])
        self._rgb[:, :, 2] = int(color[0])

    def apply(self, frame: np.ndarray, x: int, y: int) -> None:
        """把光晕画在帧内 (x, y) 处；越界部分自动裁掉。"""
        height, width = frame.shape[:2]
        half = self._size // 2
        left, top = int(x) - half, int(y) - half
        x0, y0 = max(0, left), max(0, top)
        x1, y1 = min(width, left + self._size), min(height, top + self._size)
        if x1 <= x0 or y1 <= y0:
            return
        sx0, sy0 = x0 - left, y0 - top
        sx1, sy1 = sx0 + (x1 - x0), sy0 + (y1 - y0)

        mask = self._mask[sy0:sy1, sx0:sx1]
        if not mask.any():
            return
        alpha = self._alpha[sy0:sy1, sx0:sx1][mask][:, None]
        rgb = self._rgb[sy0:sy1, sx0:sx1][mask]
        view = frame[y0:y1, x0:x1, :3]
        dst = view[mask].astype(np.uint16)
        view[mask] = ((dst * (255 - alpha) + rgb * alpha) // 255).astype(np.uint8)

"""屏幕标注图层：UI 在上面画，录制线程把它合成进视频帧。

这样做的原因是「录制时画在屏幕上的东西」与「成片里出现的东西」完全一致，
不依赖 mss / 桌面复制是否能抓到半透明置顶窗口，避免出现标注录制丢失的问题。
"""

from __future__ import annotations

import math
import threading
from typing import Optional

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen

# 录制中可用的标注工具
TOOL_PEN = "pen"
TOOL_RECT = "rect"
TOOL_ARROW = "arrow"
TOOL_LABELS = {TOOL_PEN: "画笔", TOOL_RECT: "强调框", TOOL_ARROW: "箭头"}


def paint_arrow(painter: QPainter, start: QPointF, end: QPointF, width: float, color: QColor) -> None:
    painter.drawLine(start, end)
    angle = math.atan2(end.y() - start.y(), end.x() - start.x())
    head = max(10.0, width * 4.0)
    left = QPointF(end.x() - head * math.cos(angle - 0.42), end.y() - head * math.sin(angle - 0.42))
    right = QPointF(end.x() - head * math.cos(angle + 0.42), end.y() - head * math.sin(angle + 0.42))
    path = QPainterPath(end)
    path.lineTo(left)
    path.lineTo(right)
    path.closeSubpath()
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPath(path)
    painter.restore()


def paint_shape(
    painter: QPainter,
    tool: str,
    start: QPointF,
    end: QPointF,
    color: str,
    width: float,
) -> None:
    """把一次拖动画成标注形状；预览与落到图层走同一套画法，所见即所得。"""
    base = QColor(color)
    pen = QPen(base, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if tool == TOOL_ARROW:
        paint_arrow(painter, start, end, width, base)
        return
    rect = QRectF(start, end).normalized()
    if rect.width() < 1 or rect.height() < 1:
        return
    # 强调框：淡色填充 + 实色描边，观众一眼看到「就是这一块」
    fill = QColor(base)
    fill.setAlpha(46)
    painter.setBrush(fill)
    radius = max(4.0, min(rect.width(), rect.height()) * 0.04)
    painter.drawRoundedRect(rect, radius, radius)


class AnnotationLayer:
    def __init__(self, width: int, height: int, color: str = "#E23B2E", pen_width: Optional[int] = None):
        self.width = int(width)
        self.height = int(height)
        self.lock = threading.RLock()
        self.version = 0
        self._color = color
        self.pen_width = int(pen_width or max(4, round(min(width, height) * 0.0045)))
        self._image = QImage(self.width, self.height, QImage.Format.Format_ARGB32)
        self._image.fill(0)
        self._last: Optional[QPointF] = None

    # ---------- 画笔 ----------
    def set_color(self, color: str) -> None:
        with self.lock:
            self._color = color

    @property
    def color(self) -> str:
        return self._color

    def set_pen_width(self, width: int) -> None:
        with self.lock:
            self.pen_width = int(width)

    def _painter(self) -> QPainter:
        painter = QPainter(self._image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(self._color))
        pen.setWidth(self.pen_width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        return painter

    def begin(self, x: float, y: float) -> None:
        with self.lock:
            self._last = QPointF(x, y)
            # 单击也留下一个圆点，符合「画重点」的直觉
            painter = self._painter()
            painter.drawPoint(QPointF(x, y))
            painter.end()
            self.version += 1

    def extend(self, x: float, y: float) -> None:
        with self.lock:
            if self._last is None:
                self.begin(x, y)
                return
            painter = self._painter()
            painter.drawLine(self._last, QPointF(x, y))
            painter.end()
            self._last = QPointF(x, y)
            self.version += 1

    def end(self) -> None:
        with self.lock:
            self._last = None

    def draw_shape(self, tool: str, start: tuple, end: tuple) -> None:
        """把一次拖拽（强调框 / 箭头）落到图层，下一帧就会被合成进视频。"""
        with self.lock:
            painter = QPainter(self._image)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            paint_shape(
                painter,
                tool,
                QPointF(float(start[0]), float(start[1])),
                QPointF(float(end[0]), float(end[1])),
                self._color,
                self.pen_width,
            )
            painter.end()
            self.version += 1

    def clear(self) -> None:
        with self.lock:
            self._image.fill(0)
            self._last = None
            self.version += 1

    @property
    def has_ink(self) -> bool:
        return self.version > 0

    # ---------- 供绘制 / 合成使用 ----------
    def image(self) -> QImage:
        return self._image

    def bgra(self) -> np.ndarray:
        """当前图层的 BGRA 视图（不拷贝，调用方需在 lock 内使用）。"""
        img = self._image
        buf = np.frombuffer(img.constBits(), dtype=np.uint8)
        stride = img.bytesPerLine()
        return buf.reshape(img.height(), stride)[:, : img.width() * 4].reshape(
            img.height(), img.width(), 4
        )

    def composite_into(self, frame: np.ndarray, compositor: "LayerCompositor") -> None:
        with self.lock:
            if self.version == 0:
                return
            if frame.shape[0] < self.height or frame.shape[1] < self.width:
                return
            compositor.apply(frame, self, self.version)


class LayerCompositor:
    """缓存 alpha 蒙版与颜色，避免每帧都对 200 万像素做全量运算。"""

    def __init__(self) -> None:
        self._version = -1
        self._mask: Optional[np.ndarray] = None
        self._alpha: Optional[np.ndarray] = None
        self._rgb: Optional[np.ndarray] = None

    def apply(self, frame: np.ndarray, layer: AnnotationLayer, version: int) -> None:
        if version != self._version:
            arr = layer.bgra()
            mask = arr[:, :, 3] > 8
            self._version = version
            if not mask.any():
                self._mask = None
                return
            self._mask = mask
            self._alpha = arr[mask, 3].astype(np.uint16).reshape(-1, 1)
            self._rgb = arr[mask, :3].astype(np.uint16)
        if self._mask is None:
            return

        view = frame[: self._mask.shape[0], : self._mask.shape[1], :3]
        dst = view[self._mask].astype(np.uint16)
        blended = (dst * (255 - self._alpha) + self._rgb * self._alpha) // 255
        view[self._mask] = blended.astype(np.uint8)

"""全屏标注覆盖层。

它是「看得见」的画笔层：用户在这里拖动鼠标，笔画同时进入录制管线。
- 未进入画笔模式时鼠标穿透，不会挡住被录界面的点击；
- 进入画笔模式后拦截鼠标，左键画线、右键清空、Esc 退出。
"""

from __future__ import annotations

import os

from PySide6.QtCore import QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .. import theme
from ..annotations import TOOL_LABELS, TOOL_PEN, AnnotationLayer, paint_shape


def scale_for_monitor(monitor: dict) -> float:
    """把 mss 的物理像素坐标换算成 Qt 逻辑坐标的缩放比（处理高 DPI 屏）。"""
    best = None
    for screen in QGuiApplication.screens():
        dpr = screen.devicePixelRatio() or 1.0
        geo = screen.geometry()
        if (
            abs(round(geo.x() * dpr) - int(monitor["left"])) <= 2
            and abs(round(geo.y() * dpr) - int(monitor["top"])) <= 2
        ):
            best = dpr
            break
    if best is None:
        primary = QGuiApplication.primaryScreen()
        best = (primary.devicePixelRatio() if primary else 1.0) or 1.0
    return float(best)


def _exclude_from_capture(widget: QWidget) -> None:
    """Windows 10 2004+ 可把窗口排除在截屏之外，避免「标注被二次合成」。"""
    if os.name != "nt":
        return
    try:
        import ctypes

        hwnd = int(widget.winId())
        ctypes.windll.user32.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), 0x00000011)
    except Exception:
        pass


def _set_native_click_through(widget: QWidget, on: bool) -> None:
    """在窗口已创建之后真正打开/关闭鼠标穿透。

    为什么要走 Win32：`WA_TransparentForMouseEvents` 只在窗口创建时映射成
    `WS_EX_TRANSPARENT`，之后再 setAttribute 只改 Python 侧的标志位，原生样式不变——
    表现就是「进了标注态，鼠标点击照样穿透到下面的窗口」，笔画一个都收不到。
    """
    if os.name != "nt":
        return
    try:
        import ctypes

        GWL_EXSTYLE = -20
        WS_EX_TRANSPARENT = 0x00000020
        SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0004, 0x0010
        SWP_FRAMECHANGED = 0x0020

        user32 = ctypes.windll.user32
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.SetWindowLongW.restype = ctypes.c_long
        user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]

        hwnd = ctypes.c_void_p(int(widget.winId()))
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        new_style = (style | WS_EX_TRANSPARENT) if on else (style & ~WS_EX_TRANSPARENT)
        if new_style != style:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
            user32.SetWindowPos(
                hwnd, None, 0, 0, 0, 0,
                SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
            )
    except Exception:
        pass


class Overlay(QWidget):
    penModeChanged = Signal(bool)
    cleared = Signal()

    def __init__(self, layer: AnnotationLayer, monitor: dict, parent=None):
        super().__init__(parent)
        self._layer = layer
        self._monitor = dict(monitor)
        self._scale = scale_for_monitor(monitor)
        self._pen = False
        self._tool = TOOL_PEN
        self._drawing = False
        self._last_point = None
        self._drag_from = None
        self._drag_to = None

        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)

        s = self._scale
        self.setGeometry(
            QRect(
                round(self._monitor["left"] / s),
                round(self._monitor["top"] / s),
                max(1, round(self._monitor["width"] / s)),
                max(1, round(self._monitor["height"] / s)),
            )
        )
        self.show()
        _exclude_from_capture(self)
        # 建窗之后先按「穿透」收敛一次原生样式，后面进标注态再真正关掉
        self._apply_click_through(not self._pen)

    def _apply_click_through(self, on: bool) -> None:
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, on)
        _set_native_click_through(self, on)

    # ---------- 画笔模式 ----------
    def set_pen_mode(self, on: bool) -> None:
        if on == self._pen:
            return
        self._pen = on
        self._apply_click_through(not on)
        if on:
            self.raise_()
            self.activateWindow()
            self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        else:
            self._drawing = False
            self._drag_from = None
            self._drag_to = None
            self._layer.end()
            self.clearFocus()
        self.penModeChanged.emit(on)
        # 立刻重绘：分层窗口要等这一帧画完（空白处带上 alpha=1）才会开始接收鼠标，
        # 用 update() 排队等下一轮会让刚进标注态的头几百毫秒仍然点不中。
        self.repaint()

    def pen_mode(self) -> bool:
        return self._pen

    def tool(self) -> str:
        return self._tool

    def set_tool(self, tool: str, activate: bool = True) -> None:
        if tool not in TOOL_LABELS:
            return
        self._tool = tool
        self._drag_from = None
        self._drag_to = None
        if activate and not self._pen:
            self.set_pen_mode(True)
        self.update()

    # ---------- 绘制 ----------
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if self._pen:
            # 分层窗口（layered window）在 Windows 上是按像素 alpha 做命中测试的：
            # 全透明的地方点击会直接穿到下面的窗口，笔画永远收不到。
            # 铺一层 alpha=1 的黑（肉眼看不出来）让整块区域都可命中。
            painter.fillRect(self.rect(), QColor(0, 0, 0, 1))
        with self._layer.lock:
            painter.drawImage(self.rect(), self._layer.image())

        if self._pen:
            # 拖拽中的形状只画在预览层，松手才落进图层（成片里只出现最终形状）
            if self._drag_from is not None and self._drag_to is not None:
                paint_shape(
                    painter,
                    self._tool,
                    self._drag_from,
                    self._drag_to,
                    self._layer.color,
                    max(2.0, self._layer.pen_width / max(1e-6, self._scale)),
                )
            pen = QPen(QColor(theme.ACCENT))
            pen.setWidth(2)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(self.rect().adjusted(1, 1, -2, -2))
            self._paint_hint(painter)

    def _paint_hint(self, painter: QPainter) -> None:
        name = TOOL_LABELS.get(self._tool, "画笔")
        text = f"标注中 · {name}　拖动绘制 · 右键清空 · F7/Esc 退出"
        font = QFont(self.font())
        font.setPointSizeF(max(9.5, font.pointSizeF()))
        painter.setFont(font)
        metrics = painter.fontMetrics()
        width = metrics.horizontalAdvance(text) + 24
        height = metrics.height() + 14
        rect = QRectF((self.width() - width) / 2, 16, width, height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(28, 28, 32, 228))
        painter.drawRoundedRect(rect, height / 2, height / 2)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    # ---------- 鼠标 ----------
    def _to_layer(self, pos) -> tuple:
        return pos.x() * self._scale, pos.y() * self._scale

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if not self._pen:
            return
        if event.button() == Qt.MouseButton.RightButton:
            self._layer.clear()
            self._drag_from = None
            self._drag_to = None
            self.cleared.emit()
            self.update()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            if self._tool == TOOL_PEN:
                self._layer.begin(*self._to_layer(event.position()))
                self._drawing = True
            else:
                self._drag_from = event.position()
                self._drag_to = event.position()
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if not self._pen:
            return
        if self._tool == TOOL_PEN:
            if not self._drawing:
                return
            self._layer.extend(*self._to_layer(event.position()))
        elif self._drag_from is not None:
            self._drag_to = event.position()
        else:
            return
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._tool == TOOL_PEN:
            self._drawing = False
            self._layer.end()
        elif self._drag_from is not None:
            start, end = self._drag_from, event.position()
            if abs(end.x() - start.x()) > 2 or abs(end.y() - start.y()) > 2:
                self._layer.draw_shape(self._tool, self._to_layer(start), self._to_layer(end))
            self._drag_from = None
            self._drag_to = None
        self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.set_pen_mode(False)
            return
        if event.key() == Qt.Key.Key_F7:
            self.set_pen_mode(not self._pen)
            return
        super().keyPressEvent(event)

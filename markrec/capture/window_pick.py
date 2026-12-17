"""窗口/控件选择：鼠标移到哪个窗口就亮哪个，单击抓这个窗口。

定位方式不依赖鼠标穿透：直接按 Z 序枚举窗口再判断光标落在谁里面，
所以遮罩本身在最上层也不影响命中判断（遮罩是 Tool 窗口，枚举时被跳过）。
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .. import theme
from ..shot import Geometry, grab_screen, pil_to_qimage
from ..win32 import WindowHandle, capture_window, cursor_pos, window_at


class WindowPicker(QWidget):
    picked = Signal(object)     # PIL.Image
    cancelled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._geo = Geometry.current()
        self._image = None
        self._target: WindowHandle | None = None

        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._probe)

    def start(self) -> None:
        image, geo = grab_screen()
        self._geo = geo
        self._image = pil_to_qimage(image)
        self.setGeometry(geo.logical)
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()
        self._timer.start()

    # ------------------------------------------------------------ 悬停探测
    def _probe(self) -> None:
        x, y = cursor_pos()
        target = window_at(x, y)
        if target is None or (self._target and target.hwnd == self._target.hwnd):
            return
        self._target = target
        self.update()

    # ------------------------------------------------------------ 绘制
    def paintEvent(self, event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        if self._image is not None:
            painter.drawImage(self.rect(), self._image)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 110))

        if self._target is not None:
            rect = self._to_logical(self._target.rect)
            source = self._to_image_rect(rect)
            painter.drawImage(QRectF(rect), self._image, QRectF(source))
            painter.setPen(QPen(QColor(theme.ACCENT), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(rect.adjusted(1, 1, -1, -1))
            self._draw_label(painter, rect, self._target.title)

        font = QFont()
        font.setPixelSize(12)
        painter.setFont(font)
        hint = "单击抓取该窗口　·　Esc 取消"
        metrics = painter.fontMetrics()
        w = metrics.horizontalAdvance(hint) + 28
        h = metrics.height() + 14
        box = QRectF((self.width() - w) / 2, 24, w, h)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(20, 20, 24, 208))
        painter.drawRoundedRect(box, 8, 8)
        painter.setPen(QColor(255, 255, 255, 220))
        painter.drawText(box, Qt.AlignCenter, hint)

    def _draw_label(self, painter: QPainter, rect: QRect, text: str) -> None:
        if not text:
            return
        font = QFont()
        font.setPixelSize(12)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        shown = metrics.elidedText(text, Qt.ElideRight, 380)
        w = metrics.horizontalAdvance(shown) + 18
        h = metrics.height() + 12
        x = max(8, rect.x())
        y = rect.y() - h - 6
        if y < 8:
            y = rect.y() + 6
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(28, 28, 32, 236))
        painter.drawRoundedRect(QRectF(x, y, w, h), 6, 6)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(QRectF(x, y, w, h), Qt.AlignCenter, shown)

    def _to_logical(self, physical: tuple) -> QRect:
        dpr = self._geo.dpr or 1.0
        left, top, right, bottom = physical
        return QRect(
            int(round(left / dpr)) + self._geo.logical.x(),
            int(round(top / dpr)) + self._geo.logical.y(),
            max(1, int(round((right - left) / dpr))),
            max(1, int(round((bottom - top) / dpr))),
        )

    def _to_image_rect(self, logical: QRect) -> QRect:
        dpr = self._geo.dpr or 1.0
        return QRect(
            int((logical.x() - self._geo.logical.x()) * dpr),
            int((logical.y() - self._geo.logical.y()) * dpr),
            max(1, int(logical.width() * dpr)),
            max(1, int(logical.height() * dpr)),
        )

    # ------------------------------------------------------------ 交互
    def mouseMoveEvent(self, event) -> None:  # noqa: ANN001
        self._probe()

    def mousePressEvent(self, event) -> None:  # noqa: ANN001
        if event.button() == Qt.RightButton:
            self._cancel()
            return
        if self._target is None:
            return
        self._timer.stop()
        target = self._target
        self.hide()

        image = capture_window(target.hwnd)
        if image is None:  # PrintWindow 被拒（部分游戏/受保护窗口）就退回截屏裁剪
            from ..shot import grab_physical

            left, top, right, bottom = target.rect
            image = grab_physical(QRect(left, top, right - left, bottom - top))
        self.picked.emit(image)
        self.close()

    def keyPressEvent(self, event) -> None:  # noqa: ANN001
        if event.key() == Qt.Key_Escape:
            self._cancel()
            return
        super().keyPressEvent(event)

    def _cancel(self) -> None:
        self._timer.stop()
        self.hide()
        self.cancelled.emit()
        self.close()

    def closeEvent(self, event) -> None:  # noqa: ANN001
        self._timer.stop()
        super().closeEvent(event)

"""区域选择遮罩：整块虚拟桌面铺一层，拖出一个矩形。

交互对齐 FastStone：
- 拖拽时右下角实时显示「宽 × 高」；
- 松手即确认，Esc / 右键取消；
- 选区外压暗，选区内保持原始亮度，方便判断边界；
- 截图模式用系统蓝，录制模式用红色，一眼区分当前在干什么。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QKeyEvent, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .. import theme
from ..shot import Geometry, grab_screen, pil_to_qimage


class RegionSelector(QWidget):
    selected = Signal(QRect)   # 物理像素矩形
    cancelled = Signal()

    def __init__(self, mode: str = "shot", parent=None):
        super().__init__(parent)
        self.mode = mode
        self._accent = QColor(theme.REC_RED if mode == "record" else theme.ACCENT)
        self._image: QImage = QImage()
        self._geo = Geometry.current()
        self._origin: QPoint | None = None
        self._current: QPoint | None = None
        self._dragging = False

        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setCursor(Qt.CrossCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)

    # ------------------------------------------------------------ 生命周期
    def start(self) -> None:
        screen_image, geo = grab_screen()
        self._geo = geo
        self._image = pil_to_qimage(screen_image)
        self.setGeometry(geo.logical)
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    # ------------------------------------------------------------ 绘制
    def _selection(self) -> QRect:
        if self._origin is None or self._current is None:
            return QRect()
        return QRect(self._origin, self._current).normalized()

    def paintEvent(self, event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        if not self._image.isNull():
            painter.drawImage(self.rect(), self._image)

        painter.fillRect(self.rect(), QColor(0, 0, 0, 96))
        selection = self._selection()
        if selection.isValid() and selection.width() > 0 and selection.height() > 0:
            # 选区内重画原图（局部还原亮度）
            source = self._to_image_rect(selection)
            painter.drawImage(QRectF(selection), self._image, QRectF(source))
            pen = QPen(self._accent, 1)
            painter.setPen(pen)
            painter.drawRect(selection.adjusted(0, 0, -1, -1))
            self._draw_handles(painter, selection)
            self._draw_size_chip(painter, selection)
        self._draw_hint(painter)

    def _to_image_rect(self, logical: QRect) -> QRect:
        dpr = self._geo.dpr or 1.0
        return QRect(
            int((logical.x() - self._geo.logical.x()) * dpr),
            int((logical.y() - self._geo.logical.y()) * dpr),
            max(1, int(logical.width() * dpr)),
            max(1, int(logical.height() * dpr)),
        )

    def _draw_handles(self, painter: QPainter, rect: QRect) -> None:
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255))
        size = 5
        for point in (rect.topLeft(), rect.topRight(), rect.bottomLeft(), rect.bottomRight()):
            painter.drawRect(QRect(point.x() - size // 2, point.y() - size // 2, size, size))
        painter.setBrush(Qt.NoBrush)

    def _draw_size_chip(self, painter: QPainter, rect: QRect) -> None:
        text = f"{rect.width()} × {rect.height()}"
        font = QFont()
        font.setPixelSize(12)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        pad_x, pad_y = 8, 5
        w = metrics.horizontalAdvance(text) + pad_x * 2
        h = metrics.height() + pad_y * 2

        x = rect.right() - w
        y = rect.bottom() + 8
        if y + h > self.height():
            y = rect.top() - h - 8
        x = max(8, min(x, self.width() - w - 8))
        y = max(8, y)

        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(28, 28, 32, 232))
        painter.drawRoundedRect(QRectF(x, y, w, h), 6, 6)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(QRectF(x, y, w, h), Qt.AlignCenter, text)

    def _draw_hint(self, painter: QPainter) -> None:
        label = "拖拽选择录制区域" if self.mode == "record" else "拖拽选择区域"
        hint = f"{label}　·　Esc 取消"
        font = QFont()
        font.setPixelSize(12)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        w = metrics.horizontalAdvance(hint) + 28
        h = metrics.height() + 14
        rect = QRectF((self.width() - w) / 2, 24, w, h)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(20, 20, 24, 208))
        painter.drawRoundedRect(rect, 8, 8)
        painter.setPen(QColor(255, 255, 255, 220))
        painter.drawText(rect, Qt.AlignCenter, hint)

    # ------------------------------------------------------------ 交互
    def mousePressEvent(self, event) -> None:  # noqa: ANN001
        if event.button() == Qt.RightButton:
            self._cancel()
            return
        self._dragging = True
        self._origin = event.position().toPoint()
        self._current = self._origin
        self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: ANN001
        if self._dragging:
            self._current = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001
        self._dragging = False
        selection = self._selection()
        if selection.width() < 8 or selection.height() < 8:
            self._cancel()
            return
        self._finish(selection)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Escape:
            self._cancel()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------ 收尾
    def _finish(self, logical: QRect) -> None:
        physical = self._geo.to_physical(logical)
        self.hide()
        self.selected.emit(physical)
        self.close()

    def _cancel(self) -> None:
        self.hide()
        self.cancelled.emit()
        self.close()

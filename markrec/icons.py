"""图标全部用 QPainter 现画，不走图片资源。

好处：任意 DPI 都清晰、二进制体积小、开源仓库里没有版权不明的素材。
风格统一：1.6px 描边、圆头圆角、20×20 画布、留 2px 内边距。
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

CANVAS = 20.0


def _pen(painter: QPainter, color: QColor, width: float = 1.6) -> None:
    pen = QPen(color, width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)


def _draw(name: str, painter: QPainter, color: QColor) -> None:
    painter.setRenderHint(QPainter.Antialiasing)
    accent = QColor(color)

    if name == "rect":
        _pen(painter, accent)
        painter.drawRoundedRect(QRectF(3.2, 4.6, 13.6, 10.8), 2, 2)
        painter.drawLine(QPointF(10, 2.4), QPointF(10, 5.0))
        painter.drawLine(QPointF(10, 15.0), QPointF(10, 17.6))
        painter.drawLine(QPointF(1.4, 10), QPointF(3.6, 10))

    elif name == "window":
        _pen(painter, accent)
        painter.drawRoundedRect(QRectF(2.8, 3.6, 14.4, 12.8), 2, 2)
        painter.drawLine(QPointF(2.8, 7.4), QPointF(17.2, 7.4))
        painter.setBrush(accent)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(5.0, 5.5), 0.9, 0.9)
        painter.drawEllipse(QPointF(7.4, 5.5), 0.9, 0.9)

    elif name == "fullscreen":
        _pen(painter, accent)
        # 四角括号
        for x, y, dx, dy in ((3, 3, 1, 1), (17, 3, -1, 1), (3, 17, 1, -1), (17, 17, -1, -1)):
            path = QPainterPath(QPointF(x + dx * 5, y))
            path.lineTo(QPointF(x, y))
            path.lineTo(QPointF(x, y + dy * 5))
            painter.drawPath(path)

    elif name == "timer":
        _pen(painter, accent)
        painter.drawEllipse(QRectF(3.4, 4.4, 13.2, 13.2))
        painter.drawLine(QPointF(10, 4.4), QPointF(10, 1.8))
        painter.drawLine(QPointF(7.6, 1.8), QPointF(12.4, 1.8))
        painter.drawLine(QPointF(10, 11), QPointF(10, 7.6))
        painter.drawLine(QPointF(10, 11), QPointF(12.8, 12.4))

    elif name == "scroll":
        _pen(painter, accent)
        painter.drawRoundedRect(QRectF(4.4, 2.6, 11.2, 14.8), 2, 2)
        painter.drawLine(QPointF(7.4, 6.0), QPointF(12.6, 6.0))
        painter.drawLine(QPointF(7.4, 8.6), QPointF(12.6, 8.6))
        path = QPainterPath(QPointF(10, 11.2))
        path.lineTo(QPointF(10, 14.8))
        painter.drawPath(path)
        path = QPainterPath(QPointF(7.8, 12.8))
        path.lineTo(QPointF(10, 15.0))
        path.lineTo(QPointF(12.2, 12.8))
        painter.drawPath(path)

    elif name == "clipboard":
        _pen(painter, accent)
        # 后面是写字板，前面斜贴一张纸：一眼能跟「滚动截图」那张纸分开
        painter.drawRoundedRect(QRectF(2.8, 3.6, 10.4, 14.0), 2, 2)
        painter.drawRoundedRect(QRectF(6.0, 1.6, 4.4, 3.0), 1.2, 1.2)
        painter.setBrush(QColor(255, 255, 255))
        painter.drawRoundedRect(QRectF(8.6, 7.0, 8.6, 10.6), 1.4, 1.4)
        _pen(painter, accent, 1.1)
        painter.drawLine(QPointF(10.6, 10.4), QPointF(15.2, 10.4))
        painter.drawLine(QPointF(10.6, 13.0), QPointF(15.2, 13.0))
        painter.drawLine(QPointF(10.6, 15.6), QPointF(13.4, 15.6))

    elif name == "record":
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#E23B2E"))
        painter.drawEllipse(QPointF(10, 10), 5.6, 5.6)
        painter.setBrush(QColor(255, 255, 255, 60))
        painter.drawEllipse(QPointF(10, 10), 7.6, 7.6)

    elif name == "video":
        _pen(painter, accent)
        painter.drawRoundedRect(QRectF(2.6, 5.2, 10.6, 9.6), 2, 2)
        path = QPainterPath(QPointF(13.2, 10))
        path.lineTo(QPointF(17.4, 6.6))
        path.lineTo(QPointF(17.4, 13.4))
        path.closeSubpath()
        painter.drawPath(path)

    elif name == "folder":
        _pen(painter, accent)
        path = QPainterPath(QPointF(2.8, 6.0))
        path.lineTo(8.0, 6.0)
        path.lineTo(9.4, 4.2)
        path.lineTo(17.2, 4.2)
        path.lineTo(17.2, 15.4)
        path.lineTo(2.8, 15.4)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPointF(2.8, 7.8), QPointF(17.2, 7.8))

    elif name == "settings":
        _pen(painter, accent)
        painter.drawEllipse(QPointF(10, 10), 2.6, 2.6)
        painter.drawEllipse(QPointF(10, 10), 5.6, 5.6)
        for angle in range(0, 360, 45):
            painter.save()
            painter.translate(10, 10)
            painter.rotate(angle)
            painter.drawLine(QPointF(0, -5.6), QPointF(0, -7.6))
            painter.restore()

    elif name == "close":
        _pen(painter, accent)
        painter.drawLine(QPointF(5.5, 5.5), QPointF(14.5, 14.5))
        painter.drawLine(QPointF(14.5, 5.5), QPointF(5.5, 14.5))

    elif name == "pen":
        _pen(painter, accent)
        path = QPainterPath(QPointF(4.4, 15.6))
        path.lineTo(6.4, 10.6)
        path.lineTo(12.4, 4.6)
        path.lineTo(15.4, 7.6)
        path.lineTo(9.4, 13.6)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPointF(3.2, 17.2), QPointF(6.6, 17.2))

    elif name == "arrow":
        _pen(painter, accent)
        painter.drawLine(QPointF(3.6, 16.4), QPointF(15.6, 4.4))
        path = QPainterPath(QPointF(15.6, 4.4))
        path.lineTo(QPointF(10.4, 5.0))
        path.moveTo(QPointF(15.6, 4.4))
        path.lineTo(QPointF(15.0, 9.6))
        painter.drawPath(path)

    elif name == "text":
        _pen(painter, accent)
        painter.drawLine(QPointF(5.4, 4.4), QPointF(14.6, 4.4))
        painter.drawLine(QPointF(10, 4.4), QPointF(10, 15.6))
        painter.drawLine(QPointF(7.4, 15.6), QPointF(12.6, 15.6))

    elif name == "highlight":
        _pen(painter, QColor(accent.red(), accent.green(), accent.blue(), 110), 5.6)
        painter.drawLine(QPointF(4.4, 13.2), QPointF(15.6, 13.2))
        _pen(painter, accent, 1.3)
        painter.drawLine(QPointF(4.4, 6.0), QPointF(15.6, 6.0))

    elif name == "mosaic":
        _pen(painter, accent, 1.2)
        painter.drawRoundedRect(QRectF(3.4, 3.4, 13.2, 13.2), 2, 2)
        painter.setBrush(accent)
        painter.setPen(Qt.NoPen)
        for gx in range(3):
            for gy in range(3):
                if (gx + gy) % 2 == 0:
                    painter.drawRect(QRectF(4.6 + gx * 3.8, 4.6 + gy * 3.8, 3.0, 3.0))

    elif name in ("undo", "redo"):
        _pen(painter, accent)
        flip = -1 if name == "redo" else 1
        painter.save()
        painter.translate(10, 11)
        painter.scale(flip, 1)
        path = QPainterPath(QPointF(-5.6, 1.4))
        path.arcTo(QRectF(-5.6, -4.6, 11.2, 11.2), 160, -230)
        painter.drawPath(path)
        arrow = QPainterPath(QPointF(-5.6, 1.4))
        arrow.lineTo(QPointF(-7.6, -2.4))
        arrow.moveTo(QPointF(-5.6, 1.4))
        arrow.lineTo(QPointF(-1.6, 0.6))
        painter.drawPath(arrow)
        painter.restore()

    elif name == "copy":
        _pen(painter, accent)
        painter.drawRoundedRect(QRectF(3.0, 3.0, 9.6, 11.6), 2, 2)
        painter.drawRoundedRect(QRectF(7.4, 6.4, 9.6, 11.0), 2, 2)

    elif name == "save":
        _pen(painter, accent)
        path = QPainterPath(QPointF(3.2, 5.0))
        path.lineTo(14.0, 5.0)
        path.lineTo(17.0, 8.0)
        path.lineTo(17.0, 15.6)
        path.lineTo(3.2, 15.6)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawRect(QRectF(6.6, 5.0, 6.4, 4.0))
        painter.drawRect(QRectF(6.2, 11.0, 7.6, 4.6))

    elif name == "trash":
        _pen(painter, accent)
        painter.drawLine(QPointF(4.2, 6.2), QPointF(15.8, 6.2))
        painter.drawLine(QPointF(8.0, 6.2), QPointF(8.6, 4.0))
        painter.drawLine(QPointF(8.6, 4.0), QPointF(11.4, 4.0))
        painter.drawLine(QPointF(11.4, 4.0), QPointF(12.0, 6.2))
        path = QPainterPath(QPointF(5.4, 6.2))
        path.lineTo(6.2, 16.4)
        path.lineTo(13.8, 16.4)
        path.lineTo(14.6, 6.2)
        painter.drawPath(path)

    elif name == "pin":
        _pen(painter, accent)
        painter.drawLine(QPointF(10, 3.0), QPointF(10, 12.0))
        painter.drawLine(QPointF(6.4, 12.0), QPointF(13.6, 12.0))
        painter.drawLine(QPointF(10, 12.0), QPointF(10, 17.4))
        _pen(painter, accent, 3.0)
        painter.drawPoint(QPointF(10, 3.4))


@lru_cache(maxsize=256)
def glyph(name: str, color: str = "#2B2B30", size: int = 20) -> QIcon:
    """生成一个透明底图标，内部按 2 倍分辨率绘制以保证高分屏清晰。"""
    scale = 2
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.scale(size * scale / CANVAS, size * scale / CANVAS)
    _draw(name, painter, QColor(color))
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return QIcon(pixmap)


def pixmap(name: str, color: str = "#2B2B30", size: int = 20) -> QPixmap:
    return glyph(name, color, size).pixmap(size, size)

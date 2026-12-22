"""基础控件：卡片、开关、分段控件、音量条。统一由 theme 提供色值与圆角。"""

from __future__ import annotations

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import theme


def label(text: str, obj: str = "", wrap: bool = False) -> QLabel:
    lbl = QLabel(text)
    if obj:
        lbl.setObjectName(obj)
    lbl.setWordWrap(wrap)
    return lbl


def hrow(*items, spacing: int = 8, stretch_last: bool = False) -> QWidget:
    widget = QWidget()
    layout = QHBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    for i, item in enumerate(items):
        if item == "stretch":
            layout.addStretch(1)
            continue
        if isinstance(item, int):
            layout.addSpacing(item)
            continue
        layout.addWidget(item)
    if stretch_last:
        layout.addStretch(1)
    return widget


class ComboBox(QComboBox):
    """自绘下拉箭头的下拉框：QSS 里的旋转三角在 Qt 上不可靠，干脆自己画。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(theme.TEXT_SECONDARY))
        pen.setWidthF(1.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = self.width() - 16.0
        cy = self.height() / 2.0
        painter.drawPolyline(
            QPolygonF([QPointF(cx - 4.5, cy - 2.0), QPointF(cx, cy + 2.6), QPointF(cx + 4.5, cy - 2.0)])
        )


class Card(QFrame):
    """Mica 风格内容卡片：白底 + 极轻描边 + 12px 圆角。"""

    def __init__(self, title: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 14, 16, 14)
        self.body.setSpacing(8)
        if title:
            self.body.addWidget(label(title, "CardTitle"))


class PenSwatch(QAbstractButton):
    """标注笔色小圆点。"""

    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(22, 22)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(3, 3, 16, 16)
        if self.isChecked():
            painter.setPen(QPen(QColor(theme.ACCENT), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(1, 1, 20, 20))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(rect)


class ColorSwatchButton(QAbstractButton):
    """圆角色块按钮：显示当前颜色，点一下由调用方弹取色对话框。"""

    def __init__(self, color: str = "#0067C0", parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(30, 26)
        self.setToolTip("点击选择颜色")

    def color(self) -> QColor:
        return QColor(self._color)

    def set_color(self, color) -> None:  # noqa: ANN001 - 接受 QColor / "#RRGGBB"
        qcolor = QColor(color)
        if not qcolor.isValid():
            return
        self._color = qcolor
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(2, 2, self.width() - 4, self.height() - 4)
        painter.setPen(QPen(QColor(0, 0, 0, 70), 1.2))
        painter.setBrush(self._color)
        painter.drawRoundedRect(rect, 6, 6)


class ToggleSwitch(QAbstractButton):
    """Win11 风格的开关，180ms 缓动（符合 HIG「动效 200–400ms 内可感知即可」）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(42, 22)
        self._offset = 0.0
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(180)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, value: float) -> None:
        self._offset = float(value)
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)

        off = QColor("#C6C6CC")
        on = QColor(theme.ACCENT)
        if not self.isEnabled():
            off, on = QColor("#DCDCE0"), QColor("#B9D4EA")
        t = self._offset
        track = QColor(
            int(off.red() + (on.red() - off.red()) * t),
            int(off.green() + (on.green() - off.green()) * t),
            int(off.blue() + (on.blue() - off.blue()) * t),
        )
        h = self.height()
        radius = h / 2
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(0, 0, self.width(), h), radius, radius)

        knob = h - 4
        x = 2 + t * (self.width() - knob - 4)
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(QRectF(x, 2, knob, knob))


class SegmentedControl(QWidget):
    """两三个互斥选项的分段控件（如帧率 30 / 60）。"""

    valueChanged = Signal(object)

    def __init__(self, options, parent=None):
        super().__init__(parent)
        self._buttons = []
        frame = QFrame(self)
        frame.setObjectName("Segmented")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(2)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)

        for value, text in options:
            btn = QPushButton(text)
            btn.setObjectName("Segment")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, v=value: self.set_value(v))
            layout.addWidget(btn)
            self._buttons.append((value, btn))
        self._value = options[0][0]
        self._sync()

    def set_value(self, value, emit: bool = True) -> None:
        if value == self._value:
            self._sync()
            return
        self._value = value
        self._sync()
        if emit:
            self.valueChanged.emit(value)

    def value(self):
        return self._value

    def _sync(self) -> None:
        for value, btn in self._buttons:
            btn.setChecked(value == self._value)


class LevelMeter(QWidget):
    """麦克风电平条：4px 高，录制时用来确认「有没有声音」。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._value = 0.0
        self.setFixedHeight(4)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_level(self, value: float) -> None:
        value = max(0.0, min(1.0, float(value)))
        if abs(value - self._value) < 0.01:
            return
        self._value = value
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        rect = QRectF(0, 0, self.width(), self.height())
        painter.setBrush(QColor(0, 0, 0, 22))
        painter.drawRoundedRect(rect, 2, 2)
        if self._value > 0:
            color = QColor(theme.OK_GREEN)
            if self._value > 0.85:
                color = QColor(theme.DANGER)
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(0, 0, self.width() * self._value, self.height()), 2, 2)


class PenSwatch(QAbstractButton):
    """标注笔色小圆点。"""

    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(22, 22)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(3, 3, 16, 16)
        if self.isChecked():
            painter.setPen(QPen(QColor(theme.ACCENT), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(1, 1, 20, 20))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(rect)

"""鼠标悬停即显的中文提示（自己画的小气泡，不是 QToolTip）。

为什么不用 QToolTip：它一发出来就被 Qt 自己的复用/隐藏逻辑处理，遇上工具条这种
「悬停时还会自己重绘、刷新 hover 状态」的窗口，提示刚弹出就收到一个 Hide 事件，
表现就是一闪而过。这里用一个透明无边框、且对鼠标完全透传的小窗口自己画：

- 鼠标移上去 250 ms 弹出，**停留在按钮上就一直在**，不自己消失；
- 鼠标离开按钮才收，移到提示本身也不会把它顶掉（鼠标事件被透传）；
- 提示窗口设了 WDA_EXCLUDEFROMCAPTURE，录屏/截图里不会出现这块小字。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QApplication, QWidget

DELAY_MS = 250
POLL_MS = 120
PAD_X = 9.0
PAD_Y = 5.0
RADIUS = 7.0


class TipBubble(QWidget):
    """深色小气泡：圆角底 + 一行文字，不接收鼠标。"""

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.Tool
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.NoDropShadowWindowHint
            | Qt.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self._text = ""
        self._excluded = False

        font = QFont()
        font.setPointSizeF(9.0)
        self.setFont(font)

    def set_text(self, text: str) -> None:
        self._text = text
        metrics = QFontMetricsF(self.font())
        width = min(460.0, metrics.horizontalAdvance(text) + PAD_X * 2)
        height = metrics.height() + PAD_Y * 2
        self.resize(int(round(width)), int(round(height)))

    def text(self) -> str:
        return self._text

    def show_at(self, anchor: QPoint) -> None:
        """anchor 是要贴着的按钮在屏幕上的矩形中心正下方那一点。"""
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else None
        x = anchor.x() - self.width() // 2
        y = anchor.y()
        if area is not None:
            if y + self.height() > area.bottom():
                y = anchor.y() - self.height() - 34   # 下面放不下就翻到上方
            x = max(area.left() + 4, min(x, area.right() - self.width() - 4))
            y = max(area.top() + 4, y)
        self.move(x, y)
        self.show()
        self.raise_()
        if not self._excluded:
            self._excluded = True
            try:
                from ..win32 import exclude_from_capture

                exclude_from_capture(int(self.winId()))
            except Exception:  # noqa: BLE001
                pass

    def paintEvent(self, event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        painter.setPen(QPen(QColor(255, 255, 255, 26), 1))
        painter.setBrush(QColor(32, 32, 36, 238))
        painter.drawRoundedRect(rect, RADIUS, RADIUS)
        painter.setPen(QColor(240, 240, 245))
        painter.drawText(
            rect.adjusted(PAD_X, PAD_Y, -PAD_X, -PAD_Y),
            int(Qt.AlignLeft | Qt.AlignVCenter),
            self._text,
        )


class HoverTips(QObject):
    def __init__(self, app: QApplication):
        super().__init__(app)
        self._app = app
        self._widget = None
        self._bubble = TipBubble()
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.setInterval(DELAY_MS)
        self._delay.timeout.connect(self._show)
        self._poll = QTimer(self)
        self._poll.setInterval(POLL_MS)
        self._poll.timeout.connect(self._tick)
        app.installEventFilter(self)

    # ---------- 事件 ----------
    def eventFilter(self, obj, event):  # noqa: N802
        if isinstance(obj, QWidget) and obj is not self._bubble:
            kind = event.type()
            if kind == QEvent.Type.Enter:
                tip = obj.toolTip()
                if tip:
                    if self._bubble.isVisible() and self._bubble.text() != tip:
                        # 已经显示着，移到隔壁按钮就立刻换字，不用再等一轮
                        self._widget = obj
                        self._bubble.set_text(tip)
                        self._place(obj)
                    else:
                        self.hide()
                        self._widget = obj
                        self._delay.start()
            elif kind in (
                QEvent.Type.Leave,
                QEvent.Type.Hide,
                QEvent.Type.MouseButtonPress,
                QEvent.Type.WindowDeactivate,
            ):
                self.hide()
        return False

    # ---------- 显示 ----------
    def hide(self) -> None:
        self._delay.stop()
        self._poll.stop()
        if self._bubble.isVisible():
            self._bubble.hide()
        self._widget = None

    def _place(self, widget: QWidget) -> None:
        below = widget.mapToGlobal(QPoint(widget.width() // 2, widget.height() + 10))
        self._bubble.show_at(below)

    def _show(self) -> None:
        widget = self._widget
        if widget is None or not widget.isVisible() or not widget.toolTip():
            return
        self._bubble.set_text(widget.toolTip())
        self._place(widget)
        self._poll.start()

    def _tick(self) -> None:
        """鼠标还在按钮上就一直留着；移出去（按钮被点了、窗口重排了）就收。"""
        widget = self._widget
        if widget is None or not widget.isVisible():
            self.hide()
            return
        pos = QCursor.pos()
        if not widget.rect().contains(widget.mapFromGlobal(pos)):
            self.hide()

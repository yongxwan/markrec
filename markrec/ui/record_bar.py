"""录制中的悬浮胶囊：时长、体积、画笔、截图、停止。

自己不进画面靠 SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)：抓帧走的是
GDI BitBlt，被排除的窗口不会出现在抓到的画面里（实测有效，见 docs/installer.md）。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from .. import theme
from ..win32 import exclude_from_capture

_BAR_QSS = f"""
QPushButton#BarBtn {{
    background: rgba(255,255,255,26);
    border: none;
    border-radius: 8px;
    color: {theme.BAR_TEXT};
    min-height: 30px;
    padding: 0 12px;
    font-size: 12px;
}}
QPushButton#BarBtn:hover {{ background: rgba(255,255,255,46); }}
QPushButton#BarBtn:pressed {{ background: rgba(255,255,255,20); }}
QPushButton#BarBtn:checked {{
    background: rgba(255,255,255,236);
    color: #16181D;
    font-weight: 600;
}}
QPushButton#ToolBtn {{
    background: rgba(255,255,255,20);
    border: none;
    border-radius: 7px;
    color: {theme.BAR_SUBTEXT};
    min-height: 26px;
    padding: 0 10px;
    font-size: 11.5px;
}}
QPushButton#ToolBtn:hover {{ background: rgba(255,255,255,40); color: {theme.BAR_TEXT}; }}
QPushButton#ToolBtn:checked {{
    background: {theme.ACCENT};
    color: #FFFFFF;
    font-weight: 600;
}}
QPushButton#StopBtn {{
    background: {theme.REC_RED};
    border: none;
    border-radius: 8px;
    color: #FFFFFF;
    min-height: 30px;
    padding: 0 14px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#StopBtn:hover {{ background: #C9302A; }}
QPushButton#StopBtn:disabled {{
    background: rgba(255,255,255,26);
    color: rgba(255,255,255,150);
}}
QPushButton#BarBtn:disabled, QPushButton#ToolBtn:disabled {{
    color: rgba(255,255,255,90);
    background: rgba(255,255,255,14);
}}
QLabel#BarTime {{
    color: {theme.BAR_TEXT};
    font-size: 13px;
    font-weight: 600;
}}
QLabel#BarSub {{ color: {theme.BAR_SUBTEXT}; font-size: 11px; }}
"""


class RecordBar(QWidget):
    penToggled = Signal(bool)
    toolChanged = Signal(str)
    clearRequested = Signal()
    screenshotRequested = Signal()
    stopRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setStyleSheet(_BAR_QSS)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._drag_pos = None
        self._dragged = False
        # 收尾（封装 MP4）进度：None = 不在收尾；0–99 = 百分比；-1 = 进度不可知
        self._progress: int | None = None
        self._sweep = 0.0
        self._sweep_timer = QTimer(self)
        self._sweep_timer.setInterval(40)
        self._sweep_timer.timeout.connect(self._tick_sweep)
        self._build()
        self._place()
        # 录制期间的胶囊同样会被别的程序挤下去，定时补回最顶层
        self._top_timer = QTimer(self)
        self._top_timer.setInterval(1200)
        self._top_timer.timeout.connect(self._keep_on_top)
        self._top_timer.start()

    def _keep_on_top(self) -> None:
        try:
            from ..win32 import enforce_topmost, is_topmost

            hwnd = int(self.winId())
            if not is_topmost(hwnd):
                enforce_topmost(hwnd)
        except Exception:
            pass

    def _build(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 12, 10)
        layout.setSpacing(10)

        self.time_label = QLabel("00:00")
        self.time_label.setObjectName("BarTime")
        self.size_label = QLabel("0.0 MB")
        self.size_label.setObjectName("BarSub")

        self.pen_btn = QPushButton("标注")
        self.pen_btn.setObjectName("BarBtn")
        self.pen_btn.setCheckable(True)
        self.pen_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pen_btn.setToolTip("开启后可在画面上标注重点（F7 开/关）")
        self.pen_btn.toggled.connect(self._on_pen_toggled)

        # 工具组：只有开标注时才出现，平时保持胶囊紧凑
        self.tools = QWidget(self)
        tool_layout = QHBoxLayout(self.tools)
        tool_layout.setContentsMargins(0, 0, 0, 0)
        tool_layout.setSpacing(6)
        self.tool_group = QButtonGroup(self)
        self.tool_group.setExclusive(True)
        self._tool_buttons = {}
        for key, text, tip in (
            ("pen", "画笔", "自由画线"),
            ("rect", "强调框", "框住一块区域，半透明填充＋描边"),
            ("arrow", "箭头", "指向具体位置"),
        ):
            btn = QPushButton(text)
            btn.setObjectName("ToolBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _=False, k=key: self.toolChanged.emit(k))
            self.tool_group.addButton(btn)
            tool_layout.addWidget(btn)
            self._tool_buttons[key] = btn
        self._tool_buttons["pen"].setChecked(True)

        self.clear_btn = QPushButton("清空")
        self.clear_btn.setObjectName("ToolBtn")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.setToolTip("清掉画面上所有标注（右键同上）")
        self.clear_btn.clicked.connect(self.clearRequested.emit)
        tool_layout.addWidget(self.clear_btn)
        self.tools.setVisible(False)

        self.shot_btn = QPushButton("截图")
        self.shot_btn.setObjectName("BarBtn")
        self.shot_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shot_btn.setToolTip("保存当前画面（含标注，F8）")
        self.shot_btn.clicked.connect(self.screenshotRequested.emit)

        self.stop_btn = QPushButton("停止")
        self.stop_btn.setObjectName("StopBtn")
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.setToolTip("结束录制并保存 MP4（F9）")
        self.stop_btn.clicked.connect(self.stopRequested.emit)

        layout.addWidget(self.time_label)
        layout.addWidget(self.size_label)
        layout.addSpacing(4)
        layout.addWidget(self.pen_btn)
        layout.addWidget(self.tools)
        layout.addWidget(self.shot_btn)
        layout.addWidget(self.stop_btn)
        self.adjustSize()

    def _place(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.adjustSize()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + 24
        self.move(max(geo.x(), x), y)

    # ---------- 状态 ----------
    def _on_pen_toggled(self, on: bool) -> None:
        self.tools.setVisible(on)
        self.adjustSize()
        if not self._dragged:
            self._place()
        self.penToggled.emit(on)

    def set_tool(self, tool: str) -> None:
        btn = self._tool_buttons.get(tool)
        if btn is not None:
            btn.setChecked(True)

    def set_finalizing(self, percent: int, stage: str = "") -> None:
        """进入/更新「保存中」状态：按钮全部禁用，胶囊下方走一条进度条。

        percent: 0–99 确定进度，-1 表示进度不可知（例如 ffmpeg 正在重写索引）。
        """
        self._progress = int(percent)
        if self._progress < 0:
            if not self._sweep_timer.isActive():
                self._sweep_timer.start()
        else:
            self._sweep_timer.stop()
        for btn in self._lockable():
            btn.setEnabled(False)
        self.pen_btn.setToolTip("")
        self.time_label.setText(
            "保存中 99%" if self._progress >= 99 else (
                "保存中 %d%%" % self._progress if self._progress >= 0 else "保存中"
            )
        )
        self.size_label.setText(stage or "封装 MP4")
        self.stop_btn.setText("保存中…")
        self.stop_btn.setToolTip("正在生成 MP4，请勿重复点击")
        # 胶囊宽度是按文字自适应出来的，改完文字立刻让布局重新量一次，
        # 否则阶段说明会被省略成「整理文件索引…」
        self.layout().activate()
        self.size_label.setMinimumWidth(self.size_label.sizeHint().width())
        self.adjustSize()
        self.layout().activate()
        self.update()

    def _lockable(self) -> tuple:
        return (self.pen_btn, self.shot_btn, self.stop_btn, self.clear_btn) + tuple(
            self._tool_buttons.values()
        )

    def _tick_sweep(self) -> None:
        self._sweep = (self._sweep + 0.02) % 1.0
        self.update()

    def _clear_finalizing(self) -> None:
        if self._progress is not None:
            self._sweep_timer.stop()
            self._progress = None
            for btn in self._lockable():
                btn.setEnabled(True)
            self.stop_btn.setText("停止")
            self.stop_btn.setToolTip("结束录制并保存 MP4（F9）")
            self.pen_btn.setToolTip("开启后可在画面上标注重点（F7 开/关）")
            self.update()

    def update_stats(self, elapsed: float, size_bytes: int) -> None:
        if self._progress is not None:      # 收尾阶段别再被录制统计覆盖
            return
        total = int(elapsed)
        self.time_label.setText(f"{total // 60:02d}:{total % 60:02d}")
        self.size_label.setText(f"{size_bytes / (1024 * 1024):.1f} MB")

    def set_pen_checked(self, checked: bool) -> None:
        self.pen_btn.blockSignals(True)
        self.pen_btn.setChecked(checked)
        self.pen_btn.blockSignals(False)
        self.tools.setVisible(checked)
        self.adjustSize()
        if not self._dragged:
            self._place()

    def reset(self) -> None:
        self._clear_finalizing()
        self.update_stats(0, 0)
        self._dragged = False
        self._tool_buttons["pen"].setChecked(True)
        self.set_pen_checked(False)
        self._place()

    def exclude_self(self) -> None:
        """让抓屏抓不到这颗胶囊（WDA_EXCLUDEFROMCAPTURE）。"""
        exclude_from_capture(int(self.winId()))

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.exclude_self()

    # ---------- 外观与拖动 ----------
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        painter.setPen(QPen(QColor(255, 255, 255, 26), 1))
        painter.setBrush(QColor(28, 28, 32, 240))
        painter.drawRoundedRect(rect, 12, 12)

        if self._progress is not None:
            # 收尾进度：贴着胶囊底边走一条，确定进度按比例铺满，
            # 不确定进度时用一段来回扫的光带，总之别让人以为卡死了
            painter.save()
            path_clip = QPainterPath()
            path_clip.addRoundedRect(rect, 12, 12)
            painter.setClipPath(path_clip)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.ACCENT))
            band_h = 3.0
            top = self.height() - band_h - 1.0
            if self._progress >= 0:
                width = self.width() * (max(1, min(99, self._progress)) / 100.0)
                painter.drawRect(QRectF(0, top, width, band_h))
            else:
                seg = self.width() * 0.28
                x = (self.width() + seg) * self._sweep - seg
                painter.drawRect(QRectF(x, top, seg, band_h))
            painter.restore()
            # 收尾时不画录制红点，换个转圈感的小方块没有意义，直接省掉
            return

        # 录制指示红点
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.REC_RED))
        painter.drawEllipse(QRectF(9, self.height() / 2 - 3, 6, 6))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._dragged = True

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_pos = None

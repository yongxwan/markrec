"""开始录制前的「这一条怎么录」小窗口：录哪儿、片头写什么、录不录声音。

设计纪律沿用 theme / apple-design：一张卡片、一屏一个强调色、按钮高度 40、
正文用 13px，标题用 600 字重。默认值全部来自上次的选择（存在 settings.json 里），
所以老用户点「开始录制」只需要按一下回车。
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from .. import theme
from ..devices import list_microphones
from .widgets import Card, ComboBox, SegmentedControl, ToggleSwitch, hrow, label

SCOPES = [("full", "全屏"), ("region", "选择区域")]
TITLE_SECONDS = [(1.0, "1 秒"), (2.0, "2 秒"), (3.0, "3 秒")]


class RecordSetupDialog(QDialog):
    """返回值：`values()` 里的 dict，供 Toolbar 组装 RecordConfig。"""

    def __init__(self, settings: dict, mode: str = "full", parent=None):
        super().__init__(parent)
        self.settings = dict(settings)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedWidth(460)
        self._drag: QPoint | None = None
        self.mics = list_microphones()
        self._build()
        self.scope.set_value("region" if mode == "region" else "full", emit=False)
        self._center()

    # ------------------------------------------------------------ UI
    def _build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)

        self.root = QFrame()
        self.root.setObjectName("Root")
        outer.addWidget(self.root)

        column = QVBoxLayout(self.root)
        column.setContentsMargins(20, 16, 20, 16)
        column.setSpacing(10)

        column.addLayout(self._header())
        column.addWidget(self._card_scope())
        column.addWidget(self._card_title())
        column.addWidget(self._card_audio())
        column.addWidget(
            label(
                "录制中：F7 画笔、F8 截图、F9 停止。工具条与控制条不会被录进画面。",
                "Hint",
                wrap=True,
            )
        )
        column.addLayout(self._footer())

    def _header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(8)
        dot = QLabel()
        dot.setFixedSize(10, 10)
        dot.setStyleSheet(f"background: {theme.REC_RED}; border-radius: 5px;")
        header.addWidget(dot)
        header.addWidget(label("开始录制", "AppTitle"))
        header.addStretch(1)
        close_btn = QPushButton("✕")
        close_btn.setObjectName("WinBtn")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        header.addWidget(close_btn)
        return header

    def _card_scope(self) -> Card:
        card = Card("录制范围")
        self.scope = SegmentedControl(SCOPES)
        card.body.addWidget(self.scope)
        card.body.addWidget(
            label("选「选择区域」后，按下「开始录制」会先让你在屏幕上拖一个框。", "Hint", wrap=True)
        )
        return card

    def _card_title(self) -> Card:
        card = Card("片头标题（可留空，留空就直接录画面）")
        self.title_edit = QLineEdit(str(self.settings.get("title", "")))
        self.title_edit.setPlaceholderText("主标题，例如：第 3 讲 · 气相色谱日常维护")
        self.subtitle_edit = QLineEdit(str(self.settings.get("subtitle", "")))
        self.subtitle_edit.setPlaceholderText("副标题（可留空）")
        card.body.addWidget(self.title_edit)
        card.body.addWidget(self.subtitle_edit)

        self.title_seconds = SegmentedControl(TITLE_SECONDS)
        seconds = float(self.settings.get("title_seconds", 1.6) or 1.6)
        nearest = min(TITLE_SECONDS, key=lambda opt: abs(opt[0] - seconds))[0]
        self.title_seconds.set_value(nearest, emit=False)
        card.body.addWidget(hrow(label("片头停留", "Value"), "stretch", self.title_seconds))
        return card

    def _card_audio(self) -> Card:
        card = Card("声音")
        self.mic_combo = ComboBox()
        self.mic_combo.addItem("不录麦克风", "")
        current = str(self.settings.get("mic_name", ""))
        for mic in self.mics:
            text = mic["name"] + ("（系统默认）" if mic["default"] else "")
            self.mic_combo.addItem(text, mic["name"])
            if current and mic["name"] == current:
                self.mic_combo.setCurrentIndex(self.mic_combo.count() - 1)
        card.body.addWidget(hrow(label("麦克风", "Value"), "stretch", self.mic_combo))

        self.system_toggle = ToggleSwitch()
        self.system_toggle.setChecked(bool(self.settings.get("system_audio", False)))
        card.body.addWidget(
            hrow(label("同时录电脑播放的声音", "Value"), "stretch", self.system_toggle)
        )
        return card

    def _footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("Secondary")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        start = QPushButton("开始录制")
        start.setObjectName("Primary")
        start.setCursor(Qt.CursorShape.PointingHandCursor)
        start.setDefault(True)
        start.clicked.connect(self.accept)
        footer.addWidget(cancel)
        footer.addWidget(start)
        return footer

    def _center(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.adjustSize()
        self.move(
            geo.x() + (geo.width() - self.width()) // 2,
            geo.y() + (geo.height() - self.height()) // 3,
        )

    # ------------------------------------------------------------ 输出
    def values(self) -> dict:
        return {
            "scope": self.scope.value(),
            "title": self.title_edit.text().strip(),
            "subtitle": self.subtitle_edit.text().strip(),
            "title_seconds": float(self.title_seconds.value()),
            "mic_name": str(self.mic_combo.currentData() or ""),
            "system_audio": self.system_toggle.isChecked(),
        }

    # ------------------------------------------------------------ 外观与拖动
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag = None

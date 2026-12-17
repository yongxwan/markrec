"""设置窗口：录制（帧率 / 声音）、截图（输出方式）、保存位置。

工具条只负责「一键动作」，所有需要选择的项都收在这里，
这样日常使用时工具条保持 FastStone 那种一条窄条，不堆控件。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__, theme
from .config import save_settings
from .devices import list_microphones
from .ffmpeg_utils import find_ffmpeg, open_in_explorer
from .ui.widgets import Card, ComboBox, SegmentedControl, ToggleSwitch, hrow, label

SHOT_ACTIONS = [("editor", "进编辑器"), ("clipboard", "仅剪贴板"), ("file", "直接存文件")]


class SettingsDialog(QDialog):
    applied = Signal()

    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.settings = dict(settings)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedWidth(500)
        self._drag: QPoint | None = None
        self.mics = list_microphones()
        self._out_dir = Path(self.settings.get("output_dir") or Path.home())
        self._build()
        self._load()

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

        header = QHBoxLayout()
        header.setSpacing(8)
        mark = QLabel("M")
        mark.setFixedSize(22, 22)
        mark.setAlignment(Qt.AlignCenter)
        mark.setStyleSheet(
            f"background: {theme.ACCENT}; color: #fff; border-radius: 6px;"
            "font-size: 12px; font-weight: 700;"
        )
        header.addWidget(mark)
        header.addWidget(label("设置", "AppTitle"))
        header.addWidget(label(f"v{__version__}", "AppVersion"))
        header.addStretch(1)
        close_btn = QPushButton("✕")
        close_btn.setObjectName("WinBtn")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        header.addWidget(close_btn)
        column.addLayout(header)

        column.addWidget(self._card_record())
        column.addWidget(self._card_shot())
        column.addWidget(self._card_output())
        column.addWidget(self._footer())

    def _card_record(self) -> Card:
        card = Card("录制")
        self.fps_seg = SegmentedControl([(30, "30 fps"), (60, "60 fps")])
        card.body.addWidget(hrow(label("帧率", "Value"), "stretch", self.fps_seg))

        self.quality_seg = SegmentedControl(
            [("compact", "省空间"), ("balanced", "均衡"), ("high", "高画质")]
        )
        card.body.addWidget(hrow(label("画质 / 体积", "Value"), "stretch", self.quality_seg))
        card.body.addWidget(
            label(
                "省空间：体积约为旧版的 40%（veryfast / crf 26）；"
                "均衡：约 45%（veryfast / crf 23，推荐）；高画质：medium / crf 22，更吃 CPU。"
                "输出统一为 H.264 + AAC 的 MP4，Windows 自带播放器、浏览器、手机都能直接放。",
                "Hint",
                wrap=True,
            )
        )

        self.mic_combo = ComboBox()
        self.mic_combo.addItem("不录麦克风", "")
        for mic in self.mics:
            card_text = mic["name"] + ("（系统默认）" if mic["default"] else "")
            self.mic_combo.addItem(card_text, mic["name"])
        card.body.addWidget(hrow(label("麦克风", "Value"), "stretch", self.mic_combo))

        self.system_toggle = ToggleSwitch()
        card.body.addWidget(
            hrow(label("同时录制电脑播放的声音", "Value"), "stretch", self.system_toggle)
        )
        card.body.addWidget(
            label("系统声音走 WASAPI 环回，录屏讲解时建议戴耳机，避免外放被再次拾取。", "Hint", wrap=True)
        )
        card.body.addWidget(
            label("工具条与控制条已排除在抓屏之外，不会被录进画面。", "Hint", wrap=True)
        )

        self.spot_toggle = ToggleSwitch()
        card.body.addWidget(
            hrow(label("鼠标位置加黄色光晕（跟随光标）", "Value"), "stretch", self.spot_toggle)
        )
        card.body.addWidget(
            label(
                "抓屏本身不含鼠标指针，讲课录像里观众常常找不到光标在哪。"
                "开启后会在成片里给光标位置套一圈半透明黄色光晕，屏幕上的观感不变、只影响录制结果。",
                "Hint",
                wrap=True,
            )
        )

        self.title_toggle = ToggleSwitch()
        self.title_toggle.toggled.connect(self._on_title_toggle)
        card.body.addWidget(
            hrow(label("片头插入标题帧（约 1.6 秒）", "Value"), "stretch", self.title_toggle)
        )
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("主标题，例如：第 3 讲 · 气相色谱日常维护")
        self.subtitle_edit = QLineEdit()
        self.subtitle_edit.setPlaceholderText("副标题（可留空）")
        card.body.addWidget(self.title_edit)
        card.body.addWidget(self.subtitle_edit)

        if not find_ffmpeg():
            card.body.addWidget(
                label("未找到 ffmpeg，录制将不可用：pip install imageio-ffmpeg", "StatusErr", wrap=True)
            )
        return card

    def _card_shot(self) -> Card:
        card = Card("截图")
        self.shot_seg = SegmentedControl(SHOT_ACTIONS)
        card.body.addWidget(hrow(label("截图后", "Value"), "stretch", self.shot_seg))
        card.body.addWidget(
            label("不管选哪种，截图都会先复制到剪贴板——粘到聊天窗口最快。", "Hint", wrap=True)
        )
        self.delay_seg = SegmentedControl([(3, "3 秒"), (5, "5 秒"), (10, "10 秒")])
        card.body.addWidget(hrow(label("延时截图等待", "Value"), "stretch", self.delay_seg))
        return card

    def _card_output(self) -> Card:
        card = Card("保存位置")
        self.dir_label = label(str(self._out_dir), "Value")
        change = QPushButton("更改")
        change.setObjectName("Mini")
        change.setCursor(Qt.PointingHandCursor)
        change.clicked.connect(self._choose_dir)
        open_btn = QPushButton("打开")
        open_btn.setObjectName("Mini")
        open_btn.setCursor(Qt.PointingHandCursor)
        open_btn.clicked.connect(lambda: open_in_explorer(self._out_dir))
        card.body.addWidget(hrow(self.dir_label, "stretch", change, open_btn))
        self.ask_save_toggle = ToggleSwitch()
        card.body.addWidget(
            hrow(label("录完停止时询问保存位置", "Value"), "stretch", self.ask_save_toggle)
        )
        card.body.addWidget(
            label("关掉后，录屏会直接存到上面的目录，文件名带时间戳。", "Hint", wrap=True)
        )
        return card

    def _footer(self) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 4, 0, 0)
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.setObjectName("Secondary")
        cancel.setCursor(Qt.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        save = QPushButton("保存")
        save.setObjectName("Primary")
        save.setCursor(Qt.PointingHandCursor)
        save.clicked.connect(self._apply)
        row.addWidget(cancel)
        row.addWidget(save)
        return box

    # ------------------------------------------------------------ 数据
    def _load(self) -> None:
        settings = self.settings
        self.fps_seg.set_value(int(settings.get("fps", 30)), emit=False)
        self.quality_seg.set_value(settings.get("quality", "balanced"), emit=False)
        self.spot_toggle.setChecked(bool(settings.get("cursor_spotlight", True)))
        index = self.mic_combo.findData(settings.get("mic_name", ""))
        self.mic_combo.setCurrentIndex(index if index >= 0 else 0)
        self.system_toggle.setChecked(bool(settings.get("system_audio", False)))
        self.title_toggle.setChecked(bool(settings.get("title_enabled", True)))
        self._on_title_toggle(self.title_toggle.isChecked())
        self.title_edit.setText(settings.get("title", ""))
        self.subtitle_edit.setText(settings.get("subtitle", ""))
        self.shot_seg.set_value(settings.get("shot_action", "editor"), emit=False)
        self.delay_seg.set_value(int(settings.get("delay_seconds", 3)), emit=False)
        self.dir_label.setText(str(self._out_dir))
        self.ask_save_toggle.setChecked(bool(settings.get("ask_save", True)))

    def _on_title_toggle(self, checked: bool) -> None:
        self.title_edit.setEnabled(checked)
        self.subtitle_edit.setEnabled(checked)

    def _choose_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择保存位置", str(self._out_dir))
        if path:
            self._out_dir = Path(path)
            self.dir_label.setText(path)

    def _apply(self) -> None:
        self.settings.update(
            {
                "fps": int(self.fps_seg.value()),
                "quality": self.quality_seg.value(),
                "cursor_spotlight": self.spot_toggle.isChecked(),
                "mic_name": self.mic_combo.currentData() or "",
                "system_audio": self.system_toggle.isChecked(),
                "title_enabled": self.title_toggle.isChecked(),
                "title": self.title_edit.text(),
                "subtitle": self.subtitle_edit.text(),
                "shot_action": self.shot_seg.value(),
                "delay_seconds": int(self.delay_seg.value()),
                "output_dir": str(self._out_dir),
                "ask_save": self.ask_save_toggle.isChecked(),
            }
        )
        save_settings(self.settings)
        self.applied.emit()
        self.accept()

    # ------------------------------------------------------------ 拖动
    def mousePressEvent(self, event) -> None:  # noqa: ANN001
        if event.button() == Qt.LeftButton and event.position().y() < 56:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event) -> None:  # noqa: ANN001
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001
        self._drag = None

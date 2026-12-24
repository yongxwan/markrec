"""设置窗口：录制（帧率 / 声音）、截图（输出方式）、保存位置。

工具条只负责「一键动作」，所有需要选择的项都收在这里，
这样日常使用时工具条保持 FastStone 那种一条窄条，不堆控件。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QColorDialog,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import __version__, theme
from .config import save_settings
from .devices import list_microphones
from .ffmpeg_utils import find_ffmpeg, open_in_explorer
from .ui.widgets import (
    Card,
    ColorSwatchButton,
    ComboBox,
    SegmentedControl,
    ToggleSwitch,
    hrow,
    label,
)
from .update import RELEASES_PAGE, UpdateError
from .update import check as check_update

SHOT_ACTIONS = [("editor", "进编辑器"), ("clipboard", "仅剪贴板"), ("file", "直接存文件")]

# 查更新是阻塞 IO（最坏要等 8 秒超时），必须放到后台线程。
# 线程不挂父对象：用户点完「检查更新」立刻关掉设置窗口时，让它在后台跑完自己退出，
# 不能因为对话框析构而出现「QThread: Destroyed while thread is still running」。
_RUNNING_WORKERS: set = set()


class _ScrollBody(QWidget):
    """滚动区里的内容容器：最小宽度报 0，让内容按可视宽度排版而不是被最长一行撑宽。"""

    def minimumSizeHint(self):  # noqa: N802 - Qt 命名
        hint = super().minimumSizeHint()
        return QSize(0, hint.height())


class _UpdateWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def run(self) -> None:  # noqa: D102 - 线程体
        try:
            self.done.emit(check_update())
        except UpdateError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001 - 兜底，绝不让线程把异常抛到 Qt 里
            self.failed.emit(f"检查更新失败：{exc}")


class SettingsDialog(QDialog):
    applied = Signal()

    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.settings = dict(settings)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedWidth(500)
        self._drag: QPoint | None = None
        self._worker: QThread | None = None
        self._release_page = RELEASES_PAGE
        self._limit = 900
        self._fitted = False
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

        # 卡片放进滚动区：设置项越来越多，1080p 的 125% 缩放下总高度会超过屏幕，
        # 之前会被窗口底边裁掉、点不到「保存」。这里让内容自己滚，底部按钮固定。
        # 用 _ScrollBody 是因为普通 QWidget 的 minimumSizeHint 会被最长的那行字
        # （保存路径）撑大，滚动区就按这个宽度排版，右边整片控件被裁掉——
        # 让她报告 0 宽度，内容才会老老实实按可视宽度换行/裁切。
        self.body = _ScrollBody()
        cards = QVBoxLayout(self.body)
        cards.setContentsMargins(0, 0, 6, 0)
        cards.setSpacing(10)
        cards.addWidget(self._card_record())
        cards.addWidget(self._card_shot())
        cards.addWidget(self._card_output())
        cards.addWidget(self._card_about())
        cards.addStretch(1)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("SettingsScroll")
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.body)
        column.addWidget(self.scroll, 1)

        column.addWidget(self._footer())
        self._fit_height()

    def _fit_height(self) -> None:
        """先把滚动区的上限放开到内容高度，窗口整体高度再按屏幕封顶。"""
        self._limit = 900
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is not None:
            self._limit = max(460, screen.availableGeometry().height() - 48)
        self.scroll.setMaximumHeight(self.body.sizeHint().height())
        self.setMaximumHeight(self._limit)

    def showEvent(self, event) -> None:  # noqa: ANN001 - Qt 事件
        super().showEvent(event)
        if self._fitted:
            return
        self._fitted = True
        # 此刻布局已经算过一次：窗口高度 - 滚动区高度 = 标题栏 + 底部按钮 + 边距
        chrome = max(0, self.height() - self.scroll.height())
        want = min(self.body.sizeHint().height(), max(120, self._limit - chrome))
        self.scroll.setMinimumHeight(want)
        self.resize(self.width(), min(chrome + want, self._limit))

    def _card_record(self) -> Card:
        card = Card("录制")
        self.fps_seg = SegmentedControl([(30, "30 fps"), (60, "60 fps")])
        card.body.addWidget(hrow(label("帧率", "Value"), "stretch", self.fps_seg))

        self.quality_seg = SegmentedControl(
            [("compact", "省空间"), ("balanced", "均衡"), ("high", "高画质")]
        )
        card.body.addWidget(hrow(label("画质 / 体积", "Value"), "stretch", self.quality_seg))

        self.encoder_seg = SegmentedControl([("auto", "自动"), ("software", "软件编码")])
        card.body.addWidget(hrow(label("编码器", "Value"), "stretch", self.encoder_seg))
        card.body.addWidget(
            label(
                "省空间：体积约为旧版的 40%（veryfast / crf 26）；"
                "均衡：约 45%（veryfast / crf 23，推荐）；高画质：medium / crf 22，更吃 CPU。"
                "输出统一为 H.264 + AAC 的 MP4，Windows 自带播放器、浏览器、手机都能直接放。",
                "Hint",
                wrap=True,
            )
        )
        card.body.addWidget(
            label(
                "编码器「自动」会先试显卡硬件编码（Intel / NVIDIA / AMD），不行再退回软件 x264；"
                "4K 或高帧率录制时硬件编码明显更不容易掉帧。"
                "如果成片出现花屏、颜色发灰，或显卡驱动较老，就切到「软件编码」。",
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
            hrow(label("鼠标位置加颜色光晕（跟随光标）", "Value"), "stretch", self.spot_toggle)
        )
        self.spot_color_btn = ColorSwatchButton(theme.ACCENT)
        self.spot_color_btn.clicked.connect(self._pick_spot_color)
        self.spot_color_label = label(theme.ACCENT.upper(), "Hint")
        card.body.addWidget(
            hrow(
                label("光晕颜色", "Value"),
                "stretch",
                self.spot_color_label,
                self.spot_color_btn,
            )
        )
        card.body.addWidget(
            label(
                "抓屏本身不含鼠标指针，讲课录像里观众常常找不到光标在哪。"
                "开启后会在成片里给光标位置套一圈半透明光晕，默认是软件同款的品牌蓝，"
                "点右侧色块可以换成任意颜色；屏幕上的观感不变、只影响录制结果。",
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

    def _card_about(self) -> Card:
        card = Card("关于与更新")
        self.update_status = label(f"当前版本 v{__version__}", "Hint", wrap=True)
        self.check_btn = QPushButton("检查更新")
        self.check_btn.setObjectName("Mini")
        self.check_btn.setCursor(Qt.PointingHandCursor)
        self.check_btn.clicked.connect(self._check_update)
        self.open_btn = QPushButton("打开发布页")
        self.open_btn.setObjectName("Mini")
        self.open_btn.setCursor(Qt.PointingHandCursor)
        self.open_btn.clicked.connect(self._open_release)
        self.open_btn.hide()
        card.body.addWidget(hrow(self.update_status, "stretch", self.check_btn, self.open_btn))
        card.body.addWidget(
            label(
                "只有点「检查更新」时才访问 GitHub，平时完全不联网；"
                "查到新版本只给链接，不会自动下载或安装。",
                "Hint",
                wrap=True,
            )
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
        self.encoder_seg.set_value(str(settings.get("encoder", "auto")), emit=False)
        self.spot_toggle.setChecked(bool(settings.get("cursor_spotlight", True)))
        spot_color = QColor(str(settings.get("cursor_spotlight_color") or theme.ACCENT))
        if not spot_color.isValid():
            spot_color = QColor(theme.ACCENT)
        self.spot_color_btn.set_color(spot_color)
        self.spot_color_label.setText(spot_color.name().upper())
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

    def _pick_spot_color(self) -> None:
        picked = QColorDialog.getColor(
            self.spot_color_btn.color(), self, "选择光晕颜色"
        )
        if picked.isValid():
            self.spot_color_btn.set_color(picked)
            self.spot_color_label.setText(picked.name().upper())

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
                "encoder": self.encoder_seg.value(),
                "cursor_spotlight": self.spot_toggle.isChecked(),
                "cursor_spotlight_color": self.spot_color_btn.color().name().upper(),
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

    # ------------------------------------------------------------ 检查更新
    def _check_update(self) -> None:
        # 上一轮的线程对象可能已经被 deleteLater 回收，isRunning() 会抛
        # RuntimeError（Internal C++ object already deleted）——这里必须吞掉，
        # 否则第二次点「检查更新」就静悄悄什么都不发生（0.3.17/0.3.18 的毛病）。
        running = False
        if self._worker is not None:
            try:
                running = self._worker.isRunning()
            except RuntimeError:
                self._worker = None
        if running:
            return
        self.check_btn.setEnabled(False)
        self.check_btn.setText("检查中…")
        self._set_status("正在查询 GitHub Releases…", None)
        self.open_btn.hide()
        worker = _UpdateWorker()
        _RUNNING_WORKERS.add(worker)
        worker.done.connect(self._on_update_done)
        worker.failed.connect(self._on_update_failed)
        worker.done.connect(lambda *_: _RUNNING_WORKERS.discard(worker))
        worker.failed.connect(lambda *_: _RUNNING_WORKERS.discard(worker))
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        worker.start()

    def _on_worker_finished(self) -> None:
        worker = self.sender()
        if worker is self._worker:
            self._worker = None
        if worker is not None:
            worker.deleteLater()

    def _set_status(self, text: str, tone: str | None) -> None:
        """tone: None 正常灰、ok 绿、err 红。"""
        colors = {"ok": theme.OK_GREEN, "err": theme.DANGER}
        color = colors.get(tone or "")
        self.update_status.setStyleSheet(f"color: {color};" if color else "")
        self.update_status.setText(text)

    def _reset_check_btn(self) -> None:
        self.check_btn.setEnabled(True)
        self.check_btn.setText("检查更新")

    def _on_update_done(self, info: dict) -> None:
        self._reset_check_btn()
        page = str(info.get("page") or "")
        if page:
            self._release_page = page
        if info.get("newer"):
            names = "、".join(a["name"] for a in info.get("assets") or [] if a.get("name"))
            self._set_status(f"有新版本 v{info.get('latest')}", "ok")
            self.update_status.setToolTip(
                f"当前 v{__version__}，最新 v{info.get('latest')}" + (f"\n发布包：{names}" if names else "")
            )
            self.open_btn.show()
        else:
            self._set_status(f"已是最新版本 v{__version__}", "ok")
            self.update_status.setToolTip("")

    def _on_update_failed(self, message: str) -> None:
        self._reset_check_btn()
        self._set_status(message, "err")
        self.update_status.setToolTip("也可以点右侧「打开发布页」手动查看有没有新版。")
        # 查不动也留一条手动路径：GitHub 打不开时至少用户知道去哪看
        self.open_btn.show()

    def _open_release(self) -> None:
        QDesktopServices.openUrl(QUrl(self._release_page or RELEASES_PAGE))

    # ------------------------------------------------------------ 拖动
    def mousePressEvent(self, event) -> None:  # noqa: ANN001
        if event.button() == Qt.LeftButton and event.position().y() < 56:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event) -> None:  # noqa: ANN001
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001
        self._drag = None

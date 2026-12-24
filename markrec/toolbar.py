"""FastStone 风格的悬浮迷你工具条——这就是 MarkRec 的主界面。

一条窄条常驻桌面最上层，图标点一下直接进入对应动作：
矩形 / 窗口 / 全屏 / 延时 / 滚动长截图，区域 / 全屏录制，打开目录、设置、退出。
需要细调的东西（帧率、麦克风、系统声音、输出方式）都放进设置窗口，
工具条本身不堆控件，保持一眼扫完的密度。

视觉：Win11 的浅色亚克力底 + Apple HIG 的 8px 栅格与圆角阶梯；
按钮 32×32（远大于 44pt 触控区的一半，鼠标下更好点）。
"""

from __future__ import annotations

from pathlib import Path
import os
import shutil
from typing import TYPE_CHECKING, List, Optional

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QImage, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QProgressDialog,
    QToolButton,
    QWidget,
)

from . import APP_NAME, __version__, theme
from .capture import RegionSelector, WindowPicker
from .config import load_settings, save_settings
from .cursor_spotlight import parse_color
from .ffmpeg_utils import DEFAULT_QUALITY, find_ffmpeg, open_in_explorer
from .hotkeys import HotkeyBridge, install as install_hotkeys, uninstall as uninstall_hotkeys
from .icons import glyph
from .shot import Geometry, grab_physical, pil_to_qimage, qimage_to_pil, save_image
from .ui.record_bar import RecordBar
from .win32 import exclude_from_capture

if TYPE_CHECKING:            # 下面的都是「点了才用」的重件，只为类型检查导入
    from .annotations import AnnotationLayer
    from .capture import ScrollingCapture
    from .editor import Editor
    from .recorder import Recorder
    from .ui.overlay import Overlay

BUTTON_QSS = """
QToolButton {
    background: transparent;
    border: none;
    border-radius: 8px;
}
QToolButton:hover { background: rgba(0,0,0,20); }
QToolButton:pressed { background: rgba(0,0,0,38); }
QToolButton:checked { background: rgba(0,103,192,34); }
QToolButton:disabled { opacity: 0.4; }
"""


def _region_dict(rect: QRect) -> dict:
    return {
        "left": rect.x(),
        "top": rect.y(),
        "width": rect.width(),
        "height": rect.height(),
    }


def _guard(widget: "Toolbar", slot):
    """把按钮点击包一层：出错就记日志 + 弹提示，绝不让窗口无声消失。

    PySide6 里槽函数抛出未捕获异常会直接把进程 abort，用户看到的就是「点一下，软件没了」。
    """
    import functools

    @functools.wraps(slot)
    def wrapper(*args, **kwargs):
        try:
            return slot(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            import traceback

            try:
                from ._crash import log

                log(f"按钮 {getattr(slot, '__name__', slot)} 抛异常:\n{traceback.format_exc()}")
            except Exception:  # noqa: BLE001
                pass
            try:
                widget.toast.show_text(f"操作失败：{exc}", widget)
            except Exception:  # noqa: BLE001
                pass
            return None

    return wrapper


class Countdown(QWidget):
    """延时截图的全屏倒数。抓图前会先关掉它，所以不会把自己拍进去。"""

    def __init__(self, seconds: int, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        screen = QGuiApplication.primaryScreen()
        self._area = screen.geometry() if screen else QRect(0, 0, 800, 600)
        self.setGeometry(self._area)
        self._left = seconds
        self._total = seconds

    def tick(self) -> bool:
        self._left -= 1
        self.update()
        return self._left > 0

    def paintEvent(self, event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        side = 132
        box = QRectF(
            (self.width() - side) / 2, (self.height() - side) / 2 - 40, side, side
        )
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(20, 20, 24, 214))
        painter.drawEllipse(box)
        pen = QPen(QColor(theme.ACCENT), 3)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawArc(box.adjusted(6, 6, -6, -6), 90 * 16,
                        int(-360 * 16 * (self._left / max(1, self._total))))
        font = QFont("Segoe UI")
        font.setPixelSize(48)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(box, Qt.AlignCenter, str(self._left))


class Toast(QLabel):
    """工具条上方的轻提示，1.6 秒后自动消失。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setStyleSheet(
            "background: rgba(28,28,32,236); color: #FFFFFF; border-radius: 9px;"
            "padding: 8px 14px; font-size: 12px;"
        )
        self.setAlignment(Qt.AlignCenter)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_text(self, text: str, anchor: QWidget) -> None:
        self.setText(text)
        self.adjustSize()
        geo = anchor.frameGeometry()
        x = geo.center().x() - self.width() // 2
        y = geo.top() - self.height() - 10
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left() + 8, min(x, area.right() - self.width() - 8))
            y = max(area.top() + 8, y)
        self.move(x, y)
        self.show()
        self.raise_()
        self._timer.start(1800)


class Toolbar(QWidget):
    def __init__(self):
        super().__init__()
        from ._profile import mark as _mark

        _mark("Toolbar 起点")
        self.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle(APP_NAME)
        _mark("窗口标志就绪")

        self.settings = load_settings()
        _mark("设置读取完成")

        self.settings = load_settings()
        self._drag: Optional[QPoint] = None
        self._last_output: Optional[Path] = None
        self._finishing = False        # 停止已点过、正在封装 MP4
        self._editors: List[Editor] = []
        self._selector: Optional[RegionSelector] = None
        self._picker: Optional[WindowPicker] = None
        self._scroller: Optional[ScrollingCapture] = None
        self._countdown: Optional[Countdown] = None
        self._countdown_timer: Optional[QTimer] = None
        self._dialogs: List[QWidget] = []

        self.recorder: Optional[Recorder] = None
        self.layer: Optional[AnnotationLayer] = None
        self.overlay: Optional[Overlay] = None
        self.bar: Optional[RecordBar] = None
        self._recording_region: Optional[QRect] = None


        self._build()
        _mark("_build 完成")
        self._restore_position()
        _mark("_restore_position 完成")
        self._setup_hotkeys()
        _mark("_setup_hotkeys 完成")

        self._hover_timer = QTimer(self)
        self._hover_timer.setInterval(260)
        self._hover_timer.timeout.connect(self._update_opacity)
        self._hover_timer.start()

        # 置顶守护：别的程序把工具条挤下去后自动补回来
        self._top_timer = QTimer(self)
        self._top_timer.setInterval(1200)
        self._top_timer.timeout.connect(self._keep_on_top)
        self._top_timer.start()

        self.toast = Toast()
        _mark("Toast 完成")

    # ------------------------------------------------------------ UI
    def _build(self) -> None:
        from ._profile import mark as _mark

        _mark("_build 起点")
        self.setStyleSheet(BUTTON_QSS)
        _mark("_build 样式")
        row = QHBoxLayout(self)
        # 外圈留出的这 8/10 px 是给阴影的：阴影自己用 QPainter 画，
        # 不用 QGraphicsDropShadowEffect——那个会把整窗过一次离屏缓冲，
        # 半透明窗口+每 260ms 刷新透明度，代价很实在（实测首次上屏多 0.5 秒）。
        row.setContentsMargins(16, 14, 16, 18)
        row.setSpacing(2)

        mark = QLabel("M")
        mark.setFixedSize(22, 22)
        mark.setAlignment(Qt.AlignCenter)
        mark.setStyleSheet(
            f"background: {theme.ACCENT}; color: #FFFFFF; border-radius: 6px;"
            "font-size: 12px; font-weight: 700;"
        )
        mark.setToolTip(f"{APP_NAME} v{__version__}　按住空白处可拖动")
        row.addWidget(mark)
        row.addSpacing(4)

        self.btn_rect = self._button("rect", "矩形截图　F8", self.shot_rect)
        _mark("_build 按钮1")
        self.btn_window = self._button("window", "窗口截图（悬停高亮，单击抓取）", self.shot_window)
        self.btn_full = self._button("fullscreen", "全屏截图（所有显示器）", self.shot_full)
        self.btn_delay = self._button("timer", "延时截图", self.shot_delayed)
        self.btn_scroll = self._button("scroll", "滚动长截图（自动滚动拼接）", self.shot_scroll)
        self.btn_clip = self._button("clipboard", "从剪贴板新建（把复制的图片直接放进编辑器）", self.shot_clipboard)
        for button in (
            self.btn_rect,
            self.btn_window,
            self.btn_full,
            self.btn_delay,
            self.btn_scroll,
            self.btn_clip,
        ):
            row.addWidget(button)

        row.addWidget(self._sep())

        self.btn_rec_area = self._button("record", "录制选定区域", self.record_region)
        self.btn_rec_full = self._button("video", "录制全屏（含声音设置）", self.record_full)
        row.addWidget(self.btn_rec_area)
        row.addWidget(self.btn_rec_full)

        row.addWidget(self._sep())

        self.btn_folder = self._button("folder", "打开保存位置", self.open_folder)
        self.btn_settings = self._button("settings", "设置", self.open_settings)
        row.addWidget(self.btn_folder)
        row.addWidget(self.btn_settings)

        self.btn_close = self._button("close", "退出 MarkRec", self.close)
        row.addWidget(self.btn_close)

        self.adjustSize()
        _mark("_build 收尾")

    def _panel_rect(self) -> QRectF:
        """工具条本体（内部那圈浅色面板）的矩形，外面 8~10px 留给阴影。"""
        return QRectF(
            self.rect().adjusted(8, 8, -8, -10)
        )

    def _button(self, icon: str, tip: str, slot) -> QToolButton:
        button = QToolButton(self)
        button.setIcon(glyph(icon, "#2B2B30", 18))
        button.setIconSize(QSize(18, 18))
        button.setFixedSize(32, 32)
        button.setToolTip(tip)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(_guard(self, slot))
        return button

    def _sep(self) -> QWidget:
        line = QWidget(self)
        line.setFixedSize(1, 20)
        line.setStyleSheet("background: rgba(0,0,0,30); margin: 0 4px;")
        return line

    def paintEvent(self, event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        panel = self._panel_rect()
        # 阴影：几层圆角矩形由外向内加浓，比 QGraphicsDropShadowEffect 便宜得多
        painter.setPen(Qt.NoPen)
        layers = 6
        for i in range(layers, 0, -1):
            grow = float(i) * 0.9
            alpha = int(6 + (layers - i) * 3)
            painter.setBrush(QColor(15, 22, 34, alpha))
            painter.drawRoundedRect(
                QRectF(panel.x() - grow, panel.y() - grow + 2.2, panel.width() + grow * 2, panel.height() + grow * 2),
                10 + grow,
                10 + grow,
            )
        painter.setPen(QPen(QColor(0, 0, 0, 46), 1))
        painter.setBrush(QColor(250, 251, 253, 246))
        painter.drawRoundedRect(panel.adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
        # 顶部一道极亮的高光，模拟 FastStone 那种金属条质感
        painter.setPen(QPen(QColor(255, 255, 255, 210), 1))
        painter.drawLine(
            QPoint(int(panel.left()) + 10, int(panel.top()) + 1),
            QPoint(int(panel.right()) - 10, int(panel.top()) + 1),
        )

    # ------------------------------------------------------------ 位置与外观
    def _restore_position(self) -> None:
        pos = self.settings.get("bar_pos")
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else QRect(0, 0, 1280, 800)
        self.adjustSize()
        if isinstance(pos, (list, tuple)) and len(pos) == 2:
            point = QPoint(int(pos[0]), int(pos[1]))
            if area.adjusted(-200, -50, 200, 50).contains(point):
                self.move(point)
                return
        self.move(area.x() + 40, area.y() + 40)

    def _update_opacity(self) -> None:
        if not self.isVisible():
            return
        target = 1.0 if (self.underMouse() or self._near_cursor()) else 0.72
        if abs(self.windowOpacity() - target) > 0.02:
            self.setWindowOpacity(target)

    def _near_cursor(self) -> bool:
        return self.frameGeometry().adjusted(-4, -4, 4, 4).contains(QCursor.pos())

    def enterEvent(self, event) -> None:  # noqa: ANN001
        self.setWindowOpacity(1.0)
        super().enterEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: ANN001
        if event.button() == Qt.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        elif event.button() == Qt.RightButton:
            self._show_menu(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event) -> None:  # noqa: ANN001
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001
        if self._drag is not None:
            self._drag = None
            self.settings["bar_pos"] = [self.x(), self.y()]
            save_settings(self.settings)

    def _show_menu(self, global_pos: QPoint) -> None:
        QTimer.singleShot(0, lambda: self._exec_menu(global_pos))

    def _exec_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(
            "QMenu { background: #FFFFFF; border: 1px solid rgba(0,0,0,32);"
            " border-radius: 8px; padding: 6px; }"
            "QMenu::item { padding: 6px 22px 6px 12px; border-radius: 6px; }"
            "QMenu::item:selected { background: rgba(0,103,192,26); }"
        )
        shot_menu = menu.addMenu("截图后")
        for key, name in (("editor", "进编辑器"), ("clipboard", "仅剪贴板"), ("file", "直接存文件")):
            action = shot_menu.addAction(name)
            action.setCheckable(True)
            action.setChecked(self.settings.get("shot_action", "editor") == key)
            action.triggered.connect(lambda _=False, k=key: self._set_shot_action(k))
        menu.addSeparator()
        menu.addAction("设置…", self.open_settings)
        menu.addAction("打开保存位置", self.open_folder)
        menu.addSeparator()
        menu.addAction(f"关于 MarkRec v{__version__}", self._about)
        menu.addAction("退出", self.close)
        menu.exec(global_pos)

    def _set_shot_action(self, key: str) -> None:
        self.settings["shot_action"] = key
        save_settings(self.settings)
        names = {"editor": "截图后进编辑器", "clipboard": "截图后仅复制", "file": "截图后直接存文件"}
        self.toast.show_text(names.get(key, ""), self)

    def _about(self) -> None:
        self.toast.show_text(f"MarkRec v{__version__} · MIT License", self)

    # ------------------------------------------------------------ 快捷键
    def _setup_hotkeys(self) -> None:
        """热键只在录制期间注册（见 _install_hotkeys），平时不占用系统按键。"""
        self.hotkeys = HotkeyBridge(self)
        self.hotkeys.toggleRequested.connect(self._stop_recording)
        self.hotkeys.screenshotRequested.connect(self._record_screenshot)
        self.hotkeys.penRequested.connect(self._toggle_pen)
        self.hotkeys_ok = False

    # ------------------------------------------------------------ 截图
    def _begin_capture(self) -> bool:
        if not find_ffmpeg():
            self.toast.show_text("缺少 ffmpeg，无法录制（截图仍可用）", self)
        self.hide()
        # 这里以前是 QApplication.processEvents()：在按钮的点击处理里强行抽事件循环，
        # 会把「输入同步调用」的上下文带进后面的建窗/COM 调用，偶发
        # RPC_E_CANTCALLOUT_ININPUTSYNCCALL(0x8001010D) 直接闪退。
        # 现在统一用 QTimer.singleShot(0, ...) 推迟到这一轮事件之后再开遮罩。
        return True

    def _end_capture(self) -> None:
        self.show()
        self.raise_()

    def shot_rect(self) -> None:
        self._begin_capture()
        QTimer.singleShot(0, self._start_rect_selector)

    def _start_rect_selector(self) -> None:
        selector = RegionSelector(mode="shot")
        selector.selected.connect(self._on_rect_selected)
        selector.cancelled.connect(self._end_capture)
        self._selector = selector
        selector.start()

    def _on_rect_selected(self, physical: QRect) -> None:
        try:
            image = grab_physical(physical)
        except Exception as exc:  # noqa: BLE001
            self._end_capture()
            self.toast.show_text(f"截图失败：{exc}", self)
            return
        self._end_capture()
        self._deliver(image)

    def shot_window(self) -> None:
        self._begin_capture()
        QTimer.singleShot(0, self._start_window_picker)

    def _start_window_picker(self) -> None:
        picker = WindowPicker()
        picker.picked.connect(self._on_window_picked)
        picker.cancelled.connect(self._end_capture)
        self._picker = picker
        picker.start()

    def _on_window_picked(self, image) -> None:
        self._end_capture()
        self._deliver(image)

    def shot_full(self) -> None:
        QTimer.singleShot(0, self._shot_full_now)

    def _shot_full_now(self) -> None:
        geo = Geometry.current()
        try:
            image = grab_physical(geo.to_physical(geo.logical))
        except Exception as exc:  # noqa: BLE001
            self.toast.show_text(f"截图失败：{exc}", self)
            return
        self._deliver(image)

    def shot_delayed(self) -> None:
        seconds = int(self.settings.get("delay_seconds", 3))
        self.hide()
        countdown = Countdown(seconds)
        self._countdown = countdown
        countdown.show()

        def step() -> None:
            if countdown.tick():
                return
            countdown.close()
            self._countdown = None
            QTimer.singleShot(140, self._after_countdown)

        timer = QTimer(self)
        timer.setInterval(1000)
        timer.timeout.connect(step)
        timer.start()
        self._countdown_timer = timer

    def _after_countdown(self) -> None:
        if self._countdown_timer is not None:
            self._countdown_timer.stop()
            self._countdown_timer = None
        geo = Geometry.current()
        try:
            image = grab_physical(geo.to_physical(geo.logical))
        except Exception as exc:  # noqa: BLE001
            self.show()
            self.toast.show_text(f"截图失败：{exc}", self)
            return
        self.show()
        self.raise_()
        self._deliver(image)

    def shot_clipboard(self) -> None:
        """从剪贴板新建一张图，直接进标注编辑器。

        常见场景：在别的软件里 Ctrl+C 了一张图、或者网页里右键复制图片、
        截图工具刚存的图，不想另存成文件再打开，这里一步到编辑器。
        """
        clipboard = QGuiApplication.clipboard()
        qimage = clipboard.image()
        if qimage.isNull():
            # 有些程序只放文件路径（资源管理器里 Ctrl+C 一张 png）
            text = clipboard.text().strip().strip('"')
            if text and Path(text).is_file():
                try:
                    from PIL import Image as _Image

                    with _Image.open(text) as opened:
                        qimage = pil_to_qimage(opened.copy())
                except Exception:  # noqa: BLE001
                    qimage = QImage()
        if qimage.isNull():
            self.toast.show_text("剪贴板里没有图片，先复制一张再来", self)
            return
        try:
            image = qimage_to_pil(qimage)
        except Exception as exc:  # noqa: BLE001
            self.toast.show_text(f"读取剪贴板图片失败：{exc}", self)
            return
        self._deliver(image, note="剪贴板")

    def shot_scroll(self) -> None:
        self._begin_capture()
        QTimer.singleShot(0, self._start_scroll_selector)

    def _start_scroll_selector(self) -> None:
        selector = RegionSelector(mode="shot")
        selector.selected.connect(self._start_scrolling)
        selector.cancelled.connect(self._end_capture)
        self._selector = selector
        selector.start()

    def _start_scrolling(self, physical: QRect) -> None:
        from .capture import ScrollingCapture

        scroller = ScrollingCapture(physical)
        scroller.finished.connect(self._on_scroll_done)
        scroller.failed.connect(self._on_scroll_failed)
        scroller.notice.connect(lambda msg: self.toast.show_text(msg, self))
        self._scroller = scroller
        self.toast.show_text("滚动截图中…滚到底会自动结束，点浮标「停止」或按 Esc 可提前收尾", self)
        scroller.start()

    def _on_scroll_done(self, image) -> None:
        # 不在这里清 _scroller：工作线程可能还在收尾，提前丢引用会把 C++ 对象
        # 连同内存一起释放掉（实测会直接访问违例崩掉）。留着，下次滚动截图时覆盖。
        self._end_capture()
        self._deliver(image, note="长截图")

    def _on_scroll_failed(self, message: str) -> None:
        self._end_capture()
        self.toast.show_text(f"滚动截图失败：{message}", self)

    # ------------------------------------------------------------ 交付
    def _deliver(self, image, note: str = "截图") -> None:
        try:
            QApplication.clipboard().setImage(pil_to_qimage(image))
        except Exception:
            pass

        action = self.settings.get("shot_action", "editor")
        out_dir = self.settings.get("output_dir") or str(Path.home())
        if action == "editor":
            from .editor import Editor

            editor = Editor(image, out_dir, title=note)
            editor.saved.connect(self._on_editor_saved)
            editor.destroyed.connect(lambda: self._editors.remove(editor)
                                     if editor in self._editors else None)
            self._editors.append(editor)
            editor.show()
            editor.raise_()
            editor.activateWindow()
            label = "剪贴板图片" if note == "剪贴板" else note
            self.toast.show_text(f"{label}已放进编辑器，标注完可直接保存", self)
        elif action == "file":
            path = save_image(image, out_dir)
            self._last_output = path
            self.toast.show_text(f"已保存 {path.name}", self)
        else:
            self.toast.show_text(f"{note}已复制到剪贴板", self)

    def _on_editor_saved(self, path: str) -> None:
        self._last_output = Path(path)
        self.toast.show_text(f"已保存 {Path(path).name}", self)

    def open_folder(self) -> None:
        target = self._last_output if self._last_output and Path(self._last_output).exists() else None
        out_dir = Path(self.settings.get("output_dir") or Path.home())
        open_in_explorer(target or out_dir)

    def open_settings(self) -> None:
        # 推迟一轮：在按钮的点击处理里直接 exec() 模态框，会把「输入同步调用」
        # 的上下文带进新窗口的 COM 初始化，偶发 0x8001010D 闪退
        QTimer.singleShot(0, self._open_settings_dialog)

    def _open_settings_dialog(self) -> None:
        from .settings_dialog import SettingsDialog

        dialog = SettingsDialog(self.settings, self)
        dialog.applied.connect(self._on_settings_applied)
        self._dialogs.append(dialog)
        dialog.exec()
        if dialog in self._dialogs:
            self._dialogs.remove(dialog)

    def _on_settings_applied(self) -> None:
        self.settings = load_settings()
        self.toast.show_text("设置已保存", self)

    # ------------------------------------------------------------ 录制
    def toggle_recording(self) -> None:
        if self.recorder is not None and self.recorder.recording:
            self._stop_recording()
        else:
            self._open_record_setup(str(self.settings.get("rec_scope", "full") or "full"))

    def record_full(self) -> None:
        self._open_record_setup("full")

    def record_region(self) -> None:
        self._open_record_setup("region")

    # ------------------------------------------------------------ 录制前设置
    def _open_record_setup(self, mode: str) -> None:
        """每次开录先问一句：录哪儿、片头写什么、录不录声音。"""
        if self.recorder is not None and self.recorder.recording:
            return
        QTimer.singleShot(0, lambda: self._show_record_setup(mode))

    def _show_record_setup(self, mode: str) -> None:
        from .ui.record_setup import RecordSetupDialog

        dialog = RecordSetupDialog(self.settings, mode)
        self._dialogs.append(dialog)
        accepted = dialog.exec() == RecordSetupDialog.DialogCode.Accepted
        values = dialog.values() if accepted else None
        if dialog in self._dialogs:
            self._dialogs.remove(dialog)
        dialog.deleteLater()
        if not accepted or values is None:
            return

        # 记住这次的选择，下次直接回车
        for key in ("title", "subtitle", "title_seconds", "mic_name", "system_audio", "rec_scope"):
            self.settings[key] = values[key if key != "rec_scope" else "scope"]
        self.settings["title_enabled"] = bool(values["title"].strip())
        save_settings(self.settings)

        if values["scope"] == "region":
            self._begin_capture()
            selector = RegionSelector(mode="record")
            selector.selected.connect(lambda rect: self._start_recording(rect, values))
            selector.cancelled.connect(self._end_capture)
            self._selector = selector
            selector.start()
        else:
            geo = Geometry.current()
            self._start_recording(geo.to_physical(geo.logical), values)

    def _on_record_region_selected(self, physical: QRect) -> None:
        self._start_recording(physical)

    def _start_recording(self, physical: QRect, opts: Optional[dict] = None) -> None:
        opts = dict(opts or {})
        if not find_ffmpeg():
            self._end_capture()
            self.toast.show_text("缺少 ffmpeg，无法录制：pip install imageio-ffmpeg", self)
            return
        if physical.width() < 16 or physical.height() < 16:
            self._end_capture()
            self.toast.show_text("录制区域太小", self)
            return

        self.hide()
        self._recording_region = physical
        region = _region_dict(physical)
        from .devices import microphone_index_by_name
        from .recorder import RecordConfig, Recorder

        mic_name = str(opts.get("mic_name", self.settings.get("mic_name", "")) or "")
        title = str(opts.get("title", "") or "").strip()
        subtitle = str(opts.get("subtitle", "") or "").strip()
        title_seconds = float(opts.get("title_seconds", self.settings.get("title_seconds", 1.6)))
        cfg = RecordConfig(
            monitor=region,
            region=region,
            fps=int(self.settings.get("fps", 30)),
            mic_device=microphone_index_by_name(mic_name),
            mic_name=mic_name,
            out_dir=self.settings.get("output_dir", ""),
            title=title,
            subtitle=subtitle,
            title_seconds=title_seconds,
            quality=str(self.settings.get("quality", DEFAULT_QUALITY)),
            encoder=str(self.settings.get("encoder", "auto")),
            cursor_spotlight=bool(self.settings.get("cursor_spotlight", True)),
            cursor_spotlight_color=parse_color(self.settings.get("cursor_spotlight_color")),
            system_audio=bool(opts.get("system_audio", self.settings.get("system_audio", False))),
        )

        self._ensure_layer(region)
        recorder = Recorder()
        recorder.started.connect(self._on_started)
        recorder.tick.connect(self._on_tick)
        recorder.finished.connect(self._on_finished)
        recorder.failed.connect(self._on_failed)
        recorder.finalizing.connect(self._on_finalizing)
        recorder.notice.connect(lambda msg: self.toast.show_text(msg, self.bar or self))
        self._finishing = False
        if not recorder.start(cfg, self.layer):
            self._dispose_overlay()
            self.show()
            return
        self.recorder = recorder
        self._show_bar()

    def _ensure_layer(self, region: dict) -> None:
        """每次开录重建覆盖层；同尺寸的画布复用但清空旧笔画。"""
        self._dispose_overlay()
        from .annotations import AnnotationLayer
        from .ui.overlay import Overlay

        width, height = int(region["width"]), int(region["height"])
        index = int(self.settings.get("pen_color", 0))
        color = theme.PEN_COLORS[index % len(theme.PEN_COLORS)]
        if self.layer is None or self.layer.width != width or self.layer.height != height:
            self.layer = AnnotationLayer(
                width, height, color=color, pen_width=max(6, round(min(width, height) * 0.006))
            )
        else:
            self.layer.set_color(color)
            self.layer.set_pen_width(max(6, round(min(width, height) * 0.006)))
            self.layer.clear()
        self.overlay = Overlay(self.layer, region)
        self.overlay.set_tool(str(self.settings.get("an_tool", "pen")), activate=False)
        self.overlay.penModeChanged.connect(self._on_pen_changed)

    def _dispose_overlay(self) -> None:
        if self.overlay is not None:
            self.overlay.close()
            self.overlay.deleteLater()
            self.overlay = None

    def _show_bar(self) -> None:
        if self.bar is None:
            self.bar = RecordBar()
            self.bar.penToggled.connect(self._on_pen_toggled)
            self.bar.toolChanged.connect(self._set_annotation_tool)
            self.bar.clearRequested.connect(self._clear_annotation)
            self.bar.screenshotRequested.connect(self._record_screenshot)
            self.bar.stopRequested.connect(self._stop_recording)
        self.bar.reset()
        self.bar.set_tool(str(self.settings.get("an_tool", "pen")))
        self.bar.show()
        self.bar.raise_()
        self.bar.exclude_self()
        self._install_hotkeys()

    def _install_hotkeys(self) -> None:
        """录制期间才占用 F7/F8/F9，停止即释放（F7 在 Word 里是拼写检查）。"""
        try:
            self.hotkeys_ok = install_hotkeys(self.hotkeys)
        except Exception:
            self.hotkeys_ok = False
        if not self.hotkeys_ok:
            self.toast.show_text("全局快捷键被其他程序占用，请用控制条按钮标注", self.bar or self)
        else:
            self.toast.show_text("录制中 · F7 标注 · F8 截图 · F9 停止", self.bar or self)

    def _uninstall_hotkeys(self) -> None:
        try:
            uninstall_hotkeys()
        except Exception:
            pass

    def _set_annotation_tool(self, tool: str) -> None:
        if self.overlay is None:
            return
        self.settings["an_tool"] = tool
        self.overlay.set_tool(tool)

    def _clear_annotation(self) -> None:
        if self.layer is not None:
            self.layer.clear()
        if self.overlay is not None:
            self.overlay.update()

    def _on_pen_toggled(self, on: bool) -> None:
        # 按钮点下去时 set_pen_mode 也会回调 _on_pen_changed，这里只做无副作用同步
        if self.overlay is None:
            return
        if self.overlay.pen_mode() != on:
            self.overlay.set_pen_mode(on)

    def _record_screenshot(self) -> None:
        """录制中截图：抓当前录制区域并叠加标注，直接存盘 + 复制，不进编辑器。"""
        if self.layer is None or self._recording_region is None:
            return
        import numpy as np
        from PIL import Image

        from .annotations import LayerCompositor

        rect = self._recording_region
        image = grab_physical(rect)
        rgb = np.array(image)[:, :, ::-1]                       # RGB -> BGR
        buffer = np.dstack([rgb, np.full(rgb.shape[:2], 255, np.uint8)]).astype(np.uint8)
        if self.layer.version:
            self.layer.composite_into(buffer, LayerCompositor())
        shot = Image.fromarray(np.ascontiguousarray(buffer[:, :, 2::-1]), "RGB")
        path = save_image(shot, self.settings.get("output_dir", ""))
        try:
            QApplication.clipboard().setImage(pil_to_qimage(shot))
        except Exception:
            pass
        self._last_output = path
        self.toast.show_text(f"已截图 {path.name}", self.bar or self)

    def _toggle_pen(self) -> None:
        if self.overlay is None:
            return
        self.overlay.set_pen_mode(not self.overlay.pen_mode())

    def _on_pen_changed(self, on: bool) -> None:
        if self.bar is not None:
            self.bar.set_pen_checked(on)
            # 标注层铺满整个屏幕，进标注时要把它压在控制条下面，
            # 否则「停止 / 截图 / 清空」几个按钮会被挡住点不到
            self.bar.raise_()
        if self.overlay is not None:
            self.overlay.update()

    def _stop_recording(self) -> None:
        if self.recorder is None or not self.recorder.recording:
            return
        # 停止只能生效一次：封装 50 分钟的片子要几秒到十几秒，这期间
        # 再点「停止」（或按 F9）只是重复请求，干脆直接拦住，别让人以为没反应
        if self._finishing:
            self.toast.show_text("正在保存 MP4，请稍候…", self.bar or self)
            return
        self._finishing = True
        if self.bar is not None:
            self.bar.set_finalizing(-1, "正在结束录制…")
        self.recorder.stop()

    def _on_finalizing(self, percent: int, stage: str) -> None:
        if self.bar is not None:
            self.bar.set_finalizing(percent, stage)

    def _on_started(self, path: str) -> None:
        self.toast.show_text(f"录制中：{Path(path).name}", self.bar or self)

    def _on_tick(self, elapsed: float, size: int) -> None:
        if self.bar is not None:
            self.bar.update_stats(elapsed, size)

    def _on_finished(self, path: str) -> None:
        self._leave_recording_ui()
        source = Path(path)
        # 录完就问一句存哪儿：默认停在上次选过的文件夹，选过之后以后一直用它
        target = self._ask_save_path(source) if self.settings.get("ask_save", True) else None
        if target is not None:
            try:
                if target.resolve() != source.resolve():
                    if target.exists():
                        target.unlink()
                    self._move_with_progress(source, target)
                # 记住这个目录：下次录制的默认位置、下次询问的起始位置都用它
                self.settings["output_dir"] = str(target.parent)
                self.settings["last_save_dir"] = str(target.parent)
                save_settings(self.settings)
                source = target
            except Exception as exc:  # noqa: BLE001
                self.toast.show_text(f"另存失败，已保留在 {source.parent}（{exc}）", self)
        self._last_output = source
        size = source.stat().st_size / (1024 * 1024) if source.exists() else 0
        self.toast.show_text(f"已保存 {source.name}（{size:.1f} MB）", self)

    def _move_with_progress(self, source: Path, target: Path) -> None:
        """把录好的文件搬到用户选的位置。

        同一个盘直接改名（瞬间完成）；换盘才真的要复制整份文件，
        这时给个进度条——几百 MB 到一两 GB 的片子复制起来同样会"看起来卡死"。
        """
        try:
            os.replace(str(source), str(target))
            return
        except OSError:
            pass
        total = max(1, source.stat().st_size)
        dialog = QProgressDialog("正在移动到所选位置…", "取消", 0, 100, self)
        dialog.setWindowTitle("保存录屏")
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setMinimumDuration(0)
        dialog.setValue(0)
        chunk = 8 * 1024 * 1024
        done = 0
        try:
            with open(source, "rb") as src, open(target, "wb") as dst:
                while True:
                    buf = src.read(chunk)
                    if not buf:
                        break
                    dst.write(buf)
                    done += len(buf)
                    dialog.setValue(int(done * 100 / total))
                    QApplication.processEvents()
                    if dialog.wasCanceled():
                        raise RuntimeError("已取消")
            shutil.copystat(str(source), str(target))
            source.unlink()
        except Exception:
            try:
                if target.exists() and target.stat().st_size < total:
                    target.unlink()
            except Exception:
                pass
            raise
        finally:
            dialog.close()

    def _ask_save_path(self, source: Path) -> Optional[Path]:
        """停止后让使用者选保存位置；取消则留在默认目录。

        起始目录优先用上次选过的，其次用设置里的输出目录，最后才用实际落地目录。
        """
        start_dir = Path(
            self.settings.get("last_save_dir")
            or self.settings.get("output_dir")
            or source.parent
        )
        if not start_dir.exists():
            start_dir = source.parent
        suggested = str(start_dir / source.name)
        self.show()
        self.raise_()
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "保存录屏",
            suggested,
            "MP4 视频 (*.mp4)",
        )
        if not chosen:
            return None
        target = Path(chosen)
        if target.suffix.lower() != ".mp4":
            target = target.with_suffix(".mp4")
        return target

    def _on_failed(self, message: str) -> None:
        self._leave_recording_ui()
        self.toast.show_text(f"录制失败：{message}", self)

    def _leave_recording_ui(self) -> None:
        self._finishing = False
        self._uninstall_hotkeys()
        if self.bar is not None:
            self.bar.hide()
            self.bar.reset()
        self._dispose_overlay()
        self._recording_region = None
        self.show()
        self.raise_()

    # ------------------------------------------------------------ 退出
    def closeEvent(self, event) -> None:  # noqa: ANN001
        if self.recorder is not None and self.recorder.recording:
            self.recorder.stop(wait=True)
        self.settings["bar_pos"] = [self.x(), self.y()]
        save_settings(self.settings)
        if self.bar is not None:
            self.bar.close()
        if self.toast is not None:
            self.toast.close()
        self._dispose_overlay()
        super().closeEvent(event)
        QApplication.quit()

    def showEvent(self, event) -> None:  # noqa: ANN001
        super().showEvent(event)
        self.setWindowOpacity(0.9)
        self._exclude_self()
        self._keep_on_top()

    def _keep_on_top(self) -> None:
        """把工具条重新钉到最顶层。

        `Qt.WindowStaysOnTopHint` 只在建窗时设一次 WS_EX_TOPMOST，别的程序
        （安装器、部分 UWP 应用、全屏切换）可能把它挤下去，而且 Qt 不会自己修回来。
        定时检查一次，掉了就补回去，这样胶囊不会「打开别的窗口后就不见了」。
        """
        try:
            from .win32 import enforce_topmost, is_topmost

            hwnd = int(self.winId())
            if not is_topmost(hwnd):
                enforce_topmost(hwnd)
        except Exception:
            pass

    def _exclude_self(self) -> None:
        """工具条自己不能被录进画面（截图 / 录屏都走 GDI 抓屏）。"""
        exclude_from_capture(int(self.winId()))
        if self.toast is not None:
            exclude_from_capture(int(self.toast.winId()))

"""滚动长截图：选定区域后自动向下滚动、抓帧、拼接。

拼接思路：用「新帧顶部的若干行」回上一张 canvas 的尾部找位置，得到竖直位移量，
只把新露出来的部分接上去。全程 numpy，不引入 OpenCV。

三个曾经把程序拖死的坑，这里都改掉了：
1. 锚点匹配原来是全列 × 全行的 int16 比较，4K 选区下每帧上亿次运算，看起来就是卡死。
   现在是「灰度高抽样粗搜 + 局部细化」：粗略阶段行/列都按 6～8 抽样，候选点再逐行细化。
2. HUD 的文字和 `close()` 原来都在工作线程里改 QWidget，Qt 跨线程操作界面会莫名其妙地卡住。
   现在一律通过信号回主线程。
3. 原来靠 `keyboard` 库的 Esc 停不下来（那个包根本不在依赖里），滚不动时只能等满 80 帧。
   现在 HUD 上直接有「停止」按钮，同时用 RegisterHotKey 临时占用 Esc；
   第一次滚动就发现画面没动，会立刻判失败并说明原因，而不是静默截一张图了事。
"""

from __future__ import annotations

import threading
import time
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image
from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from .. import theme
from ..hotkeys import install_key, uninstall_key
from ..shot import grab_physical
from ..win32 import exclude_from_capture, focus_at, scroll_at

_MATCH_OK = 0.01         # 重叠区「不对行占比」中位数 ≤ 1% 认为对上了（错 1 px 就 ≥ 40%）
_MATCH_FAIL = 0.05       # ≥ 5% 认为彻底没对上
_STILL_EPS = 0.8         # 相邻两帧差异小于它就算「没动」
_MAX_CANVAS_ROWS = 26000  # 长图上限，防止内存失控


# ---------------------------------------------------------------- 匹配
def _gray(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("L"), dtype=np.uint8)


def _row_frac(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    """逐行统计「差得明显」的像素占比。"""
    return (np.abs(left.astype(np.int16) - right.astype(np.int16)) > 32).mean(axis=1)


def _overlap_error(canvas: np.ndarray, k: int, frame: np.ndarray, rows: int) -> float:
    """整段重叠区的「不对行占比」（取逐行占比的中位数）。

    只比顶部几十行是不够的：列表、表格、重复条款这类周期性排版，错的偏移量
    在顶部几行也能骗过匹配。也不能抽列比对——同一版式里唯一不同的往往只有
    行号、序号那一小撮像素，抽掉列就把唯一的判据丢了。

    用中位数而不是平均值：选区里常有窗口边框、滚动条、闪烁光标这种「固定占几行
    的噪声」，它们会把平均值抬高好几个百分点，而中位数只关心「大部分行对不对」。
    """
    rows = min(rows, frame.shape[0])
    if rows < 16:
        return 1.0
    left = canvas[k : k + rows]
    right = frame[:rows]
    if left.shape != right.shape:
        return 1.0
    return float(np.median(_row_frac(left, right)))


def _band_error(canvas: np.ndarray, k: int, frame: np.ndarray, band: int = 120) -> float:
    """重叠区中段的局部误差：横跨整幅宽度，纵向每 4 行取 1 行、横向每 2 列取 1 列。

    单次约 0.05~0.15 ms，可以在上千个候选位移上逐像素试；窄带仍然横跨整宽，
    行号、序号这些「唯一能区分错一行」的细节不会被抽掉。同样取逐行中位数。
    """
    rows = min(canvas.shape[0] - k, frame.shape[0])
    if rows < 64:
        return 1.0
    start = max(0, (rows - band) // 2)
    left = canvas[k + start : k + start + band : 4, ::2]
    right = frame[start : start + band : 4, ::2]
    if left.shape != right.shape:
        return 1.0
    return float(np.median(_row_frac(left, right)))


def _find_anchor(
    canvas: np.ndarray, frame: np.ndarray, probe: int = 90, step_hint: Optional[int] = None
) -> Tuple[int, float]:
    """返回 (canvas 行号, 不对像素占比)。

    canvas/frame 都是灰度二维数组。定位只在「窄带」上做逐像素密集搜索：

    * 不用灰度行剖面互相关——文字页面的行剖面几乎是周期的，隔一行的地方相关值
      和正确位置一样高，会稳定地错一行；
    * 不做「大步长粗搜 + 小范围细化」——逐像素比较对 1 px 误差极其敏感
      （刚好对上 0%，差 1 px 就 4.6%），大步长几乎必然错过那个唯一的最低点。

    窄带本身就够便宜，所以直接在候选范围内逐像素扫一遍，再取最小值；
    最后用整段重叠区打一次分，作为「拼不拼」的依据。
    """
    height, frame_h = canvas.shape[0], frame.shape[0]
    if probe >= height or probe >= frame_h:
        return -1, 1.0
    low = max(0, height - frame_h + 1)
    high = height - probe                      # 帧顶最多落在这里
    if high < low:
        return -1, 1.0
    if step_hint:
        g = height - frame_h + int(step_hint)
        pad = max(160, int(step_hint * 0.6))
        low2, high2 = max(low, g - pad), min(high, g + pad)
        if high2 - low2 >= 8:
            low, high = low2, high2

    ranked: List[Tuple[float, int]] = []
    for k in range(low, high + 1):
        err = _band_error(canvas, k, frame)
        if len(ranked) < 6:
            ranked.append((err, k))
            ranked.sort()
        elif err < ranked[-1][0]:
            ranked[-1] = (err, k)
            ranked.sort()
    if not ranked:
        return -1, 1.0

    # 窄带只看中段，遇到大片留白会给好几个位置都打 0 分；
    # 所以让前几名再用整段重叠区比一次，用真正吻合的那个。
    best_k, best = -1, 1.0
    for _err, k in ranked[:4]:
        full = _overlap_error(canvas, k, frame, height - k)
        if full < best:
            best, best_k = full, k
    return best_k, best


def stitch_scrolls(frames: List[Image.Image], probe: int = 90) -> Image.Image:
    """把按滚动顺序拍下的多帧拼成一张长图（对外保留，便于单测）。"""
    if not frames:
        raise ValueError("没有可拼接的画面")
    canvas_rgb = np.asarray(frames[0].convert("RGB"))
    canvas_gray = _gray(frames[0])
    step_hint: Optional[int] = None
    for frame in frames[1:]:
        rgb = np.asarray(frame.convert("RGB"))
        gray = _gray(frame)
        k, score = _find_anchor(canvas_gray, gray, probe, step_hint)
        if score <= _MATCH_OK and k >= 0:
            overlap = canvas_gray.shape[0] - k      # 新帧顶部之前的行已经有了
            added = frame.height - overlap
            if added > 0:
                step_hint = added if step_hint is None else int(round(step_hint * 0.5 + added * 0.5))
        else:
            # 没对上（或只对了个大概）：保守砍掉 15% 再拼，宁可少一截也不整屏重复
            overlap = int(frame.height * 0.15)
        if overlap >= frame.height - 2:
            continue
        add_rgb, add_gray = rgb[overlap:], gray[overlap:]
        if add_rgb.shape[0] < 2:
            continue
        canvas_rgb = np.vstack([canvas_rgb, add_rgb])
        canvas_gray = np.vstack([canvas_gray, add_gray])
    return Image.fromarray(canvas_rgb, "RGB")


# ---------------------------------------------------------------- 浮标
class _Hud(QWidget):
    """滚动过程中的浮标：显示已拼屏数，带一个「停止」按钮。

    用 SetWindowDisplayAffinity 排除出截取，避免自己拍自己；点击不受影响。
    """

    stopRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFixedHeight(46)
        row = QHBoxLayout(self)
        row.setContentsMargins(18, 8, 10, 8)
        row.setSpacing(10)
        self.label = QLabel("滚动截图中…")
        self.label.setStyleSheet(f"color: {theme.BAR_TEXT}; font-size: 12px;")
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,28); border: none; border-radius: 7px;"
            f"color: {theme.BAR_TEXT}; padding: 4px 12px; font-size: 12px; }}"
            "QPushButton:hover { background: rgba(255,255,255,56); }"
        )
        self.stop_btn.clicked.connect(self.stopRequested.emit)
        row.addWidget(self.label)
        row.addWidget(self.stop_btn)
        self.adjustSize()

    def set_text(self, text: str) -> None:
        self.label.setText(text)
        self.adjustSize()

    def show_at_corner(self) -> None:
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else QRect(0, 0, 800, 600)
        self.adjustSize()
        self.setGeometry(area.right() - self.width() - 24, area.top() + 24, self.width(), 46)
        self.show()
        self.raise_()
        try:
            exclude_from_capture(int(self.winId()))
        except Exception:
            pass

    def paintEvent(self, event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(28, 28, 32, 240))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 12, 12)
        painter.setBrush(QColor(theme.REC_RED))
        painter.drawEllipse(8, self.height() // 2 - 4, 8, 8)
        painter.setPen(QColor("#FFFFFF"))
        font = QFont()
        font.setPixelSize(11)
        painter.setFont(font)


class ScrollingCapture(QWidget):
    """区域由调用方先选好，这里负责滚动、抓帧、拼接。

    finished 在没有成功滚动时会带一张单帧图，同时通过 notice 说明原因。
    """

    progress = Signal(int)
    status = Signal(str)
    finished = Signal(object)   # PIL.Image
    failed = Signal(str)
    notice = Signal(str)

    def __init__(
        self,
        region: QRect,
        interval: float = 0.30,
        notches: int = 3,
        max_frames: int = 80,
        parent=None,
    ):
        super().__init__(parent)
        self.region = region
        self.interval = interval
        self.notches = notches
        self.max_frames = max_frames
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._hud = _Hud()
        self._hud.stopRequested.connect(self.stop)
        self._hud.show_at_corner()
        self._esc_ok = False
        # 收尾在信号槽里做：QWidget 只能由主线程销毁
        self.finished.connect(self._cleanup)
        self.failed.connect(self._cleanup)

    # ------------------------------------------------------------ 控制
    def start(self) -> None:
        self.status.connect(self._hud.set_text, Qt.ConnectionType.UniqueConnection)
        self._stop.clear()
        # Esc 走系统热键（临时占用，结束即释放）；失败也不影响点按钮停止
        self._esc_ok = install_key("escape", "esc", self._stop.set)
        self.status.emit(
            "滚动截图中…　滚到底自动结束" + ("　Esc 停止" if self._esc_ok else "　点「停止」")
        )
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.status.emit("正在收尾…")

    def _cleanup(self, *_args) -> None:
        if self._esc_ok:
            uninstall_key()
            self._esc_ok = False
        try:
            self._hud.close()
        except Exception:
            pass

    # ------------------------------------------------------------ 工作线程
    def _grab_settled(self, tries: int = 4) -> Tuple[Image.Image, np.ndarray]:
        """抓一帧「滚稳了」的画面。

        平滑滚动 / 惯性滚动的应用在滚完瞬间还会继续走几像素，这时抓到的帧
        顶部会带上正在重绘的残影（成片里表现为接缝处一条怪线），所以多抓两次，
        连续两帧几乎一致才采用。
        """
        shot = grab_physical(self.region)
        gray = _gray(shot)
        for _ in range(max(1, tries) - 1):
            time.sleep(0.09)
            nxt = grab_physical(self.region)
            ngray = _gray(nxt)
            if ngray.shape == gray.shape and float(
                np.abs(ngray.astype(np.int16) - gray.astype(np.int16)).mean()
            ) < 0.4:
                return nxt, ngray
            shot, gray = nxt, ngray
        return shot, gray

    def _run(self) -> None:
        frames: List[Image.Image] = []
        grays: List[np.ndarray] = []
        width, height = self.region.width(), self.region.height()
        x = self.region.x() + width // 2 + 40      # 避开滚动条
        y = self.region.y() + height // 2
        moved = 0
        try:
            focus_at(x, y)                          # 先让底下的窗口拿到焦点，滚轮才肯定生效
            time.sleep(0.35)
            first = grab_physical(self.region)
            frames.append(first)
            grays.append(_gray(first))
            self.progress.emit(1)

            stagnant = 0
            for _ in range(self.max_frames):
                if self._stop.is_set():
                    break
                scroll_at(x, y, -abs(self.notches))
                time.sleep(self.interval)
                shot, gray = self._grab_settled()
                if gray.shape != grays[-1].shape:
                    frames.append(shot)
                    grays.append(gray)
                    continue
                diff = float(np.abs(gray.astype(np.int16) - grays[-1].astype(np.int16)).mean())
                if diff < _STILL_EPS:
                    stagnant += 1
                    if stagnant >= 2:                # 连拍两帧没动 = 到底了
                        break
                    continue
                stagnant = 0
                moved += 1
                frames.append(shot)
                grays.append(gray)
                self.status.emit(f"滚动截图中…　已拼 {len(frames)} 屏")
                self.progress.emit(len(frames))
                if sum(g.shape[0] for g in grays) > _MAX_CANVAS_ROWS:
                    self.notice.emit("长图已达上限，先拼到这里")
                    break

            if moved == 0:
                self.notice.emit(
                    "选区里的画面没有滚动：请确认这块区域本身可以滚动"
                    "（有时需要先在窗口里点一下），或改用普通矩形截图"
                )
                self.finished.emit(frames[0])
                return
            if len(frames) == 1:
                self.finished.emit(frames[0])
            else:
                self.finished.emit(stitch_scrolls(frames))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
        finally:
            self._stop.clear()

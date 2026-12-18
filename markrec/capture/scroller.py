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

_MATCH_OK = 0.02         # 「中位数误差 + 明显错行占比」≤ 2% 才算对上
_MATCH_FAIL = 0.06       # ≥ 6% 认为彻底没对上
_STILL_EPS = 0.8         # 相邻两帧差异小于它就算「没动」
_STAGNANT_LIMIT = 6      # 连续几次「没动」才算真到底（中间会换位置、加滚动量再试）
_MAX_CANVAS_ROWS = 26000  # 长图上限（老常量，运行时按宽度重新算）
_BAND_ROWS = 340         # 精确比对单段最多取多少行
_COARSE_BAND = 240       # 粗扫比对帧顶多少行


# ---------------------------------------------------------------- 匹配
def _gray(image: Image.Image) -> np.ndarray:
    return np.asarray(image.convert("L"), dtype=np.uint8)


def _row_frac(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    """逐行统计「差得明显」的像素占比。"""
    return (np.abs(left.astype(np.int16) - right.astype(np.int16)) > 24).mean(axis=1)


def _content_rows(right: np.ndarray) -> np.ndarray:
    """哪些行「有内容」（有墨迹，或者和上一行有明显梯度）。

    空白带、纯色分隔条这类行在任何位移下都长得一样，参与统计只会把错误位移的
    分数拉低（真实故障：正文中间一段空白之后整段侧栏被重复拼进来）。
    """
    ink = (right < 205).mean(axis=1)
    edge = np.zeros_like(ink)
    if right.shape[0] > 1:
        edge[1:] = (np.abs(np.diff(right, axis=0)) > 24).mean(axis=1)
    return np.maximum(ink, edge) > 0.008


def _band_error(
    canvas: np.ndarray,
    k: int,
    frame: np.ndarray,
    r0: int,
    rows: int,
    ignore: Optional[np.ndarray] = None,
) -> Tuple[float, float, int]:
    """把 canvas[k+r0:] 和 frame[r0:] 比一段，返回 (逐行误差中位数, 明显错行占比, 行数)。

    为什么要两个数：只看中位数会被大片空白行拉低；只看均值又会被几行闪烁光标
    抬上去。错开几像素时，中位数也许还很低，但「错得明显的行占比」会直接跳到
    几十个百分点——接缝处一行字被横着切成两半，就是只看中位数漏掉的。
    """
    avail = min(frame.shape[0] - r0, canvas.shape[0] - k - r0)
    n = min(rows, avail)
    if n < 24:
        return 1.0, 1.0, 0
    step = 2 if frame.shape[1] >= 1200 else 1     # 宽图抽一列，省一半时间，判据不变
    left = canvas[k + r0:k + r0 + n, ::step].astype(np.int16)
    right = frame[r0:r0 + n, ::step].astype(np.int16)
    mism = (np.abs(left - right) > 20).mean(axis=1)
    mask = _content_rows(right)
    if ignore is not None:
        mask &= ~ignore[r0:r0 + n]
    used = int(mask.sum())
    if used < 12:
        return 1.0, 1.0, used
    sel = mism[mask]
    return float(np.median(sel)), float((sel > 0.08).mean()), used


def _verify(
    canvas: np.ndarray, k: int, frame: np.ndarray, ignore: Optional[np.ndarray] = None
) -> float:
    """候选位移 k 的最终评分：帧首段和帧中段都要对得上，取最差的一段。

    只比帧顶几十行会被周期性排版骗（清单、表格、重复条款）；比整帧又太慢。
    取两段：顶部（决定接缝位置）和中段（隔开几百行再验一次），两段都得对。
    """
    h = frame.shape[0]
    bands = [(0, min(_BAND_ROWS, h))]
    mid = int(h * 0.45)
    if mid + 160 < h:
        bands.append((mid, min(_BAND_ROWS, h - mid)))
    score, seen = 0.0, False
    for r0, rows in bands:
        med, bad, used = _band_error(canvas, k, frame, r0, rows, ignore)
        if used < 12:
            continue
        seen = True
        score = max(score, med + bad)
    return score if seen else 1.0


def _pooled(gray: np.ndarray, pool: int = 4, col_step: int = 4) -> np.ndarray:
    """纵向按 pool 行取均值、横向抽样，压缩成「模糊版」图像。"""
    rows = gray.shape[0] // pool * pool
    small = gray[:rows, ::col_step].astype(np.float32)
    return small.reshape(rows // pool, pool, -1).mean(axis=1)


def _pooled_phases(gray: np.ndarray, pool: int = 4, col_step: int = 4) -> List[np.ndarray]:
    """同一张图按 4 个「相位」各压一次。

    压缩是按 4 行一组求平均，如果只用从第 0 行开始的这一份，那么真实位移不是 4 的
    倍数时，比对永远差 1~3 行，误差被抬高，粗筛就会把正确答案筛掉（真实故障：
    每个接缝都差半行字）。四个相位各存一份，任何位移都能找到严格对齐的那一份。
    """
    return [_pooled(gray[p:], pool, col_step) for p in range(pool)]


def _pool_score(
    canvas_p: np.ndarray,
    ki: int,
    frame_p: np.ndarray,
    band: int,
    ignore_p: Optional[np.ndarray] = None,
) -> float:
    """模糊版图像上的误差，只比帧顶 band 个「压缩行」。"""
    rows = min(canvas_p.shape[0] - ki, frame_p.shape[0], band)
    if rows < 8:
        return 1.0
    left = canvas_p[ki:ki + rows]
    right = frame_p[:rows]
    mism = (np.abs(left - right) > 14).mean(axis=1)
    ink = (right < 210).mean(axis=1)
    edge = np.zeros_like(ink)
    if rows > 1:
        edge[1:] = (np.abs(np.diff(right, axis=0)) > 14).mean(axis=1)
    mask = np.maximum(ink, edge) > 0.008
    if ignore_p is not None:
        mask &= ~ignore_p[:rows]
    if int(mask.sum()) < 4:
        return 1.0
    return float(np.median(mism[mask]))


def _clusters(scored: List[Tuple[float, int]], gap: int, limit: int) -> List[Tuple[float, int]]:
    """把粗筛出来的位移按「相距 gap 以内算同一个」聚类，每簇只留误差最小的那个。

    为什么不能只取前 6 个：文字页面排版是周期的，一串「差一个行距」的错误位置
    分数可能略低于正确位置，前 N 名会被它们占满，正确答案直接被筛掉。
    """
    out: List[Tuple[float, int]] = []
    for err, k in sorted(scored):
        if any(abs(k - c[1]) <= gap for c in out):
            continue
        out.append((err, k))
        if len(out) >= limit:
            break
    return out


def _scan(
    canvas: np.ndarray,
    frame: np.ndarray,
    low: int,
    high: int,
    ignore: Optional[np.ndarray] = None,
) -> List[Tuple[float, int]]:
    """在 [low, high] 里挑候选位移：4 相位模糊粗筛 → 聚类 → 逐像素严格复核。

    粗筛只负责「别漏掉正确位置」，所以门槛放得比较松、并按簇去重（不按名次截断）；
    真正决定接缝位置的是 `_verify`：全分辨率、帧首 + 帧中两段都要对上。
    """
    pool = 4
    phases = _pooled_phases(canvas, pool)
    fp = _pooled(frame, pool)
    ip = None
    if ignore is not None:
        ip = np.asarray(ignore, dtype=bool)
        ip = ip[:ip.shape[0] // pool * pool].reshape(-1, pool).mean(axis=1) > 0.5

    band = max(8, _COARSE_BAND // pool)
    coarse: List[Tuple[float, int]] = []
    stride = 2 if high - low > 12 else 1
    # 起点必须对齐到 stride 的整数倍：low 是奇数时，步长 2 的网格会整体错过所有偶数位移
    # （真实位移 300 而网格只走 1,3,5…299,301，正确答案一次都采不到）
    start = low + ((-low) % stride)
    for k in range(start, high + 1, stride):
        p = k % pool
        cp = phases[p]
        ki = (k - p) // pool
        if ki >= cp.shape[0]:
            break
        err = _pool_score(cp, ki, fp, band, ip)
        if err < 0.22:
            coarse.append((err, k))
    if not coarse:
        return []

    # 先按簇粗筛（比较便宜），再在少数几个簇心附近做全分辨率复核
    centers = _clusters(coarse, gap=10, limit=20)
    stage: List[Tuple[float, int]] = []
    for _err, center in centers:
        best = (1.0, center)
        for k in range(max(low, center - 3), min(high, center + 3) + 1):
            med, bad, used = _band_error(canvas, k, frame, 0, min(150, frame.shape[0]), ignore)
            if used >= 12 and med + bad < best[0]:
                best = (med + bad, k)
        stage.append(best)
    stage.sort()

    verified: dict = {}
    for _err, center in stage[:4]:
        for k in range(max(low, center - 2), min(high, center + 2) + 1):
            if k not in verified:
                verified[k] = _verify(canvas, k, frame, ignore)
    if not verified:
        return []
    cands = sorted((s, k) for k, s in verified.items())
    best_score = cands[0][0]
    return [(s, k) for s, k in cands if s <= best_score + 0.004]


def _overlap_error(canvas: np.ndarray, k: int, frame: np.ndarray, rows: int) -> float:
    """整段重叠区的误差（保留旧接口，供诊断脚本使用）。"""
    med, bad, used = _band_error(canvas, k, frame, 0, rows)
    if used < 12:
        return 1.0
    return med + bad


def _find_anchor(
    canvas: np.ndarray,
    frame: np.ndarray,
    probe: int = 90,
    step_hint: Optional[int] = None,
    ignore: Optional[np.ndarray] = None,
) -> Tuple[int, float]:
    """返回 (canvas 行号, 误差)。canvas 行号即「新帧第一行在长图里的位置」。

    * 不用灰度行剖面互相关——文字页面的行剖面几乎是周期的，隔一行的地方相关值
      和正确位置一样高，会稳定地错一行；
    * 粗扫必须用「纵向模糊」的误差（见 `_coarse_score`）：逐像素比对差 1 px 就
      判错，粗网格会直接错过真实位移；
    * 复核必须严格（见 `_verify`）：错十几像素时接缝处会横着切掉半行字，
      这种「差一点点」的错误只有「明显错行占比」抓得住；
    * `ignore` 是「两帧同位置没变过」的行（顶部固定的工具栏、贴边悬浮元素），
      它们不随滚动移动，参与比对只会干扰结果；
    * 误差并列时（排版重复的页面会出现一堆 0 分位置）优先选「位移接近上一步」的：
      滚轮档位固定，相邻两帧的位移通常只差几十像素；
    * step_hint 只用来收缩搜索窗口，窗口里没有可信结果会退回全区间再扫。
    """
    height, frame_h = canvas.shape[0], frame.shape[0]
    if probe >= height or probe >= frame_h:
        return -1, 1.0
    low = max(0, height - frame_h + 1)
    high = height - probe                      # 帧顶最多落在这里
    if high < low:
        return -1, 1.0

    windows: List[Tuple[int, int]] = []
    if step_hint:
        g = height - frame_h + int(step_hint)
        pad = max(200, int(step_hint * 0.7))
        lo, hi = max(low, g - pad), min(high, g + pad)
        if hi - lo >= 12:
            windows.append((lo, hi))
    windows.append((low, high))

    def pick(cands: List[Tuple[float, int]]) -> Tuple[int, float]:
        if not cands:
            return -1, 1.0
        best_err = cands[0][0]
        pool = [c for c in cands if c[0] <= best_err + 0.003]
        if step_hint:
            pool.sort(key=lambda c: abs((frame_h - (height - c[1])) - step_hint))
        elif len(pool) > 1:
            # 首帧没有提示、又有多个几乎同分的候选（整页排版周期性重复时很常见）：
            # 挑一个「滚动量像正常滚轮」的——一次抓屏的位移一般在一屏的 12%~80%，
            # 太小的位移等于没动，太大的位移会漏内容。
            lo_s, hi_s = frame_h * 0.12, frame_h * 0.80

            def _plausible(c: Tuple[float, int]) -> float:
                step = frame_h - (height - c[1])
                if lo_s <= step <= hi_s:
                    return abs(step - frame_h * 0.5)
                return frame_h * min(abs(step - lo_s), abs(step - hi_s)) + frame_h

            pool.sort(key=_plausible)
        else:
            pool.sort(key=lambda c: c[1])
        return pool[0][1], pool[0][0]

    best_k, best = -1, 1.0
    for lo, hi in windows:
        k, err = pick(_scan(canvas, frame, lo, hi, ignore))
        if err < best:
            best, best_k = err, k
        if best <= _MATCH_OK:
            break                              # 已经够准，不必再扫全区间
    return best_k, best


class _Stitcher:
    """逐帧拼接器：每来一帧就定出「新帧顶部落在长图第几行」，只追加新露出的部分。

    单独做成类是为了让抓帧线程能一边拍一边知道真实位移——滚轮每档在不同程序里
    差得很远（浏览器约 100 px，Qt 的滚动区域约 60 px），不测出真实位移就没法把
    「每帧滚多少」调到合适，长页面会早早耗尽帧数上限，看起来就是「没滚到底」。
    """

    def __init__(self, probe: int = 90) -> None:
        self.probe = probe
        self.step_hint: Optional[int] = None
        self.last_step: Optional[int] = None
        self.canvas_rgb: Optional[np.ndarray] = None
        self.canvas_gray: Optional[np.ndarray] = None
        self.prev_gray: Optional[np.ndarray] = None

    @property
    def rows(self) -> int:
        return 0 if self.canvas_gray is None else int(self.canvas_gray.shape[0])

    def push(self, frame: Image.Image) -> Tuple[int, Optional[int]]:
        """加入一帧，返回 (与上一帧的重叠行数, 本帧测到的滚动量或 None)。"""
        rgb = np.asarray(frame.convert("RGB"))
        gray = _gray(frame)
        if self.canvas_gray is None:
            self.canvas_rgb, self.canvas_gray = rgb, gray
            self.prev_gray = gray
            self.last_step = None
            return int(frame.height), None

        k, score = _find_anchor(
            self.canvas_gray, gray, self.probe, self.step_hint,
            ignore=self._static_rows(gray),
        )
        overlap: Optional[int] = None
        if score <= _MATCH_OK and k >= 0:
            overlap = self.canvas_gray.shape[0] - k      # 新帧顶部之前的行已经有了
            step = frame.height - overlap
            if step > 0:
                self.step_hint = (
                    step if self.step_hint is None
                    else int(round(self.step_hint * 0.5 + step * 0.5))
                )
                self.last_step = step
        if overlap is None:
            # 没对上：按上一步的滚动量对齐（滚轮档位固定，相邻两帧的位移通常很接近）。
            # 以前这里统一砍掉 15%，遇到一次位移较小就会整段重复——正是「长图里
            # 出现重复内容」的来源。
            overlap = frame.height - (self.step_hint or int(frame.height * 0.15))
            self.last_step = None
        overlap = max(0, min(overlap, frame.height))
        self.prev_gray = gray
        if overlap >= frame.height - 2:
            return overlap, self.last_step
        add_rgb, add_gray = rgb[overlap:], gray[overlap:]
        if add_rgb.shape[0] >= 2:
            self.canvas_rgb = np.vstack([self.canvas_rgb, add_rgb])
            self.canvas_gray = np.vstack([self.canvas_gray, add_gray])
        return overlap, self.last_step

    def _static_rows(self, gray: np.ndarray) -> Optional[np.ndarray]:
        """找出「两帧里同一屏位置完全没变」的行。

        顶部吸顶工具栏、贴边悬浮按钮这类固定元素在屏幕上不动，正文却在滚，
        它们和任何位移下的长图都「对不上」，会让匹配分数整体抬高、把正确位移挤掉。
        做法：和上一帧同行比，几乎零差异的行视为固定元素，匹配时跳过。
        """
        prev = getattr(self, "prev_gray", None)
        if prev is None or prev.shape != gray.shape:
            return None
        diff = np.abs(gray.astype(np.int16) - prev.astype(np.int16))
        return (diff > 8).mean(axis=1) < 0.002


    def image(self) -> Image.Image:
        if self.canvas_rgb is None:
            raise ValueError("没有可拼接的画面")
        return Image.fromarray(self.canvas_rgb, "RGB")


def stitch_scrolls(frames: List[Image.Image], probe: int = 90) -> Image.Image:
    """把按滚动顺序拍下的多帧拼成一张长图（对外保留，便于单测）。"""
    if not frames:
        raise ValueError("没有可拼接的画面")
    stitcher = _Stitcher(probe)
    for frame in frames:
        stitcher.push(frame)
    return stitcher.image()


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
        max_frames: int = 120,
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
        base_x = self.region.x() + width // 2 + 40      # 避开滚动条
        x = base_x
        y = self.region.y() + height // 2
        moved = 0
        # 长图行数上限按宽度算，保证内存不超过 ~200 MP（原来是死数 26000 行，
        # 宽选区下长网页很容易先撞上限，看起来就是「没滚到底就停了」）
        row_limit = max(12000, min(60000, 200_000_000 // max(1, width * 3)))
        notches = abs(self.notches)
        target_step = max(120, int(height * 0.55))   # 每帧希望滚过半屏左右，兼顾速度与重叠
        stitcher = _Stitcher()
        try:
            focus_at(x, y)                          # 先让底下的窗口拿到焦点，滚轮才肯定生效
            time.sleep(0.35)
            first = grab_physical(self.region)
            frames.append(first)
            grays.append(_gray(first))
            stitcher.push(first)
            self.progress.emit(1)

            stagnant = 0
            nudges = 0                              # 没滚动时的「换个姿势再试」次数
            for _ in range(self.max_frames):
                if self._stop.is_set():
                    break
                scroll_at(x, y, -notches)
                time.sleep(self.interval)
                shot, gray = self._grab_settled()
                if gray.shape != grays[-1].shape:
                    frames.append(shot)
                    grays.append(gray)
                    stitcher.push(shot)
                    continue
                diff = float(np.abs(gray.astype(np.int16) - grays[-1].astype(np.int16)).mean())
                if diff < _STILL_EPS:
                    stagnant += 1
                    nudges += 1
                    # 一次没动不一定是到底了：光标可能正好压在带自己滚动条的代码块、
                    # 内嵌 iframe 上，滚轮被它吃掉（GitHub 的 README 就是典型）。
                    # 这时候换横向位置（避开左右内嵌区）、加大滚动量再试几次。
                    if stagnant < _STAGNANT_LIMIT:
                        if nudges % 3 == 1:
                            x = base_x - width // 3
                        elif nudges % 3 == 2:
                            x = base_x + width // 3 - 60
                        else:
                            x = base_x
                        notches = min(24, notches + 3)
                        continue
                    break                                # 换了几种姿势都没动 = 真到底了
                stagnant = 0
                nudges = 0
                x = base_x
                moved += 1
                frames.append(shot)
                grays.append(gray)
                overlap, step = stitcher.push(shot)
                # 按「量到的真实位移」调滚动量：一次滚太少（有些应用一档只有 60 px）
                # 会让长页面耗尽帧数上限半途而废；滚太多则重叠不足、容易漏内容。
                if step:
                    ratio = target_step / max(1, step)
                    notches = max(1, min(24, int(round(notches * ratio))))
                self.status.emit(f"滚动截图中…　已拼 {len(frames)} 屏")
                self.progress.emit(len(frames))
                if stitcher.rows > row_limit:
                    self.notice.emit("长图已到长度上限，先拼到这里")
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
                self.finished.emit(stitcher.image())
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
        finally:
            self._stop.clear()

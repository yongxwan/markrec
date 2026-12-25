"""Windows 抓屏：DXGI 桌面复制（首选）→ 自建 GDI → mss 兜底。

为什么不用 mss：
1. **每帧都带 `CAPTUREBLT`**。这个标志让 BitBlt 连同分层窗口（layered window）
   一起合成——我们的标注覆盖层、光标光晕浮窗、各种置顶工具都是分层的，
   于是 4K 下 DWM 每次都要走一遍全屏合成。实测 3840×2400 上单帧要 110 ms 左右，
   15 fps 最多抓到 8.7 fps，掉帧就是这么来的。我们本来就把标注自己合成进帧里、
   覆盖层还用 `WDA_EXCLUDEFROMCAPTURE` 排除了，根本不需要 CAPTUREBLT。
2. **每帧重建 DIB 并拷两份**：mss 的 `grab()` 先 `DeleteObject` 再 `CreateDIBSection`，
   然后把整块像素拷进一个 `bytearray` 返回；我们再 `np.asarray` 拷一次。
   4K 一帧 37 MB，两趟多出来的 memcpy 就有几十 MB。

GDI 版改成：一个 DIB 缓冲区池（默认 3 块）复用，BitBlt 直接画进缓冲区，
numpy 视图零拷贝贴在那块内存上；缓冲区被编码线程占着时，抓帧线程拿不到就丢这一拍。

但 GDI 在 4K 上单帧仍要 80 ms 上下（BitBlt 是 CPU 侧的桌面合成拷贝），30 fps 追不上。
所以默认走 DXGI 桌面复制（`DxcamGrabber`）：显卡直接把画面交出来，
4K 实测能跑 27 fps 以上，代价是多一个依赖 dxcam（失败自动退回 GDI）。
"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes
from typing import List, Optional

import numpy as np

SRCCOPY = 0x00CC0020


def ensure_mta() -> bool:
    """把当前线程的 COM 初始化成多线程套间（MTA）。

    soundcard（系统声音环回）在建流前会调用 `CoInitializeEx(MTA)`，于是录制线程
    变成 MTA。返回 True 表示当前线程是 MTA。抓屏侧不依赖它（DXGI 抓帧跑在自己
    的 STA 线程里），这里只是把事实说清楚，录制日志可以用它解释 COM 状态。
    """
    try:
        hr = ctypes.windll.ole32.CoInitializeEx(None, 0)
    except Exception:
        return False
    return hr in (0, 1)


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class _Buffer:
    __slots__ = ("memdc", "hbmp", "bits", "array")

    def __init__(self, memdc, hbmp, bits, array):
        self.memdc = memdc
        self.hbmp = hbmp
        self.bits = bits      # 保存 ctypes 指针，别让它被回收
        self.array = array    # 零拷贝 numpy 视图（BGRA，形状 h×w×4）


class GdiGrabber:
    """复用 DIB 缓冲区的 GDI 抓帧器。仅在 Windows 上可用。"""

    name = "gdi"

    def __init__(self, region: dict, count: int = 3):
        self.width = int(region["width"])
        self.height = int(region["height"])
        self.left = int(region["left"])
        self.top = int(region["top"])
        self.dropped = 0
        self._gdi = ctypes.windll.gdi32
        self._user = ctypes.windll.user32
        self._gdi.CreateDIBSection.restype = ctypes.c_void_p
        self._gdi.CreateCompatibleDC.restype = ctypes.c_void_p
        self._user.GetDC.restype = ctypes.c_void_p
        self._screen = self._user.GetDC(None)
        if not self._screen:
            raise OSError("GetDC 失败")
        self._buffers: List[_Buffer] = []
        self._free: List[_Buffer] = []
        try:
            for _ in range(max(2, count)):
                self._buffers.append(self._make_buffer())
        except Exception:
            self.close()
            raise
        self._free = list(self._buffers)

    def _make_buffer(self) -> _Buffer:
        memdc = self._gdi.CreateCompatibleDC(ctypes.c_void_p(self._screen))
        if not memdc:
            raise OSError("CreateCompatibleDC 失败")
        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self.width
        bmi.bmiHeader.biHeight = -self.height     # 负数 = 自上而下
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0           # BI_RGB
        bits = ctypes.c_void_p()
        hbmp = self._gdi.CreateDIBSection(
            ctypes.c_void_p(memdc), ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0
        )
        if not hbmp or not bits:
            raise OSError("CreateDIBSection 失败")
        if not self._gdi.SelectObject(ctypes.c_void_p(memdc), ctypes.c_void_p(hbmp)):
            raise OSError("SelectObject 失败")
        ptr = ctypes.cast(bits, ctypes.POINTER(ctypes.c_ubyte))
        array = np.ctypeslib.as_array(ptr, shape=(self.height * self.width * 4,))
        array = array.reshape(self.height, self.width, 4)
        return _Buffer(memdc, hbmp, bits, array)

    def acquire(self) -> Optional[np.ndarray]:
        """抓一帧到空闲缓冲区，返回零拷贝 BGRA 视图；没有空闲缓冲区时返回 None。"""
        if not self._free:
            self.dropped += 1
            return None
        buf = self._free.pop()
        ok = self._gdi.BitBlt(
            ctypes.c_void_p(buf.memdc), 0, 0, self.width, self.height,
            ctypes.c_void_p(self._screen), self.left, self.top, SRCCOPY,
        )
        if not ok:
            self._free.append(buf)
            raise OSError("BitBlt 失败")
        return buf.array

    def release(self, frame: np.ndarray) -> None:
        for buf in self._buffers:
            if buf.array is frame:
                self._free.append(buf)
                return
        # 不是本池的帧（例如兜底抓法），直接忽略

    def close(self) -> None:
        for buf in self._buffers:
            try:
                self._gdi.DeleteObject(ctypes.c_void_p(buf.hbmp))
            except Exception:
                pass
            try:
                self._gdi.DeleteDC(ctypes.c_void_p(buf.memdc))
            except Exception:
                pass
        self._buffers.clear()
        self._free.clear()
        try:
            if self._screen:
                self._user.ReleaseDC(None, ctypes.c_void_p(self._screen))
        except Exception:
            pass
        self._screen = None


class DxcamGrabber:
    """DXGI Desktop Duplication 抓帧器（首选）。仅在 Windows + dxcam 可用时生效。

    为什么还需要它：GDI 的 BitBlt 在 4K 上要 80–110 ms（实测 3840×2400 均值 82.7 ms），
    30 fps 的拍子是 33 ms，抓屏侧直接卡死在 12 fps 上下，怎么调编码器都没用。
    DXGI 桌面复制由显卡直接给出画面，4K 实测抓帧 19 ms、子区域 4 ms。

    **为什么自带一条线程**：dxcam 依赖 comtypes，`import dxcam` 会给当前线程初始化
    STA 套间；而 soundcard（系统声音环回）在同一个录制线程里会把 COM 初始化成 MTA，
    两者不能共存——实测报 `无法在设置线程模式后对其加以更改`（RPC_E_CHANGED_MODE），
    dxcam 直接建不出来，只能退回 GDI，4K 又只剩一半帧。所以这里把 dxcam 的导入、
    建相机、取帧全放进自己的线程（干净的 STA），录制线程只用请求/应答跟它握手。

    取帧方式：`grab(copy=False)` 拿内部视图，再拷进自己的缓冲池（零拷贝给编码线程用，
    和 GDI 那套一致）。画面没变化时 dxcam 返回 None——这不是丢帧，是「这一拍没有新画面」，
    时间轴按墙钟走，观众看到的就是静止画面，正好。

    坐标：dxcam 的 region 是「相对该输出左上角」的像素坐标，我们传进来的是桌面绝对坐标，
    所以要先按显示器原点平移。
    """

    name = "dxgi"

    def __init__(self, region: dict, count: int = 3):
        self.width = int(region["width"])
        self.height = int(region["height"])
        self.left = int(region["left"])
        self.top = int(region["top"])
        self.dropped = 0
        self._dxcam = None
        self._cam = None
        self._local = (0, 0, self.width, self.height)
        self._lock = threading.Lock()
        self._cv = threading.Condition(self._lock)
        self._pool: List[np.ndarray] = [
            np.empty((self.height, self.width, 4), dtype=np.uint8)
            for _ in range(max(2, count))
        ]
        self._free: List[np.ndarray] = list(self._pool)

        self._stop = threading.Event()
        self._ready = threading.Event()
        self._latest: Optional[np.ndarray] = None
        self._last: Optional[np.ndarray] = None   # 最近一帧的缓冲，静止画面时重复交付
        self._error: Optional[str] = None
        self._dead = False
        self._thread = threading.Thread(target=self._run, name="dxgi-grab", daemon=True)
        self._thread.start()
        if not self._ready.wait(6.0):
            raise OSError("DXGI 抓帧线程启动超时")
        if self._error:
            raise OSError(self._error)

    # ---- 显示器 / 输出匹配（只在抓帧线程里跑）----

    def _monitors(self) -> list:
        """[(hmonitor, DeviceName, x, y, w, h)]，物理像素，按枚举顺序。"""
        user32 = ctypes.windll.user32

        class MONITORINFOEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
                ("szDevice", wintypes.WCHAR * 32),
            ]

        out: list = []
        MonitorEnumProc = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.POINTER(wintypes.RECT), ctypes.c_double,
        )

        def _cb(hmon, _hdc, _rect, _data):
            info = MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(info)
            if user32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(info)):
                r = info.rcMonitor
                out.append((
                    hmon, info.szDevice, r.left, r.top,
                    r.right - r.left, r.bottom - r.top,
                ))
            return 1

        user32.EnumDisplayMonitors(None, None, MonitorEnumProc(_cb), 0)
        return out

    def _open(self) -> None:
        monitors = self._monitors()
        cx = self.left + self.width // 2
        cy = self.top + self.height // 2
        target = None
        for hmon, name, mx, my, mw, mh in monitors:
            if mx <= cx < mx + mw and my <= cy < my + mh:
                target = (hmon, name, mx, my, mw, mh)
                break
        if target is None and monitors:
            target = monitors[0]
        if target is None:
            raise OSError("没有找到显示器")

        hmon, name, mx, my, mw, mh = target
        # 只录该显示器范围内的部分（跨屏选择时另一块屏交给兜底抓帧，不在这里硬拼）
        left = max(0, self.left - mx)
        top = max(0, self.top - my)
        right = min(mw, left + self.width)
        bottom = min(mh, top + self.height)
        if right - left < 16 or bottom - top < 16:
            raise OSError("录制区域不在该显示器内")
        if (right - left) != self.width or (bottom - top) != self.height:
            raise OSError("录制区域跨出显示器边界，交给兜底抓帧")
        self._local = (left, top, right, bottom)

        # 找对应的 DXGI 输出：优先比显示器句柄（HMONITOR 两套 API 是同一个值），
        # 拿不到句柄退化比分辨率 + 主屏标记
        cam = None
        last_err = None
        for device_idx in range(4):
            stop = False
            for output_idx in range(8):
                try:
                    candidate = self._dxcam.create(
                        device_idx=device_idx, output_idx=output_idx, output_color="BGRA"
                    )
                except Exception as exc:  # noqa: BLE001
                    last_err = exc
                    stop = True        # 该设备没有更多输出了
                    break
                if candidate is None:
                    stop = True
                    break
                same = False
                out = getattr(candidate, "_output", None)
                cand_hmon = getattr(out, "hmonitor", None) if out is not None else None
                if cand_hmon is not None:
                    same = int(cand_hmon) == int(hmon)
                elif (len(monitors) == 1
                      and candidate.width == mw and candidate.height == mh):
                    same = True
                if same:
                    cam = candidate
                    break
                try:
                    candidate.release()
                except Exception:
                    pass
            if cam is not None or stop:
                break
        if cam is None:
            raise OSError(f"DXGI 输出匹配失败（{name}）：{last_err}")
        self._cam = cam

    # ---- 抓帧线程 ----

    def _run(self) -> None:
        try:
            import dxcam          # 在本线程导入 → comtypes 把本线程初始化成 STA
            self._dxcam = dxcam
            self._open()
        except Exception as exc:  # noqa: BLE001
            self._error = f"{type(exc).__name__}: {exc}"
            self._ready.set()
            return
        self._ready.set()

        # 自由奔跑：不等录制线程来要，按显卡能给多快就取多快，只保留「最新那一帧」。
        # 这样录制线程每次 acquire 只花一次拷贝（约 1–2 ms），不再承担抓帧耗时。
        import time as _t

        while not self._stop.is_set():
            # 手上还有一帧没人取就先别抓，免得白抓一堆（4K 每帧 37 MB，很吃内存带宽）
            with self._cv:
                pending = self._latest is not None
            if pending:
                _t.sleep(0.002)
                continue
            try:
                view = self._cam.grab(region=self._local, copy=False)
            except Exception as exc:  # noqa: BLE001
                self._error = f"{type(exc).__name__}: {exc}"
                self.dropped += 1
                _t.sleep(0.01)
                continue
            fresh = (view is not None
                     and view.shape[0] == self.height and view.shape[1] == self.width)
            with self._cv:
                buf = None
                if fresh:
                    buf = self._free.pop() if self._free else None
                    if buf is None:
                        self.dropped += 1
                    else:
                        np.copyto(buf, view)
                        # 手上还压着一帧没人取，直接换成新的（宁可跳一帧也不要拖时间轴）
                        if self._latest is not None:
                            self._free.append(self._latest)
                        self._latest = buf
                        self._last = buf
                        self._cv.notify_all()
                elif self._latest is None and self._last is not None \
                        and any(b is self._last for b in self._free):
                    # 画面没变化：dxcam 返回 None，把上一帧再交付一次，静止画面照样有帧
                    self._free = [b for b in self._free if b is not self._last]
                    self._latest = self._last
                    self._cv.notify_all()
            if not fresh:
                _t.sleep(0.002)

        if self._cam is not None:
            try:
                self._cam.release()
            except Exception:
                pass
            self._cam = None

    # ---- 录制线程这边只取最新帧 ----

    def acquire(self) -> Optional[np.ndarray]:
        if self._dead:
            return None
        with self._cv:
            if self._latest is None:
                self._cv.wait(0.05)
            frame, self._latest = self._latest, None
        return frame

    def release(self, frame: np.ndarray) -> None:
        if frame is None:
            return
        with self._cv:
            for buf in self._pool:
                if buf is frame:
                    self._free.append(buf)
                    return

    def close(self) -> None:
        self._stop.set()
        with self._cv:
            self._cv.notify_all()
        self._thread.join(timeout=2.0)
        with self._cv:
            self._latest = None
            self._last = None
            self._pool.clear()
            self._free.clear()


class MssGrabber:
    """兜底：mss。非 Windows、或 GDI 路径初始化失败时用。"""

    name = "mss"

    def __init__(self, region: dict):
        import mss

        self.region = {
            "left": int(region["left"]), "top": int(region["top"]),
            "width": int(region["width"]), "height": int(region["height"]),
        }
        self.dropped = 0
        self._sct = mss.mss()

    def acquire(self) -> Optional[np.ndarray]:
        shot = self._sct.grab(self.region)
        return np.asarray(shot)

    def release(self, frame: np.ndarray) -> None:
        return

    def close(self) -> None:
        try:
            self._sct.close()
        except Exception:
            pass


LAST_ERRORS: dict = {}


def make_grabber(region: dict, prefer: str = "dxgi"):
    """优先 DXGI 桌面复制，失败退自建 GDI，再失败退 mss。

    每一次回落的失败原因都记进 `LAST_ERRORS`，录制日志里会带出来——
    否则用户只知道「卡」，不知道是显卡复制不可用还是别的原因。
    """
    LAST_ERRORS.clear()
    if prefer == "dxgi":
        for attempt in range(2):
            try:
                return DxcamGrabber(region)
            except Exception as exc:  # noqa: BLE001
                LAST_ERRORS["dxgi"] = f"{type(exc).__name__}: {exc}"
                if attempt == 0:
                    # 偶发失败（别的进程刚占过桌面复制）重试一次就好
                    import time as _t
                    _t.sleep(0.15)
    try:
        return GdiGrabber(region)
    except Exception as exc:  # noqa: BLE001
        LAST_ERRORS["gdi"] = f"{type(exc).__name__}: {exc}"
    return MssGrabber(region)

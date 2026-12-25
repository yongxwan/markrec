"""Windows 抓屏：自建 GDI 抓帧器（默认），mss 作兜底。

为什么不用 mss：
1. **每帧都带 `CAPTUREBLT`**。这个标志让 BitBlt 连同分层窗口（layered window）
   一起合成——我们的标注覆盖层、光标光晕浮窗、各种置顶工具都是分层的，
   于是 4K 下 DWM 每次都要走一遍全屏合成。实测 3840×2400 上单帧要 110 ms 左右，
   15 fps 最多抓到 8.7 fps，掉帧就是这么来的。我们本来就把标注自己合成进帧里、
   覆盖层还用 `WDA_EXCLUDEFROMCAPTURE` 排除了，根本不需要 CAPTUREBLT。
2. **每帧重建 DIB 并拷两份**：mss 的 `grab()` 先 `DeleteObject` 再 `CreateDIBSection`，
   然后把整块像素拷进一个 `bytearray` 返回；我们再 `np.asarray` 拷一次。
   4K 一帧 37 MB，两趟多出来的 memcpy 就有几十 MB。

这里改成：一个 DIB 缓冲区池（默认 3 块）复用，BitBlt 直接画进缓冲区，
numpy 视图零拷贝贴在那块内存上；缓冲区被编码线程占着时，抓帧线程拿不到就丢这一拍。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from typing import List, Optional

import numpy as np

SRCCOPY = 0x00CC0020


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


def make_grabber(region: dict, prefer_gdi: bool = True):
    """优先自建 GDI 抓帧器，失败退 mss。"""
    if prefer_gdi:
        try:
            return GdiGrabber(region)
        except Exception:
            pass
    return MssGrabber(region)

"""Win32 薄封装：窗口枚举、PrintWindow 抓窗口、滚轮注入、覆盖层抓屏排除。

只依赖 ctypes，不引入 pywin32，避免给开源项目加装包负担。
非 Windows 平台全部降级为 no-op，方便在 CI 的 Linux 上跑单元测试。
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from dataclasses import dataclass
from typing import TYPE_CHECKING, List, Optional

if TYPE_CHECKING:      # 只有抓窗口那几条路要用 PIL，别拖慢启动
    from PIL import Image

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:  # pragma: no cover - 平台分支
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

    user32.GetWindowDC.restype = wintypes.HDC
    user32.GetWindowDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]

GA_ROOT = 2
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
PW_RENDERFULLCONTENT = 0x2
WDA_EXCLUDEFROMCAPTURE = 0x11


@dataclass
class WindowHandle:
    hwnd: int
    title: str
    rect: tuple  # (left, top, right, bottom) 物理像素


# ---------------------------------------------------------------- 窗口枚举
def _window_rect(hwnd: int) -> tuple:
    """优先用 DWM 的可见边框，避免 Win10/11 的 8px 透明阴影边。"""
    rect = wintypes.RECT()
    if dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd),
        DWMWA_EXTENDED_FRAME_BOUNDS,
        ctypes.byref(rect),
        ctypes.sizeof(rect),
    ) == 0 and rect.right > rect.left:
        return (rect.left, rect.top, rect.right, rect.bottom)
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    return (rect.left, rect.top, rect.right, rect.bottom)


def _is_cloaked(hwnd: int) -> bool:
    value = wintypes.DWORD(0)
    ok = dwmapi.DwmGetWindowAttribute(
        wintypes.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value)
    )
    return ok == 0 and value.value != 0


_SKIP_CLASSES = {
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow", "ApplicationFrameWindow_Hidden",
}


def enumerate_windows() -> List[WindowHandle]:
    """按 Z 序（最上层的在前）返回可见、有标题的顶层窗口。"""
    if not IS_WINDOWS:
        return []
    found: List[WindowHandle] = []
    EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd, _lparam):  # noqa: ANN001
        try:
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                return True
            ex_style = user32.GetWindowLongW(hwnd, -20)
            if ex_style & 0x00000080:  # WS_EX_TOOLWINDOW
                return True
            buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, buf, 256)
            if buf.value in _SKIP_CLASSES:
                return True
            if _is_cloaked(hwnd):
                return True
            left, top, right, bottom = _window_rect(int(hwnd))
            if right - left < 40 or bottom - top < 40:
                return True
            title = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, title, length + 1)
            found.append(WindowHandle(int(hwnd), title.value, (left, top, right, bottom)))
        except Exception:
            pass
        return True

    user32.EnumWindows(EnumProc(_cb), 0)
    return found


def window_at(x: int, y: int) -> Optional[WindowHandle]:
    """取物理坐标点下方的顶层窗口（同一 Z 序里的最上层）。"""
    if not IS_WINDOWS:
        return None
    topmost = None
    for win in enumerate_windows():
        left, top, right, bottom = win.rect
        if left <= x < right and top <= y < bottom:
            topmost = win
            break
    return topmost


def window_under_cursor_root(x: int, y: int) -> Optional[int]:
    """WindowFromPoint + GetAncestor，用于 hover 时快速定位（比枚举整表快）。"""
    if not IS_WINDOWS:
        return None
    hwnd = user32.WindowFromPoint(wintypes.POINT(x, y))
    if not hwnd:
        return None
    root = user32.GetAncestor(hwnd, GA_ROOT)
    return int(root) if root else int(hwnd)


def window_title(hwnd: int) -> str:
    if not IS_WINDOWS:
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def capture_window(hwnd: int) -> "Optional[Image.Image]":
    """PrintWindow 抓窗口完整画面（被遮挡也正确），失败返回 None 让上层退回截屏裁剪。"""
    if not IS_WINDOWS:
        return None
    from PIL import Image

    rect = _window_rect(hwnd)
    width, height = rect[2] - rect[0], rect[3] - rect[1]
    if width <= 0 or height <= 0:
        return None

    hdc_window = user32.GetWindowDC(wintypes.HWND(hwnd))
    hdc_mem = gdi32.CreateCompatibleDC(hdc_window)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_window, width, height)
    old = gdi32.SelectObject(hdc_mem, hbmp)
    try:
        ok = user32.PrintWindow(wintypes.HWND(hwnd), hdc_mem, PW_RENDERFULLCONTENT)
        if not ok:
            return None

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        header = BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        header.biWidth = width
        header.biHeight = -height  # 负数 = 自上而下
        header.biPlanes = 1
        header.biBitCount = 32
        header.biCompression = 0  # BI_RGB

        buffer = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(hdc_mem, hbmp, 0, height, buffer, ctypes.byref(header), 0)
        image = Image.frombuffer("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1)
        return image.convert("RGB")
    finally:
        gdi32.SelectObject(hdc_mem, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(wintypes.HWND(hwnd), hdc_window)


# ---------------------------------------------------------------- 输入注入
if IS_WINDOWS:  # pragma: no cover - 平台分支
    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("union", _INPUTUNION)]

    INPUT_MOUSE = 0
    MOUSEEVENTF_WHEEL = 0x0800
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]


def focus_at(x: int, y: int) -> bool:
    """把 (x, y) 所在的顶层窗口提到前台。

    滚轮事件只发给光标下的窗口，而有些应用（尤其浏览器里的内嵌框架）
    在窗口没有焦点时会直接忽略滚轮，所以先点一下「激活」这一步很关键。
    """
    if not IS_WINDOWS:
        return False
    try:
        hwnd = window_under_cursor_root(int(x), int(y))
        if not hwnd:
            return False
        return bool(user32.SetForegroundWindow(wintypes.HWND(hwnd)))
    except Exception:
        return False


def scroll_at(x: int, y: int, notches: int = -3) -> None:
    """在指定物理坐标滚轮：负值向下。

    用 SendInput 而不是老的 mouse_event：后者在部分 UWP / Chromium 窗口里会被吞掉。
    """
    if not IS_WINDOWS:
        return
    user32.SetCursorPos(int(x), int(y))
    event = _INPUT(type=INPUT_MOUSE)
    event.union.mi = _MOUSEINPUT(0, 0, int(notches * 120), MOUSEEVENTF_WHEEL, 0, 0)
    user32.SendInput(1, ctypes.byref(event), ctypes.sizeof(_INPUT))


def cursor_pos() -> tuple:
    if not IS_WINDOWS:
        return (0, 0)
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return (point.x, point.y)


# ---------------------------------------------------------------- 覆盖层
def exclude_from_capture(hwnd: int) -> bool:
    """把窗口排除出屏幕截取，避免「屏幕上画的 + 合成进去的」出现两份。"""
    if not IS_WINDOWS:
        return False
    try:
        return bool(user32.SetWindowDisplayAffinity(wintypes.HWND(hwnd), WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        return False

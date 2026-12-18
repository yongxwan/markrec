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
    # 句柄是指针：不声明 argtypes 时 ctypes 会按 C int 传，句柄值一大就 OverflowError
    # （表现是「抓某些窗口时闪退」）。GetDIBits 的位图句柄也要按指针传。
    gdi32.GetDIBits.restype = ctypes.c_int
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.UINT,
    ]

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


def window_info(hwnd: int) -> Optional[WindowHandle]:
    """只查一个句柄的标题和矩形；窗口没了返回 None（悬停探测用，比整表枚举快两个数量级）。"""
    if not IS_WINDOWS or not hwnd:
        return None
    try:
        if not user32.IsWindow(wintypes.HWND(hwnd)) or not user32.IsWindowVisible(
            wintypes.HWND(hwnd)
        ):
            return None
        left, top, right, bottom = _window_rect(hwnd)
        if right - left < 8 or bottom - top < 8:
            return None
        return WindowHandle(hwnd, window_title(hwnd), (left, top, right, bottom))
    except Exception:
        return None


def window_title(hwnd: int) -> str:
    if not IS_WINDOWS:
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _print_window_bitmap(hwnd: int, width: int, height: int, flags: int):
    """把窗口整块画进一张 width×height 的位图，返回 PIL RGB；失败返回 None。"""
    from PIL import Image

    hdc_window = user32.GetWindowDC(wintypes.HWND(hwnd))
    if not hdc_window:
        return None
    hdc_mem = gdi32.CreateCompatibleDC(hdc_window)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_window, width, height)
    old = gdi32.SelectObject(hdc_mem, hbmp)
    try:
        if not user32.PrintWindow(wintypes.HWND(hwnd), hdc_mem, flags):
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
        if not gdi32.GetDIBits(hdc_mem, hbmp, 0, height, buffer, ctypes.byref(header), 0):
            return None
        image = Image.frombuffer("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1)
        return image.convert("RGB")
    except Exception:
        return None
    finally:
        gdi32.SelectObject(hdc_mem, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(wintypes.HWND(hwnd), hdc_window)


def _trim_pure_black(image: "Image.Image"):
    """裁掉四周纯黑的填充边（PrintWindow 只画了一部分时留下的黑边）。

    很多老程序是 DPI 不感知的：在 200%/250% 缩放下 PrintWindow 只按「96 DPI 的
    逻辑尺寸」把内容画在左上角，右边和下边留一大片纯黑 —— 这就是「窗口截图里有
    大片黑色区域」的来源。这里把纯黑边裁掉，并把内容放大回窗口物理尺寸。

    只在黑边「够纯、够规整」时才动手，避免把深色界面本身当填充裁掉。
    """
    import numpy as np
    from PIL import Image

    arr = np.asarray(image.convert("L"))
    dark = arr < 8
    if not dark.any():
        return image
    height, width = arr.shape
    rows = np.where((~dark).any(axis=1))[0]
    cols = np.where((~dark).any(axis=0))[0]
    if len(rows) == 0 or len(cols) == 0:
        return image
    top, bottom = int(rows[0]), int(rows[-1]) + 1
    left, right = int(cols[0]), int(cols[-1]) + 1
    content_h, content_w = bottom - top, right - left
    # 内容太小 = 多半是 PrintWindow 没画出来（不是黑边填充），交给调用方退回截屏
    if content_h < height * 0.25 or content_w < width * 0.25:
        return image
    if (top, bottom, left, right) == (0, height, 0, width):
        return image
    # 内容必须贴着左上角（DPI 虚拟化的典型形态），否则不动
    if top > 8 or left > 8:
        return image
    # 黑边必须几乎纯黑，否则是深色界面本身
    if bottom < height:
        pad = arr[bottom:, :]
        if (pad < 8).mean() < 0.985:
            return image
    if right < width:
        pad = arr[:, right:]
        if (pad < 8).mean() < 0.985:
            return image
    cropped = image.crop((left, top, right, bottom))
    # 只差几条边（窗口阴影）就直接裁掉；差得多说明是 DPI 虚拟化，放大回窗口物理尺寸
    if content_w >= width * 0.92 and content_h >= height * 0.92:
        return cropped
    return cropped.resize((width, height), Image.LANCZOS)


def _grab_screen_rect(rect: tuple) -> "Optional[Image.Image]":
    """按屏幕物理像素抓一块（DWM 可见边框内就是用户看到的那块画面）。

    这是截窗口的首选路径，和 FastStone 的做法一样：直接抓屏幕，圆角、边框、
    阴影一次到位，不用去猜 PrintWindow 的透明边和黑边（之前「高亮的是整个窗口、
    截出来却小一圈、右边还有黑边」就是猜错了边距）。
    """
    left, top, right, bottom = (int(v) for v in rect)
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        return None
    try:
        import numpy as np

        import mss
        from PIL import Image

        with mss.mss() as sct:
            shot = sct.grab({"left": left, "top": top, "width": width, "height": height})
            arr = np.asarray(shot)
        return Image.fromarray(np.ascontiguousarray(arr[:, :, 2::-1]), "RGB")
    except Exception:
        return None


def _usable_shot(image: "Optional[Image.Image]") -> bool:
    """画面可用：不是一大片纯黑，也不是一片死白（多半抓到了错误的位置）。"""
    if image is None or image.width < 8 or image.height < 8:
        return False
    try:
        import numpy as np

        gray = np.asarray(image.convert("L"))
        if float((gray < 8).mean()) > 0.45:
            return False
        if float(gray.std()) < 2.0:
            return False
        return True
    except Exception:
        return True


def capture_window(hwnd: int) -> "Optional[Image.Image]":
    """抓窗口完整画面；抓不到返回 None 让上层退回截屏裁剪。

    两条路：
    1. 窗口就在最前面（点选窗口时基本都是这种情况）→ 直接按 DWM 可见边框抓屏幕，
       结果和用户看到的窗口一模一样，尺寸也一致；
    2. 窗口被挡住 / 最小化 / 抓屏幕失败 → 退回 PrintWindow（能拿到未遮挡的内容），
       再按可见边框裁掉透明阴影边、必要时裁掉黑边填充。
    """
    if not IS_WINDOWS:
        return None
 
    frame = _window_rect(hwnd)                    # DWM 可见边框（物理像素）
    if frame[2] > frame[0] and frame[3] > frame[1]:
        cx, cy = (frame[0] + frame[2]) // 2, (frame[1] + frame[3]) // 2
        try:
            top = window_at(cx, cy)
        except Exception:
            top = None
        if top is not None and top.hwnd == hwnd:
            shot = _grab_screen_rect(frame)
            if _usable_shot(shot):
                return shot

    raw = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(raw))
    raw_w, raw_h = raw.right - raw.left, raw.bottom - raw.top
    frame_w, frame_h = frame[2] - frame[0], frame[3] - frame[1]
    if raw_w <= 0 or raw_h <= 0:
        return None
    if frame_w <= 0 or frame_h <= 0:
        frame = (raw.left, raw.top, raw.right, raw.bottom)
        frame_w, frame_h = raw_w, raw_h

    best = None
    for flags in (PW_RENDERFULLCONTENT, 0):
        image = _print_window_bitmap(hwnd, raw_w, raw_h, flags)
        if image is None:
            continue
        dx, dy = frame[0] - raw.left, frame[1] - raw.top
        box = (
            max(0, dx),
            max(0, dy),
            min(raw_w, dx + frame_w),
            min(raw_h, dy + frame_h),
        )
        if box[2] - box[0] > 0 and box[3] - box[1] > 0:
            image = image.crop(box)
        image = _trim_pure_black(image)
        if best is None:
            best = image
        # 纯黑占比太大 = 只画出了标题栏之类，换下一种画法再试
        try:
            import numpy as np

            if float((np.asarray(image.convert("L")) < 8).mean()) < 0.45:
                return image
        except Exception:
            return image
    return best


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


# ---------------------------------------------------------------- 置顶
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
HWND_TOPMOST = -1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
SWP_NOOWNERZORDER, SWP_SHOWWINDOW = 0x0200, 0x0040


def is_topmost(hwnd: int) -> bool:
    if not IS_WINDOWS:
        return True
    try:
        style = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE) & 0xFFFFFFFF
        return bool(style & WS_EX_TOPMOST)
    except Exception:
        return True


def enforce_topmost(hwnd: int, activate: bool = False) -> bool:
    """把窗口重新钉到最顶层。

    为什么需要它：`Qt.WindowStaysOnTopHint` 只在建窗那一刻设一次 WS_EX_TOPMOST，
    之后别的程序（安装器、部分 UWP 应用、切换分辨率/全屏的程序）可能把我们的窗口
    挤下去，而且 Qt 不会自己修回来——用户看到的就是「胶囊被别的窗口盖住了」。
    """
    if not IS_WINDOWS:
        return False
    try:
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOOWNERZORDER
        if not activate:
            flags |= SWP_NOACTIVATE
        return bool(
            user32.SetWindowPos(
                wintypes.HWND(hwnd), wintypes.HWND(HWND_TOPMOST), 0, 0, 0, 0, flags
            )
        )
    except Exception:
        return False

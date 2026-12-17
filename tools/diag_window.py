"""诊断「窗口截图出现大片黑色区域」：对比 DWM 边框 / GetWindowRect / PrintWindow 裁剪。

用法：python tools\\diag_window.py [hwnd]
不带参数时列出可见窗口并逐个试抓，报告黑边占比。
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from markrec import win32  # noqa: E402

OUT = Path(r"C:\Users\admin\AppData\Local\Temp\markrec-win")
OUT.mkdir(parents=True, exist_ok=True)

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
PW_RENDERFULLCONTENT = 0x2

try:  # 和正式程序一样按物理像素取坐标，否则本进程被 DPI 虚拟化，尺寸对不上
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def raw_rect(hwnd):
    r = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def print_window(hwnd, width, height):
    hdc = user32.GetWindowDC(wintypes.HWND(hwnd))
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, width, height)
    old = gdi32.SelectObject(mem, bmp)
    try:
        ok = user32.PrintWindow(wintypes.HWND(hwnd), mem, PW_RENDERFULLCONTENT)
        if not ok:
            return None

        class BIH(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        h = BIH()
        h.biSize = ctypes.sizeof(BIH)
        h.biWidth = width
        h.biHeight = -height
        h.biPlanes = 1
        h.biBitCount = 32
        buf = ctypes.create_string_buffer(width * height * 4)
        gdi32.GetDIBits(mem, bmp, 0, height, buf, ctypes.byref(h), 0)
        return Image.frombuffer("RGBA", (width, height), buf, "raw", "BGRA", 0, 1).convert("RGB")
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(wintypes.HWND(hwnd), hdc)


def black_stats(img: Image.Image) -> str:
    arr = np.asarray(img.convert("L"))
    dark = arr < 12
    h, w = arr.shape
    edge = 20
    strips = {
        "top": dark[:edge].mean(),
        "bottom": dark[-edge:].mean(),
        "left": dark[:, :edge].mean(),
        "right": dark[:, -edge:].mean(),
    }
    total = dark.mean()
    # 内容包围盒（非纯黑）
    rows = np.where((~dark).any(axis=1))[0]
    cols = np.where((~dark).any(axis=0))[0]
    bbox = (int(cols[0]), int(rows[0]), int(cols[-1]), int(rows[-1])) if len(rows) and len(cols) else None
    return (f"{w}x{h} 黑占比={total:.3f} " +
            " ".join(f"{k}={v:.2f}" for k, v in strips.items()) + f" 内容bbox={bbox}")


def main() -> None:
    if len(sys.argv) > 1:
        targets = [int(sys.argv[1])]
    else:
        wins = [w for w in win32.enumerate_windows() if 200 < w.rect[2] - w.rect[0] < 1800]
        targets = [w.hwnd for w in wins[:6]]

    for hwnd in targets:
        title = win32.window_title(hwnd)
        raw = raw_rect(hwnd)
        dwm = win32._window_rect(hwnd)
        rw, rh = raw[2] - raw[0], raw[3] - raw[1]
        dw, dh = dwm[2] - dwm[0], dwm[3] - dwm[1]
        print(f"\n=== hwnd={hwnd} {title[:40]!r}")
        print(f"GetWindowRect {rw}x{rh}  DWM {dw}x{dh}  offset=({dwm[0]-raw[0]},{dwm[1]-raw[1]})")

        a = win32.capture_window(hwnd)
        if a is not None:
            print("  A 现行(DWM尺寸+PrintWindow):", black_stats(a))
            a.save(OUT / f"A_{hwnd}.png")

        b = print_window(hwnd, rw, rh)
        if b is not None:
            print("  B 全窗口尺寸+PrintWindow     :", black_stats(b))
            b.save(OUT / f"B_{hwnd}.png")
            dx, dy = dwm[0] - raw[0], dwm[1] - raw[1]
            c = b.crop((dx, dy, dx + dw, dy + dh))
            print("  C B 按 DWM 偏移裁切          :", black_stats(c))
            c.save(OUT / f"C_{hwnd}.png")

        d = print_window(hwnd, dw, dh)
        if d is not None:
            print("  D DWM尺寸+PrintWindow(重复验证):", black_stats(d))


if __name__ == "__main__":
    main()

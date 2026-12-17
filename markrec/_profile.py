"""启动计时小工具：只有设了 MARKREC_PROFILE=1 才写日志，平时是空转。

日志落在 %TEMP%\\markrec-startup.log，记「自 Python 首行」的毫秒数，
另外第一行会带上「自进程创建」（双击到 Python 起来）那一段。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from . import __version__

ENABLED = bool(os.environ.get("MARKREC_PROFILE"))
_start = time.perf_counter()
_process_start: float | None = None


def process_started_at() -> float | None:
    """本进程的创建时间（Unix 秒），拿不到就返回 None。"""
    global _process_start
    if _process_start is not None:
        return _process_start
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.GetProcessTimes.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
        ]
        created, exited, kernel, user = (
            wintypes.FILETIME(),
            wintypes.FILETIME(),
            wintypes.FILETIME(),
            wintypes.FILETIME(),
        )
        if not kernel32.GetProcessTimes(
            kernel32.GetCurrentProcess(),
            ctypes.byref(created),
            ctypes.byref(exited),
            ctypes.byref(kernel),
            ctypes.byref(user),
        ):
            return None
        _process_start = (
            ((created.dwHighDateTime << 32) | created.dwLowDateTime) / 1e7 - 11644473600
        )
        return _process_start
    except Exception:  # noqa: BLE001
        return None


def mark(label: str) -> None:
    if not ENABLED:
        return
    try:
        now = time.time()
        lines = [f"v{__version__} {time.strftime('%H:%M:%S')} {label}"]
        started = process_started_at()
        if started:
            lines.append(f"  自进程创建 +{int((now - started) * 1000)} ms")
        lines.append(f"  自 Python 首行 +{int((time.perf_counter() - _start) * 1000)} ms")
        with open(
            Path(os.environ.get("TEMP", ".")) / "markrec-startup.log", "a", encoding="utf-8"
        ) as fp:
            fp.write("\n".join(lines) + "\n")
    except Exception:  # noqa: BLE001
        pass

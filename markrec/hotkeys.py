"""全局热键：直接用 Windows RegisterHotKey，无第三方依赖。

为什么不用 `keyboard` 包：它没被打进安装包时 `install()` 会静默返回 False，
于是界面上写着「F7 画笔」但按下去毫无反应（v0.3.2 的真实 bug）。
RegisterHotKey 是系统 API，免管理员权限，焦点在任何程序里都能收到。

用法分两种：
- `install(bridge)`：F7/F8/F9，只在录制期间注册，停止即注销（F7 在 Word 里是拼写检查）；
- `install_key(action, key, callback)`：临时单个热键，例如滚动截图期间的 Esc。
"""

from __future__ import annotations

import ctypes
import os
import threading
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, Signal

MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_APP = 0x8000
_WM_CLOSE = WM_APP + 1

# 虚拟键码
VK = {
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "esc": 0x1B,
}

KEY_LABELS = {"pen": "F7", "screenshot": "F8", "toggle": "F9", "escape": "Esc"}
DEFAULT_KEYS: Dict[str, str] = {"pen": "f7", "screenshot": "f8", "toggle": "f9"}

if os.name == "nt":
    from ctypes import wintypes

    class _MSG(ctypes.Structure):
        _fields_ = [
            ("hWnd", wintypes.HWND),
            ("message", wintypes.UINT),
            ("wParam", wintypes.WPARAM),
            ("lParam", wintypes.LPARAM),
            ("time", wintypes.DWORD),
            ("pt", wintypes.POINT),
        ]


class HotkeyBridge(QObject):
    """三个动作的信号出口；由 UI 侧连接。"""

    penRequested = Signal()
    screenshotRequested = Signal()
    toggleRequested = Signal()


class _Pump(threading.Thread):
    """独占一个线程跑消息循环：RegisterHotKey 的注册/注销必须同线程。"""

    def __init__(self, bindings: List[Tuple[int, str, int]], callbacks: Dict[str, Callable]):
        super().__init__(daemon=True, name="markrec-hotkeys")
        self._bindings = bindings          # [(hotkey_id, action, vk)]
        self._callbacks = callbacks
        self._thread_id: Optional[int] = None
        self._ready = threading.Event()
        self._failed: List[str] = []
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    # ---------- 生命周期 ----------
    def run(self) -> None:  # noqa: D401
        self._user32.RegisterHotKey.argtypes = [
            wintypes.HWND,
            ctypes.c_int,
            wintypes.UINT,
            wintypes.UINT,
        ]
        self._kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        self._thread_id = int(self._kernel32.GetCurrentThreadId())

        registered: List[int] = []
        for hotkey_id, action, vk in self._bindings:
            if self._user32.RegisterHotKey(None, hotkey_id, MOD_NOREPEAT, vk):
                registered.append(hotkey_id)
            else:
                self._failed.append(action)
        self._ready.set()

        msg = _MSG()
        while True:
            got = self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if got <= 0:
                break
            if msg.message == WM_HOTKEY:
                action = next(
                    (a for i, a, _ in self._bindings if i == int(msg.wParam)), None
                )
                callback = self._callbacks.get(action) if action else None
                if callback is not None:
                    try:
                        callback()
                    except Exception:
                        pass
            elif msg.message == _WM_CLOSE:
                for hotkey_id in registered:
                    self._user32.UnregisterHotKey(None, hotkey_id)
                registered.clear()
                break
        self._ready.set()

    def wait_ready(self, timeout: float = 1.0) -> List[str]:
        self._ready.wait(timeout)
        return list(self._failed)

    def close(self) -> None:
        if self._thread_id:
            self._user32.PostThreadMessageW(int(self._thread_id), _WM_CLOSE, 0, 0)
        self.join(timeout=1.0)


_MUTEX = threading.Lock()
_PUMP: Optional[_Pump] = None
_EXTRA_PUMP: Optional[_Pump] = None


def install(bridge: HotkeyBridge) -> bool:
    """注册 F7/F8/F9；返回是否三个都成功。"""
    if os.name != "nt":
        return False
    global _PUMP
    callbacks = {
        "pen": bridge.penRequested.emit,
        "screenshot": bridge.screenshotRequested.emit,
        "toggle": bridge.toggleRequested.emit,
    }
    bindings = [
        (0xB000 + i, action, VK[DEFAULT_KEYS[action]])
        for i, action in enumerate(("pen", "screenshot", "toggle"))
    ]
    with _MUTEX:
        if _PUMP is not None:
            uninstall()
        pump = _Pump(bindings, callbacks)
        pump.start()
        failed = pump.wait_ready()
        if len(failed) == len(bindings):
            pump.close()
            return False
        _PUMP = pump
        return not failed


def install_key(action: str, key: str, callback: Callable) -> bool:
    """临时占用一个键（例如滚动截图期间的 Esc）；失败返回 False，调用方给替代入口。"""
    if os.name != "nt":
        return False
    vk = VK.get(key)
    if vk is None:
        return False
    global _EXTRA_PUMP
    with _MUTEX:
        if _EXTRA_PUMP is not None:
            uninstall_key()
        pump = _Pump([(0xB100, action, vk)], {action: callback})
        pump.start()
        failed = pump.wait_ready()
        if failed:
            pump.close()
            return False
        _EXTRA_PUMP = pump
        return True


def uninstall_key() -> None:
    global _EXTRA_PUMP
    with _MUTEX:
        if _EXTRA_PUMP is not None:
            _EXTRA_PUMP.close()
            _EXTRA_PUMP = None


def uninstall() -> None:
    global _PUMP
    with _MUTEX:
        if _PUMP is not None:
            _PUMP.close()
            _PUMP = None

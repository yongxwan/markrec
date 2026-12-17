"""崩溃可见化：任何未捕获异常 / 原生崩溃都写进日志，而不是让窗口无声消失。

Windows 上 `--windowed` 的 PyInstaller 程序没有控制台，Python 抛出的异常、线程里的异常、
Qt 槽函数里抛出的异常，全都没有地方显示，用户看到的就是「点一下，软件没了」。
这里做三件事：

1. `faulthandler` 把原生崩溃（访问违例、栈溢出）的调用栈写进 `%LOCALAPPDATA%\\MarkRec\\crash.log`
2. `sys.excepthook` 记下主线程未捕获异常（PySide6 下通常直接 abort）
3. `threading.excepthook` 记下录制线程、音频线程里的异常

日志路径可用环境变量 `MARKREC_LOG_DIR` 覆盖，便于测试。
"""

from __future__ import annotations

import os
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

_installed = False


def log_dir() -> Path:
    override = os.environ.get("MARKREC_LOG_DIR", "").strip()
    if override:
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "MarkRec"
    else:
        base = Path.home() / ".config" / "MarkRec"
    try:
        base.mkdir(parents=True, exist_ok=True)
    except Exception:  # noqa: BLE001
        base = Path(os.environ.get("TEMP") or ".")  # type: ignore[assignment]
    return base


def crash_log_path() -> Path:
    return log_dir() / "crash.log"


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(text: str) -> None:
    """往 crash.log 追加一行（失败也绝不抛，日志不能成为新的崩溃源）。"""
    try:
        with open(crash_log_path(), "a", encoding="utf-8") as fh:
            fh.write(f"[{_stamp()}] {text}\n")
    except Exception:  # noqa: BLE001
        pass


def _hook(exc_type, exc_value, exc_tb) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_tb)
        return
    log("未捕获异常:\n" + "".join(traceback.format_exception(exc_type, exc_value, exc_tb)))


def _thread_hook(args) -> None:
    if args.exc_type is SystemExit:
        return
    text = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
    log(f"线程 {getattr(args.thread, 'name', '?')} 里的未捕获异常:\n{text}")


def install() -> None:
    """在创建 QApplication 之前调用。"""
    global _installed
    if _installed:
        return
    _installed = True
    try:
        import faulthandler

        fh = open(crash_log_path(), "a", encoding="utf-8")  # noqa: SIM115  进程生命周期内不关
        faulthandler.enable(file=fh, all_threads=True)
        fh.write(f"\n[{_stamp()}] ---- MarkRec 启动 pid={os.getpid()} ----\n")
        fh.flush()
    except Exception:  # noqa: BLE001
        pass
    sys.excepthook = _hook
    threading.excepthook = _thread_hook
    log("MarkRec 启动")

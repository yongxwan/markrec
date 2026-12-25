"""应用入口：只有一条悬浮工具条，没有主窗口。

启动速度是被专门照顾过的：这里的模块级导入只有 Qt；numpy / PIL / mss / sounddevice /
ffmpeg 探测这些几十 MB 的东西都推迟到真正用到时（或在这条工具条已经画出来之后
的后台预热里）才加载，所以从双击到看见胶囊的时间基本只剩 Qt 自己初始化的功夫。

排查启动慢：设环境变量 MARKREC_PROFILE=1，会在 %TEMP%\\markrec-startup.log 里
写下「进程创建 → Python 起来 → 窗口出现」各段的毫秒数。
"""

from __future__ import annotations

import os
import sys
import time
import traceback
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication

from . import APP_NAME, theme
from ._profile import mark as _mark

ASSETS = Path(__file__).resolve().parent / "assets"

# 工具条画出来之后再慢慢预热，让第一次点按钮不用等导入
_PRELOAD = (
    "markrec.recorder",
    "markrec.editor",
    "markrec.capture.scroller",
    "markrec.settings_dialog",
    "markrec.ui.record_setup",
)


def _preload() -> None:
    import importlib

    for name in _PRELOAD:
        try:
            importlib.import_module(name)
        except Exception:  # noqa: BLE001
            pass
    _mark("预热完成")


def _selftest(toolbar) -> None:
    """开发用：MARKREC_SELFTEST=record 时自动走一遍开录 → 录 3 秒 → 停止 → 退出。

    打包后没有控制台，靠它把「点开始录制就闪退」这类问题在没有人工点击的情况下复现出来。
    """
    from ._crash import log
    from .shot import Geometry

    def run(step: str, fn) -> None:
        try:
            fn()
            log(f"selftest {step} 完成")
        except Exception:  # noqa: BLE001
            import traceback

            log(f"selftest {step} 抛异常:\n{traceback.format_exc()}")

    def go() -> None:
        toolbar.settings["ask_save"] = False   # 自测别弹「另存为」，直接落在默认目录
        geo = Geometry.current()
        rect = geo.to_physical(geo.logical)
        run("开录", lambda: toolbar._start_recording(rect))  # noqa: SLF001
        log(f"selftest recorder={toolbar.recorder}")
        if os.environ.get("MARKREC_SELFTEST_PEN"):
            QTimer.singleShot(1200, draw)

    def draw() -> None:
        """模拟用户选「画笔」并在画面中间画一道，用来验证笔迹真的进了成片。"""
        from PySide6.QtCore import QEvent, QPointF, Qt
        from PySide6.QtGui import QMouseEvent

        overlay = toolbar.overlay  # noqa: SLF001
        if overlay is None:
            log("selftest 画笔：overlay 为空")
            return

        def send(kind, x, y, buttons=Qt.MouseButton.LeftButton) -> None:
            pos = QPointF(x, y)
            event = QMouseEvent(
                kind, pos, overlay.mapToGlobal(pos.toPoint()),
                Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier,
            )
            QApplication.sendEvent(overlay, event)

        def paint() -> None:
            toolbar._set_annotation_tool("pen")  # noqa: SLF001
            if not overlay.pen_mode():
                overlay.set_pen_mode(True)
            w, h = overlay.width(), overlay.height()
            send(QEvent.Type.MouseButtonPress, w * 0.3, h * 0.45)
            for step in range(1, 41):
                send(QEvent.Type.MouseMove, w * (0.3 + step * 0.01), h * (0.45 + step * 0.002))
            send(QEvent.Type.MouseButtonRelease, w * 0.7, h * 0.53, Qt.MouseButton.NoButton)
            log(f"selftest 画笔：pen_mode={overlay.pen_mode()} version={toolbar.layer.version}")  # noqa: SLF001

        run("画笔", paint)

    def stop() -> None:
        log(f"selftest 停止前 recording={getattr(toolbar.recorder, 'recording', None)}")
        run("停止", toolbar._stop_recording)  # noqa: SLF001
        QTimer.singleShot(1500, QApplication.quit)

    QTimer.singleShot(1200, go)
    QTimer.singleShot(4200, stop)


def _check_update_cli() -> int:
    """`MarkRec.exe --check-update`：不开界面，只跑一次更新检查，结果写进日志目录。

    排查用的口子：用户说「点了没反应」时，让他在命令行跑这个，
    把 `%LOCALAPPDATA%\\MarkRec\\update-check.txt` 发过来就知道是网络、代理还是程序的问题。
    """
    from . import __version__
    from ._crash import log, log_dir
    from .update import UpdateError, check

    path = log_dir() / "update-check.txt"
    lines = [f"时间 {time.strftime('%Y-%m-%d %H:%M:%S')}", f"当前版本 {__version__}"]
    try:
        info = check()
        lines += [
            "结果 成功",
            f"来源 {info.get('source')}",
            f"最新版本 {info.get('latest')}",
            f"有新版本 {info.get('newer')}",
            f"发布页 {info.get('page')}",
            "发布包 " + ", ".join(a.get("name", "") for a in info.get("assets") or []),
        ]
        code = 0
    except UpdateError as exc:
        lines += ["结果 失败", f"原因 {exc}"]
        code = 1
    except Exception as exc:  # noqa: BLE001 - 排查口，什么异常都要落盘
        lines += ["结果 异常", f"原因 {type(exc).__name__}: {exc}", traceback.format_exc()]
        code = 2
    try:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception:
        pass
    for line in lines:
        log(f"check-update {line}")
    return code


def _probe_grab_cli() -> int:
    """`--probe-grab`：只测抓帧器能不能起来、单帧要多久。

    给打包后的 exe 用：确认 DXGI 依赖在冻结环境里也在，顺便把 4K 抓帧耗时打出来。
    """
    import time as _t

    from .devices import list_monitors
    from .fastgrab import LAST_ERRORS, make_grabber

    mons = list_monitors()
    if mons:
        m = mons[0]                     # mss 的顺序里第一块就是主屏
        region = {"left": m["left"], "top": m["top"],
                  "width": m["width"], "height": m["height"]}
    else:
        region = {"left": 0, "top": 0, "width": 1280, "height": 720}

    g = make_grabber(region)
    n = 0
    worst = 0.0
    total = 0.0
    frames = 0
    t_end = _t.perf_counter() + 2.0
    while _t.perf_counter() < t_end:
        t0 = _t.perf_counter()
        frame = g.acquire()
        dt = (_t.perf_counter() - t0) * 1000
        n += 1
        worst = max(worst, dt)
        total += dt
        if frame is not None:
            frames += 1
            g.release(frame)
        else:
            _t.sleep(0.002)
    g.close()
    print(f"抓帧器 {g.name}  区域 {region['width']}x{region['height']}  "
          f"取帧 {frames} 次  平均 {total / max(1, n):.2f} ms  最差 {worst:.1f} ms")
    if LAST_ERRORS:
        print("回落原因：" + "；".join(f"{k}={v}" for k, v in LAST_ERRORS.items()))
    return 0


def main() -> int:
    if "--check-update" in sys.argv:
        return _check_update_cli()
    if "--probe-grab" in sys.argv:
        return _probe_grab_cli()

    from ._crash import install as _install_crash_log

    _install_crash_log()

    # 高分屏下按物理像素抓帧，界面仍由 Qt 处理缩放
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    _mark("main 入口")
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)   # 关掉编辑器不应该顺手退出程序
    _mark("QApplication 就绪")

    # 字体：先把字体库枚举一遍（约 0.2 秒，只做一次），再从候选家族里挑第一个真存在的
    # 钉死成单一 family。否则每个控件做 sizeHint 时都要把 7 个候选家族挨个回退试一遍，
    # 首屏光算尺寸就能花掉 1 秒以上（实测 1.2 s → 0.27 s）。
    from PySide6.QtGui import QFontDatabase

    installed = set(QFontDatabase.families())
    family = next((f for f in theme.FONT_FAMILIES if f in installed), None)
    font = QFont()
    if family:
        font.setFamily(family)
    else:
        font.setFamilies(theme.FONT_FAMILIES)
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(theme.qss())
    _mark(f"字体与样式就绪（{family or '回退列表'}）")

    # .ico 优先：不依赖 Qt 的 SVG 插件，PyInstaller 打包后更稳
    for name in ("icon.ico", "icon.svg"):
        icon_path = ASSETS / name
        if icon_path.exists():
            app.setWindowIcon(QIcon(str(icon_path)))
            break
    _mark("图标就绪")

    from .toolbar import Toolbar
    from .ui.tips import HoverTips

    _mark("toolbar 模块导入完成")

    # 悬停即弹中文提示：工具条是一排纯图标，不给名字根本认不出
    app._hover_tips = HoverTips(app)  # noqa: SLF001

    toolbar = Toolbar()
    _mark("Toolbar() 构造完成")
    toolbar.show()
    toolbar.raise_()
    _mark("工具条已显示")

    # 窗口已经在了，再慢慢把重件拉进来（用户此刻大概率还没点）
    QTimer.singleShot(1500, _preload)

    if os.environ.get("MARKREC_SELFTEST") == "record":
        _selftest(toolbar)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

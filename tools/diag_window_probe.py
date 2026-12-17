"""造几个不同大小的窗口（模拟小对话框 / 普通窗口），并测量窗口截图的填充情况。

用法：python tools\\diag_window_probe.py
自建 3 个窗口：420x300 无边框、520x360 标准标题栏、900x620，全部抓一遍。
"""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from markrec import win32  # noqa: E402

OUT = Path(r"C:\Users\admin\AppData\Local\Temp\markrec-win")
OUT.mkdir(parents=True, exist_ok=True)


class Probe(QWidget):
    def __init__(self, title: str, w: int, h: int, frameless: bool) -> None:
        super().__init__()
        self.setWindowTitle(title)
        if frameless:
            self.setWindowFlags(Qt.FramelessWindowHint)
        self.resize(w, h)

    def paintEvent(self, _e) -> None:  # noqa: ANN001
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#FFFFFF"))
        p.fillRect(self.rect().adjusted(6, 6, -6, -6), QColor("#0067C0"))
        p.setPen(QColor("#FFFFFF"))
        p.drawText(self.rect(), Qt.AlignCenter, self.windowTitle())


def stats(img: Image.Image) -> str:
    arr = np.asarray(img.convert("L"))
    dark = arr < 12
    h, w = arr.shape
    e = 12
    return (f"{w}x{h} 黑占比={dark.mean():.3f} 上={dark[:e].mean():.2f} 下={dark[-e:].mean():.2f} "
            f"左={dark[:, :e].mean():.2f} 右={dark[:, -e:].mean():.2f}")


def main() -> None:
    app = QApplication(sys.argv)
    wins = [
        Probe("MR probe 420", 420, 300, False),
        Probe("MR probe 520", 520, 360, False),
        Probe("MR probe 900", 900, 620, False),
        Probe("MR probe bare", 380, 260, True),
    ]
    for i, w in enumerate(wins):
        w.move(60 + i * 40, 80 + i * 60)
        w.show()

    def run() -> None:
        for w in wins:
            hwnd = int(w.winId())
            img = win32.capture_window(hwnd)
            geo = w.geometry()
            if img is None:
                print(f"{w.windowTitle()}: PrintWindow 返回 None（会退回截屏裁剪）")
                continue
            print(f"{w.windowTitle():16s} 逻辑={geo.width()}x{geo.height()} "
                  f"物理={win32._window_rect(hwnd)[2]-win32._window_rect(hwnd)[0]}"
                  f"x{win32._window_rect(hwnd)[3]-win32._window_rect(hwnd)[1]} | {stats(img)}")
            img.save(OUT / f"probe_{w.windowTitle().replace(' ', '_')}.png")
        app.quit()

    QTimer.singleShot(900, run)
    app.exec()


if __name__ == "__main__":
    main()

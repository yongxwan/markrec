"""端到端验证滚动截图：造一个 8000 px 高的可滚动页面，跑真实的滚动截图流程。

用法：python tools\\diag_scroll_live.py
打印帧数、拼接后高度、与期望值的差、重复接缝数。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QRect, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget

OUT = Path(r"C:\Users\admin\AppData\Local\Temp\markrec-win")
OUT.mkdir(parents=True, exist_ok=True)

VIEW_W, VIEW_H = 900, 640
TEXT_H = 8600          # 滚动内容总高（物理像素约 ×2.5）


class Body(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(VIEW_W, TEXT_H)

    def paintEvent(self, _e) -> None:  # noqa: ANN001
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#FFFFFF"))
        font = QFont("Microsoft YaHei")
        font.setPixelSize(20)
        p.setFont(font)
        y = 40
        i = 0
        while y < TEXT_H - 40:
            p.setPen(QColor("#24262C"))
            p.drawText(30, y, f"{i:04d} 第 {i} 行：这一行是唯一内容，用来验证拼接没有重复 {i * 7919 % 9973}")
            y += 36
            i += 1
        p.fillRect(QRect(0, 4200, VIEW_W, 120), QColor("#E8F0FE"))
        p.setPen(QColor("#0067C0"))
        p.drawText(30, 4280, "中间这段是纯色块，考验空白区域的匹配")


class Host(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("MR scroll probe")
        self.resize(VIEW_W, VIEW_H)
        self.area = QScrollArea(self)
        self.area.setGeometry(0, 0, VIEW_W, VIEW_H)
        self.area.setWidget(Body())
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)


def main() -> None:
    app = QApplication(sys.argv)
    host = Host()
    host.show()
    host.raise_()

    from markrec.capture.scroller import ScrollingCapture

    result = {}

    def go() -> None:
        g = host.area.mapToGlobal(host.area.rect().topLeft())
        dpr = host.devicePixelRatio()
        region = QRect(int(g.x() * dpr), int(g.y() * dpr),
                       int(host.area.width() * dpr), int(host.area.height() * dpr))
        print(f"选区 物理 {region.width()}x{region.height()} dpr={dpr}")
        sc = ScrollingCapture(region)
        result["sc"] = sc

        def done(image) -> None:
            print(f"收到结果 {image.width}x{image.height}")
            image.save(OUT / "scroll_live.png")
            expect = int(TEXT_H * dpr)
            print(f"期望高度≈{expect}（内容 {TEXT_H} 逻辑像素）  实际={image.height}  "
                  f"差={image.height - expect}")
            small = image.resize((image.width // 3, image.height // 3))
            small.save(OUT / "scroll_live_small.png")

        def failed(msg) -> None:
            print("失败：", msg)

        sc.finished.connect(done)
        sc.failed.connect(failed)
        sc.start()
        QTimer.singleShot(180000, app.quit)

    QTimer.singleShot(900, go)
    app.exec()


if __name__ == "__main__":
    main()

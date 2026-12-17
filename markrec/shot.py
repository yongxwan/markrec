"""截屏能力：屏幕几何换算（逻辑像素 ↔ 物理像素）、抓帧、存盘、复制。

为什么需要换算：Qt 的窗口坐标是逻辑像素（受 Windows 缩放影响），mss 抓的是物理像素。
本项目按「主屏 DPI 缩放率」做统一换算——混合 DPI 的多屏环境下会有几像素误差，
这是已知限制，已在 docs/design.md 里写明。
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Optional

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QGuiApplication, QImage

if TYPE_CHECKING:                      # 只给类型用，运行时不导入
    from PIL import Image

# 注意：numpy / mss / PIL 一共几十 MB，只在真正抓帧、存图时才导入。
# 启动时只加载 Qt，胶囊能更快出现；第一次截图会稍微多花 0.2 秒，无感。


def timestamp() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(2, 999):
        candidate = path.with_name(f"{path.stem}_{i}{path.suffix}")
        if not candidate.exists():
            return candidate
    return path


@dataclass
class Geometry:
    """把整块虚拟桌面在两种坐标系之间对齐。"""

    logical: QRect     # 虚拟桌面（逻辑像素，含所有屏幕）
    dpr: float         # 统一缩放率

    @classmethod
    def current(cls) -> "Geometry":
        screens = QGuiApplication.screens()
        if not screens:
            return cls(QRect(0, 0, 1920, 1080), 1.0)
        union = QRect()
        for screen in screens:
            union = union.united(screen.geometry())
        primary = QGuiApplication.primaryScreen()
        dpr = float(primary.devicePixelRatio()) if primary else 1.0
        return cls(union, dpr or 1.0)

    def to_physical(self, rect: QRect) -> QRect:
        d = self.dpr
        return QRect(
            int(round((rect.x() - self.logical.x()) * d)),
            int(round((rect.y() - self.logical.y()) * d)),
            max(1, int(round(rect.width() * d))),
            max(1, int(round(rect.height() * d))),
        )

    def to_logical(self, rect: QRect) -> QRect:
        d = self.dpr or 1.0
        return QRect(
            int(round(rect.x() / d)) + self.logical.x(),
            int(round(rect.y() / d)) + self.logical.y(),
            max(1, int(round(rect.width() / d))),
            max(1, int(round(rect.height() / d))),
        )


def grab_physical(rect: QRect) -> "Image.Image":
    """按物理像素抓一块画面，返回 RGB。"""
    import mss
    import numpy as np
    from PIL import Image

    region = {
        "left": rect.x(),
        "top": rect.y(),
        "width": max(1, rect.width()),
        "height": max(1, rect.height()),
    }
    with mss.mss() as sct:
        shot = sct.grab(region)
        frame = np.asarray(shot)
    rgb = np.ascontiguousarray(frame[:, :, 2::-1])
    return Image.fromarray(rgb, "RGB")


def grab_screen() -> tuple[Image.Image, Geometry]:
    """抓整个虚拟桌面（物理像素）并带回几何信息。"""
    geo = Geometry.current()
    physical = geo.to_physical(geo.logical)
    return grab_physical(physical), geo


def pil_to_qimage(image: "Image.Image") -> QImage:
    image = image.convert("RGB")
    data = image.tobytes("raw", "RGB")
    qimage = QImage(data, image.width, image.height, image.width * 3, QImage.Format_RGB888)
    return qimage.copy()


def qimage_to_pil(qimage: QImage) -> "Image.Image":
    """QImage → PIL，用于「从剪贴板新建」：剪贴板给的是 QImage，编辑器吃 PIL。"""
    from PIL import Image

    if qimage.isNull():
        raise ValueError("空图像")
    converted = qimage.convertToFormat(QImage.Format_RGBA8888)
    width, height = converted.width(), converted.height()
    buffer = converted.constBits()
    # PySide6 里 constBits() 是 memoryview，按 stride 逐行拷贝，免得行尾填充错位
    stride = converted.bytesPerLine()
    raw = bytes(buffer)[: stride * height]
    return Image.frombuffer("RGBA", (width, height), raw, "raw", "RGBA", stride, 1).convert("RGB")


def save_image(image: "Image.Image", directory: str, prefix: str = "MarkRec") -> Path:
    target = unique_path(Path(directory).expanduser() / f"{prefix}_{timestamp()}.png")
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, "PNG")
    return target


def rect_from_points(a: QPoint, b: QPoint) -> QRect:
    return QRect(QPoint(min(a.x(), b.x()), min(a.y(), b.y())),
                 QPoint(max(a.x(), b.x()), max(a.y(), b.y())))


def crop_region(image: "Image.Image", rect: QRect) -> "Image.Image":
    left = max(0, rect.x())
    top = max(0, rect.y())
    right = min(image.width, rect.x() + rect.width())
    bottom = min(image.height, rect.y() + rect.height())
    if right <= left or bottom <= top:
        return image
    return image.crop((left, top, right, bottom))


def monitor_region(monitor: Optional[dict] = None) -> QRect:
    """兼容老接口：把 mss monitor 字典转成物理 QRect。"""
    if monitor is None:
        geo = Geometry.current()
        return geo.to_physical(geo.logical)
    return QRect(int(monitor["left"]), int(monitor["top"]),
                 int(monitor["width"]), int(monitor["height"]))

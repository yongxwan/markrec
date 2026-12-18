"""截图标注编辑器：箭头 / 矩形 / 文字 / 荧光笔 / 马赛克 / 画笔。

设计上贴 Apple HIG 的硬规则（8pt 栅格、圆角阶梯、一屏一个强调色、44px 点击区），
外观是 Win11 的浅色卡片风，和工具条保持一致。

实现要点：画布用 QPainter 的 translate + scale 直接把图按比例画进去，
所有图形都存「图像坐标」，所以缩放窗口 / 高分屏都不会偏。
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .icons import glyph
from .shot import pil_to_qimage, save_image

TOOLS = [
    ("pen", "画笔", "自由绘制（P）"),
    ("arrow", "箭头", "指向重点（A）"),
    ("rect", "矩形", "框出范围（R）"),
    ("highlight", "荧光笔", "半透明高亮（H）"),
    ("text", "文字", "添加说明（T）"),
    ("mosaic", "马赛克", "遮挡敏感信息（M）"),
]


@dataclass
class Shape:
    tool: str
    color: QColor
    width: float
    points: List[QPointF] = field(default_factory=list)
    text: str = ""

    def clone(self) -> "Shape":
        return Shape(self.tool, QColor(self.color), self.width,
                     [QPointF(p) for p in self.points], self.text)

    @property
    def start(self) -> QPointF:
        return self.points[0] if self.points else QPointF()

    @property
    def end(self) -> QPointF:
        return self.points[-1] if self.points else QPointF()

    def rect(self) -> QRectF:
        return QRectF(self.start, self.end).normalized()


class Canvas(QWidget):
    changed = Signal()

    def __init__(self, image: QImage, parent=None):
        super().__init__(parent)
        self._image = image
        self.shapes: List[Shape] = []
        self._redo: List[Shape] = []
        self._current: Optional[Shape] = None
        self._tool = "arrow"
        self._color = QColor(theme.PEN_COLORS[0])
        self._width = max(3.0, min(image.width(), image.height()) / 260.0)
        self._scale = 1.0
        self._offset = QPointF(0, 0)
        self._mosaic_cache: dict = {}
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(320, 240)

    # ------------------------------------------------------------ 基本属性
    def image(self) -> QImage:
        return self._image

    def set_tool(self, tool: str) -> None:
        self._tool = tool

    def set_color(self, color: QColor) -> None:
        self._color = QColor(color)

    def set_width(self, width: float) -> None:
        self._width = float(width)

    def can_undo(self) -> bool:
        return bool(self.shapes)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> None:
        if self.shapes:
            self._redo.append(self.shapes.pop())
            self.update()
            self.changed.emit()

    def redo(self) -> None:
        if self._redo:
            self.shapes.append(self._redo.pop())
            self.update()
            self.changed.emit()

    def clear_annotations(self) -> None:
        if self.shapes:
            self._redo.extend(self.shapes)
            self.shapes = []
            self.update()
            self.changed.emit()

    # ------------------------------------------------------------ 坐标换算
    def _recalc(self) -> None:
        area = self.rect().adjusted(0, 0, 0, 0)
        if self._image.width() == 0 or self._image.height() == 0:
            return
        self._scale = min(
            area.width() / self._image.width(),
            area.height() / self._image.height(),
        )
        self._scale = max(0.05, self._scale)
        width = self._image.width() * self._scale
        height = self._image.height() * self._scale
        self._offset = QPointF((area.width() - width) / 2, (area.height() - height) / 2)

    def _to_image(self, pos: QPointF) -> QPointF:
        return QPointF((pos.x() - self._offset.x()) / self._scale,
                       (pos.y() - self._offset.y()) / self._scale)

    def _to_widget_rect(self) -> QRectF:
        return QRectF(self._offset.x(), self._offset.y(),
                      self._image.width() * self._scale, self._image.height() * self._scale)

    # ------------------------------------------------------------ 绘制
    def paintEvent(self, event) -> None:  # noqa: ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor("#E9EBEF"))
        self._recalc()
        target = self._to_widget_rect()

        # 图片底 + 1px 描边 + 轻投影，让画布从背景里浮起来
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 26))
        painter.drawRoundedRect(target.adjusted(0, 2, 0, 2), 4, 4)
        painter.drawImage(target, self._image)

        painter.save()
        painter.translate(self._offset)
        painter.scale(self._scale, self._scale)
        for shape in self.shapes:
            self._paint_shape(painter, shape)
        if self._current is not None:
            self._paint_shape(painter, self._current)
        painter.restore()

        painter.setPen(QPen(QColor(0, 0, 0, 34), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(target.adjusted(0, 0, -1, -1))

    def _paint_shape(self, painter: QPainter, shape: Shape) -> None:
        if shape.tool == "highlight":
            color = QColor(shape.color)
            color.setAlpha(96)
            pen = QPen(color, max(8.0, shape.width * 5))
            pen.setCapStyle(Qt.FlatCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            painter.drawPolyline(shape.points)
            return

        if shape.tool == "mosaic":
            self._paint_mosaic(painter, shape.rect())
            return

        pen = QPen(shape.color, shape.width)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)

        if shape.tool == "pen":
            painter.drawPolyline(shape.points)
        elif shape.tool == "rect":
            painter.drawRoundedRect(shape.rect(), 2, 2)
        elif shape.tool == "arrow":
            self._paint_arrow(painter, shape.start, shape.end, shape.width)
        elif shape.tool == "text":
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(max(14, int(shape.width * 7)))
            painter.setFont(font)
            painter.drawText(QRectF(shape.start, shape.end).normalized(),
                             Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, shape.text)

    def _paint_arrow(self, painter: QPainter, start: QPointF, end: QPointF, width: float) -> None:
        painter.drawLine(start, end)
        import math

        angle = math.atan2(end.y() - start.y(), end.x() - start.x())
        head = max(10.0, width * 4)
        left = QPointF(end.x() - head * math.cos(angle - 0.42),
                       end.y() - head * math.sin(angle - 0.42))
        right = QPointF(end.x() - head * math.cos(angle + 0.42),
                        end.y() - head * math.sin(angle + 0.42))
        path = QPainterPath(end)
        path.lineTo(left)
        path.lineTo(right)
        path.closeSubpath()
        color = painter.pen().color()
        painter.save()
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawPath(path)
        painter.restore()

    def _paint_mosaic(self, painter: QPainter, rect: QRectF) -> None:
        if rect.width() < 4 or rect.height() < 4:
            return
        box = rect.toRect().intersected(QRect(0, 0, self._image.width(), self._image.height()))
        if box.isEmpty():
            return
        key = (box.x(), box.y(), box.width(), box.height())
        piece = self._mosaic_cache.get(key)
        if piece is None:
            patch = self._image.copy(box).scaled(
                max(1, box.width() // 12), max(1, box.height() // 12),
                Qt.IgnoreAspectRatio, Qt.FastTransformation,
            ).scaled(box.width(), box.height(), Qt.IgnoreAspectRatio, Qt.FastTransformation)
            piece = patch
            if len(self._mosaic_cache) > 64:
                self._mosaic_cache.clear()
            self._mosaic_cache[key] = piece
        painter.drawImage(QPointF(box.x(), box.y()), piece)

    # ------------------------------------------------------------ 交互
    def mousePressEvent(self, event) -> None:  # noqa: ANN001
        if event.button() != Qt.LeftButton:
            return
        point = self._to_image(event.position())
        if self._tool == "text":
            text, ok = QInputDialog.getMultiLineText(self, "添加文字", "输入文字：")
            if ok and text.strip():
                size = QRectF(point, point + QPointF(self._image.width() * 0.36,
                                                     max(60.0, self._width * 26)))
                shape = Shape("text", self._color, self._width, [point, size.bottomRight()], text)
                self._commit(shape)
            return
        self._current = Shape(self._tool, QColor(self._color), self._width, [point, point])
        self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: ANN001
        if self._current is None:
            return
        point = self._to_image(event.position())
        if self._current.tool in ("pen", "highlight"):
            self._current.points.append(point)
        else:
            if len(self._current.points) == 1:
                self._current.points.append(point)
            else:
                self._current.points[-1] = point
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001
        if self._current is None:
            return
        shape = self._current
        self._current = None
        if shape.tool in ("rect", "arrow", "mosaic"):
            if shape.rect().width() < 4 or shape.rect().height() < 4:
                self.update()
                return
        if shape.tool in ("pen", "highlight") and len(shape.points) < 2:
            self.update()
            return
        self._commit(shape)

    def _commit(self, shape: Shape) -> None:
        self.shapes.append(shape)
        self._redo.clear()
        self._mosaic_cache.clear()
        self.update()
        self.changed.emit()

    # ------------------------------------------------------------ 导出
    def render_image(self) -> Image.Image:
        """把所有标注烘焙进像素，返回 PIL 图（保存 / 复制都用它）。"""
        result = self._image.copy()
        painter = QPainter(result)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        for shape in self.shapes:
            # 马赛克在缩放后的坐标系里会失真，这里直接用原图裁剪，保证像素级准确
            self._paint_shape(painter, shape)
        painter.end()
        buffer = result.convertToFormat(QImage.Format_RGB888)
        data = buffer.constBits().tobytes()
        stride = buffer.bytesPerLine()
        image = Image.frombytes("RGB", (buffer.width(), buffer.height()), data, "raw", "RGB", stride)
        return image


class Editor(QWidget):
    """独立标注窗口，关掉即销毁。"""

    saved = Signal(str)

    def __init__(self, image: Image.Image, out_dir: str, title: str = "标注", parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"{title} · MarkRec")
        self.setWindowFlag(Qt.Window, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self._out_dir = out_dir
        self._base = image

        self.canvas = Canvas(pil_to_qimage(image))
        self._build_ui()
        self._bind_shortcuts()
        self._resize_initial()
        self._select_tool("arrow")

    # ------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        bar = QWidget()
        bar.setObjectName("ToolStrip")
        bar.setFixedHeight(46)
        row = QHBoxLayout(bar)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(2)

        self._tool_buttons: dict[str, QToolButton] = {}
        for key, name, tip in TOOLS:
            button = self._make_button(glyph(key, "#2B2B30", 18), f"{name}　{tip}")
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, k=key: self._select_tool(k))
            self._tool_buttons[key] = button
            row.addWidget(button)

        row.addWidget(self._separator())

        self._swatch_buttons: list[QToolButton] = []
        for index, color in enumerate(theme.PEN_COLORS):
            button = QToolButton()
            button.setFixedSize(24, 24)
            button.setCursor(Qt.PointingHandCursor)
            button.setToolTip(f"颜色 {index + 1}")
            button.setStyleSheet(
                f"QToolButton {{ border: 2px solid transparent; border-radius: 12px;"
                f" background: transparent; }}"
                f"QToolButton:checked {{ border-color: {theme.ACCENT}; }}"
            )
            dot = QPixmap(16, 16)
            dot.fill(Qt.transparent)
            painter = QPainter(dot)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(color))
            painter.drawEllipse(0, 0, 16, 16)
            painter.end()
            button.setIcon(dot)
            button.setIconSize(QSize(16, 16))
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, c=color: self._select_color(c))
            self._swatch_buttons.append(button)
            row.addWidget(button)

        row.addWidget(self._separator())

        undo_btn = self._make_button(glyph("undo", "#2B2B30", 18), "撤销　Ctrl+Z")
        undo_btn.clicked.connect(self.canvas.undo)
        redo_btn = self._make_button(glyph("redo", "#2B2B30", 18), "重做　Ctrl+Shift+Z")
        redo_btn.clicked.connect(self.canvas.redo)
        trash_btn = self._make_button(glyph("trash", "#2B2B30", 18), "清空标注")
        trash_btn.clicked.connect(self.canvas.clear_annotations)
        row.addWidget(undo_btn)
        row.addWidget(redo_btn)
        row.addWidget(trash_btn)

        row.addStretch(1)

        self._size_label = QLabel()
        self._size_label.setObjectName("EditorMeta")
        row.addWidget(self._size_label)

        copy_btn = QPushButton("复制")
        copy_btn.setObjectName("Secondary")
        copy_btn.setFixedHeight(32)
        copy_btn.setCursor(Qt.PointingHandCursor)
        copy_btn.clicked.connect(self._copy)
        save_btn = QPushButton("保存")
        save_btn.setObjectName("Primary")
        save_btn.setFixedHeight(32)
        save_btn.setCursor(Qt.PointingHandCursor)
        save_btn.clicked.connect(self._save)
        row.addWidget(copy_btn)
        row.addWidget(save_btn)

        root.addWidget(bar)
        root.addWidget(self.canvas, 1)

        self._size_label.setText(f"{self._base.width} × {self._base.height}")
        self.setStyleSheet(f"QWidget#ToolStrip {{ background: rgba(255,255,255,240);"
                           f" border: 1px solid rgba(0,0,0,22); border-radius: 10px; }}"
                           f"QLabel#EditorMeta {{ color: {theme.TEXT_TERTIARY}; font-size: 11px;"
                           f" padding-right: 8px; }}")

    def _make_button(self, icon, tip: str) -> QToolButton:
        button = QToolButton()
        button.setIcon(icon)
        button.setIconSize(QSize(20, 20))
        button.setFixedSize(36, 34)
        button.setCursor(Qt.PointingHandCursor)
        button.setToolTip(tip)
        button.setObjectName("StripBtn")
        button.setStyleSheet(
            "QToolButton { background: transparent; border: none; border-radius: 7px; }"
            "QToolButton:hover { background: rgba(0,0,0,18); }"
            f"QToolButton:checked {{ background: rgba(0,103,192,30); }}"
        )
        return button

    def _separator(self) -> QWidget:
        line = QWidget()
        line.setFixedSize(1, 22)
        line.setStyleSheet("background: rgba(0,0,0,26);")
        return line

    def _bind_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self.canvas.undo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, activated=self.canvas.redo)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._save)
        QShortcut(QKeySequence("Ctrl+C"), self, activated=self._copy)
        for key, letter in (("pen", "P"), ("arrow", "A"), ("rect", "R"),
                            ("highlight", "H"), ("text", "T"), ("mosaic", "M")):
            QShortcut(QKeySequence(letter), self,
                      activated=lambda k=key: self._select_tool(k))

    def _resize_initial(self) -> None:
        screen = QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else QRect(0, 0, 1440, 900)
        max_w, max_h = int(area.width() * 0.86), int(area.height() * 0.86)
        base_w, base_h = int(self._base.width), int(self._base.height)
        scale = min(max_w / (base_w + 40), max_h / (base_h + 110), 1.0)
        width = max(560, int(base_w * scale) + 40)
        height = max(420, int(base_h * scale) + 110)
        self.resize(min(width, max_w), min(height, max_h))
        self.move(area.center() - QPoint(self.width() // 2, self.height() // 2))

    # ------------------------------------------------------------ 工具
    def _select_tool(self, tool: str) -> None:
        for key, button in self._tool_buttons.items():
            button.setChecked(key == tool)
        self.canvas.set_tool(tool)

    def _select_color(self, color: str) -> None:
        for index, button in enumerate(self._swatch_buttons):
            button.setChecked(theme.PEN_COLORS[index] == color)
        self.canvas.set_color(QColor(color))

    # ------------------------------------------------------------ 导出动作
    def _copy(self) -> None:
        image = self.canvas.render_image()
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setImage(pil_to_qimage(image))
        self._size_label.setText("已复制到剪贴板")

    def _save(self) -> None:
        # 默认文件名带日期时间（精确到秒）：连按几次截图就不会互相覆盖，
        # 事后按时间也能直接找到是哪一张
        import datetime as _dt

        default = str(
            Path(self._out_dir) / f"MarkRec_{_dt.datetime.now():%Y-%m-%d_%H-%M-%S}.png"
        )
        path, _ = QFileDialog.getSaveFileName(self, "保存图片", default, "PNG 图片 (*.png)")
        if not path:
            return
        image = self.canvas.render_image()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        image.save(path, "PNG")
        self.saved.emit(path)
        self._size_label.setText("已保存")
        self.close()

    def keyPressEvent(self, event) -> None:  # noqa: ANN001
        if event.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

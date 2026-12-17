"""临时：验证标注渲染（箭头/矩形/文字/荧光笔/马赛克）真的画对了。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw  # noqa: E402
from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from markrec.editor import Editor, Shape  # noqa: E402

app = QApplication(sys.argv)  # noqa: F841

base = Image.new("RGB", (900, 520), (247, 248, 250))
draw = ImageDraw.Draw(base)
for i in range(6):
    draw.rectangle([40, 40 + i * 70, 860, 90 + i * 70], fill=(255, 255, 255), outline=(210, 214, 220))
    draw.text((60, 60 + i * 70), f"MarkRec 标注演示 {i + 1}", fill=(35, 38, 44))

editor = Editor(base, ".")
canvas = editor.canvas
width = canvas._width
canvas.shapes.extend([
    Shape("arrow", QColor("#E23B2E"), width * 1.6,
          [QPointF(120, 470), QPointF(420, 150)]),
    Shape("rect", QColor("#0078D4"), width,
          [QPointF(600, 90), QPointF(840, 170)]),
    Shape("highlight", QColor("#F2B90D"), width,
          [QPointF(60, 300), QPointF(400, 302), QPointF(700, 300)]),
    Shape("mosaic", QColor("#000000"), width,
          [QPointF(620, 380), QPointF(840, 470)]),
    Shape("text", QColor("#0F7B0F"), width * 1.2,
          [QPointF(80, 380), QPointF(480, 460)], "文字标注：这里是要讲的重点"),
])
image = canvas.render_image()
image.save("docs/images/editor-demo.png")
print("saved", image.size)

"""生成《使用说明》PDF 里用到的界面截图与示意图。

用法（仓库根目录，解释器要装好 PySide6）：

    python tools/make_manual_shots.py

产物写到 docs/images/manual/，命名带序号，和 PDF 章节顺序对应。
所有窗口都是真实例化后离屏 grab 的，界面改版后重跑一遍即可。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QPoint, QRect, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from markrec import theme  # noqa: E402
from markrec.annotations import TOOL_ARROW, TOOL_RECT, AnnotationLayer  # noqa: E402
from markrec.capture.selector import RegionSelector  # noqa: E402
from markrec.config import load_settings  # noqa: E402
from markrec.editor import Editor  # noqa: E402
from markrec.settings_dialog import SettingsDialog  # noqa: E402
from markrec.shot import grab_screen, pil_to_qimage  # noqa: E402
from markrec.titlecard import render_frames  # noqa: E402
from markrec.toolbar import Toolbar  # noqa: E402
from markrec.ui.record_bar import RecordBar  # noqa: E402
from markrec.ui.record_setup import RecordSetupDialog  # noqa: E402
from markrec.ui.tips import TipBubble  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "docs" / "images" / "manual"
PAD = 18


SHOT_SCALE = 3   # 控件按 3 倍尺寸重绘再采样，PDF 里缩小后文字依然锐利


def save_widget(widget, name: str, crop: bool = True) -> None:
    """把控件以高分辨率重绘成图，裁掉透明边后铺一层白底留白。"""
    size = widget.size()
    image = QImage(size.width() * SHOT_SCALE, size.height() * SHOT_SCALE,
                   QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.TextAntialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.scale(SHOT_SCALE, SHOT_SCALE)
    widget.render(painter, QPoint(0, 0))
    painter.end()
    if crop:
        box = _content_rect(image)
        if box is not None:
            image = image.copy(box)
    _save_image(image, name)


def _content_rect(image: QImage, margin: int = 4):
    """非纯黑也非纯白区域的包围盒：grab 里透明底是黑的，卡片是白的。"""
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    w, h = image.width(), image.height()
    array = np.frombuffer(bytes(image.constBits()), dtype=np.uint8).reshape(h, w, 4)
    rgb = array[:, :, :3]
    mask = (rgb.min(axis=2) < 244) & (rgb.max(axis=2) > 10)
    if not mask.any():
        return None
    rows = np.where(mask.sum(axis=1) > w * 0.02)[0]
    cols = np.where(mask.sum(axis=0) > h * 0.01)[0]
    if rows.size == 0 or cols.size == 0:
        return None
    top = max(0, int(rows[0]) - margin)
    bottom = min(h, int(rows[-1]) + 1 + margin)
    left = max(0, int(cols[0]) - margin)
    right = min(w, int(cols[-1]) + 1 + margin)
    return QRect(left, top, right - left, bottom - top)


def _save_image(image: QImage, name: str) -> None:
    canvas = QImage(image.width() + PAD * 2, image.height() + PAD * 2, QImage.Format.Format_RGB32)
    canvas.fill(QColor("#ffffff"))
    painter = QPainter(canvas)
    painter.drawImage(PAD, PAD, image)
    painter.end()
    path = OUT / f"{name}.png"
    canvas.save(str(path), "PNG")
    print("saved", name, f"{canvas.width()}x{canvas.height()}")


def crop_dark(path: Path, pad: int = 14) -> None:
    """按深色区域裁图（深色气泡四周的阴影和白边一起切掉）。"""
    image = Image.open(path).convert("RGB")
    array = np.asarray(image)
    content = array.min(axis=2) < 200
    rows = np.where(content.sum(axis=1) > 2)[0]
    cols = np.where(content.sum(axis=0) > 2)[0]
    if rows.size == 0 or cols.size == 0:
        return
    box = (max(0, int(cols[0]) - pad), max(0, int(rows[0]) - pad),
           min(image.width, int(cols[-1]) + pad), min(image.height, int(rows[-1]) + pad))
    cropped = image.crop(box)
    canvas = Image.new("RGB", (cropped.width, cropped.height), "#ffffff")
    canvas.paste(cropped, (0, 0))
    canvas.save(path, "PNG")


def autocrop(path: Path, pad: int = 12) -> None:
    """把四周「几乎全白」的边裁掉再补一圈等宽留白：截图里窗口比内容大时特别明显。"""
    image = Image.open(path).convert("RGB")
    array = np.asarray(image)
    content = array.min(axis=2) < 246
    rows = np.where(content.sum(axis=1) > 2)[0]
    cols = np.where(content.sum(axis=0) > 2)[0]
    if rows.size == 0 or cols.size == 0:
        return
    box = (max(0, int(cols[0]) - pad), max(0, int(rows[0]) - pad),
           min(image.width, int(cols[-1]) + pad), min(image.height, int(rows[-1]) + pad))
    cropped = image.crop(box)
    canvas = Image.new("RGB", (cropped.width + pad * 2, cropped.height + pad * 2), "#ffffff")
    canvas.paste(cropped, (pad, pad))
    canvas.save(path, "PNG")


def trim_sides(path: Path, margin: int = 20) -> None:
    """悬浮胶囊的窗口比内容宽很多，按「深色内容占比」把左右空白裁掉。"""
    image = Image.open(path).convert("RGB")
    array = np.asarray(image)
    dark = array.min(axis=2) < 180
    cols = np.where(dark.sum(axis=0) > image.height * 0.15)[0]
    if cols.size == 0:
        return
    left = max(0, int(cols[0]) - margin)
    right = min(image.width, int(cols[-1]) + margin)
    if right - left < image.width - 4:
        image.crop((left, 0, right, image.height)).save(path, "PNG")


def trim_tail(path: Path, margin: int = 24) -> None:
    """对话框窗口本身留了一截空白高度，把尾部纯白裁掉，PDF 里才不浪费版面。"""
    image = Image.open(path).convert("RGB")
    array = np.asarray(image)
    rows = np.where((array.min(axis=2) < 200).sum(axis=1) > 6)[0]
    if rows.size == 0:
        return
    bottom = min(image.height, int(rows[-1]) + margin)
    if bottom < image.height - 4:
        image.crop((0, 0, image.width, bottom)).save(path, "PNG")


def _to_pil(image: QImage) -> Image.Image:
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    return Image.frombytes("RGB", (image.width(), image.height()), bytes(image.constBits()))


def demo_base() -> Image.Image:
    """画一张「色谱报告」示例画面，避免截图里出现别人的桌面/其它软件。"""
    from PIL import ImageDraw, ImageFont

    width, height = 1280, 760
    image = Image.new("RGB", (width, height), "#ffffff")
    draw = ImageDraw.Draw(image)
    font_path = r"C:\Windows\Fonts\msyh.ttc"
    title_font = ImageFont.truetype(font_path, 22)
    body_font = ImageFont.truetype(font_path, 15)
    small_font = ImageFont.truetype(font_path, 13)

    draw.rectangle((0, 0, width, 56), fill="#f6f7f9")
    draw.text((24, 16), "GC-MS 数据分析 · 第 3 讲 报告预览", fill="#1b1b1f", font=title_font)
    draw.text((width - 120, 20), "离线工作站", fill="#6b6b73", font=small_font)
    draw.line((0, 56, width, 56), fill="#e3e4e8", width=1)

    # 左侧参数表
    rows = [("柱温", "80 ℃ → 280 ℃"), ("进样口温度", "250 ℃"), ("载气", "He 1.0 mL/min"),
            ("分流比", "10 : 1"), ("扫描范围", "m/z 50–550"), ("溶剂延迟", "3.0 min")]
    left, top = 40, 100
    for index, (key, value) in enumerate(rows):
        y = top + index * 62
        draw.text((left, y), key, fill="#4a4a52", font=small_font)
        draw.text((left, y + 22), value, fill="#16161a", font=body_font)
        draw.line((left, y + 50, 470, y + 50), fill="#eceef2", width=1)

    # 右侧谱图
    chart_left, chart_top, chart_right, chart_bottom = 520, 110, width - 60, 470
    draw.rectangle((chart_left, chart_top, chart_right, chart_bottom), outline="#e3e4e8")
    for i in range(1, 5):
        y = chart_top + (chart_bottom - chart_top) * i / 5
        draw.line((chart_left, y, chart_right, y), fill="#f2f3f6", width=1)
    points = []
    for x in range(chart_left, chart_right):
        import math
        t = (x - chart_left) / (chart_right - chart_left)
        y = chart_bottom - 40 - 250 * math.exp(-((t - 0.28) ** 2) / 0.0009)             - 180 * math.exp(-((t - 0.55) ** 2) / 0.0006)             - 90 * math.exp(-((t - 0.78) ** 2) / 0.0012)
        points.append((x, y))
    draw.line(points, fill="#0b7a3d", width=2)
    draw.text((chart_left + 8, chart_top + 8), "TIC 总离子流", fill="#4a4a52", font=small_font)

    # 底部结论
    draw.text((520, 500), "结论：保留时间 12.4 min 峰面积异常，疑似进样口衬管污染。",
              fill="#16161a", font=body_font)
    draw.text((520, 532), "处理：更换衬管与隔垫，重新做空白与重复性验证。",
              fill="#5a5a63", font=body_font)
    return image


def shoot_toolbar(app: QApplication) -> None:
    bar = Toolbar()
    bar.show()
    app.processEvents()
    save_widget(bar, "01-toolbar")
    trim_sides(OUT / "01-toolbar.png")
    trim_tail(OUT / "01-toolbar.png", margin=34)
    tip = TipBubble()   # 悬停提示用的是自绘气泡（QToolTip 在工具条上会被立刻收掉）
    text = "录制全屏（含声音设置）"
    tip.set_text(text)
    metrics = tip.fontMetrics()
    tip.resize(metrics.horizontalAdvance(text) + 34, metrics.height() + 20)
    tip.show_at(bar.geometry().topLeft() + QPoint(90, 4))
    app.processEvents()
    save_widget(tip, "02-hover-tip")
    tip.hide()
    bar.hide()


def shoot_record_setup(app: QApplication, settings: dict) -> None:
    settings = dict(settings, title="第 3 讲 · 气相色谱日常维护", subtitle="进样口维护要点")
    dialog = RecordSetupDialog(settings, "region")
    dialog.show()
    app.processEvents()
    save_widget(dialog, "03-record-setup")
    trim_tail(OUT / "03-record-setup.png")
    dialog.close()


def shoot_record_bar(app: QApplication) -> None:
    bar = RecordBar()
    bar.update_stats(754, 96_300_000)   # 12:34、92 MB：像已经录了一会儿
    bar.show()
    app.processEvents()
    bar.set_pen_checked(True)
    bar.set_tool(TOOL_RECT)
    app.processEvents()
    save_widget(bar, "04-record-bar")
    trim_sides(OUT / "04-record-bar.png")
    trim_tail(OUT / "04-record-bar.png", margin=34)
    bar.close()


def shoot_settings(app: QApplication, settings: dict) -> None:
    dialog = SettingsDialog(settings)
    dialog.show()
    app.processEvents()
    save_widget(dialog, "05-settings")
    trim_tail(OUT / "05-settings.png")
    dialog.close()


def shoot_editor(app: QApplication, sample: Image.Image) -> None:
    image = pil_to_qimage(sample).convertToFormat(QImage.Format.Format_RGB32)
    layer = AnnotationLayer(image.width(), image.height())
    layer.set_color("#E5484D")
    layer.set_pen_width(7)
    layer.draw_shape(TOOL_RECT, (image.width() * 0.12, image.height() * 0.18),
                     (image.width() * 0.48, image.height() * 0.44))
    layer.draw_shape(TOOL_ARROW, (image.width() * 0.26, image.height() * 0.76),
                     (image.width() * 0.20, image.height() * 0.34))
    painter = QPainter(image)
    painter.drawImage(0, 0, layer.image())
    painter.end()

    editor = Editor(_to_pil(image), str(OUT), title="标注")
    editor.show()
    app.processEvents()
    editor._select_tool("rect")  # noqa: SLF001
    app.processEvents()
    save_widget(editor, "06-editor")
    editor.close()


def shoot_selector(app: QApplication, sample: Image.Image) -> None:
    """区域选择遮罩：直接合成，避免抓窗带出的脏像素。"""
    width, height = 1000, 620
    scale = 2                      # 2 倍绘制，图里的字才不糊
    canvas = QImage(width * scale, height * scale, QImage.Format.Format_RGB32)
    canvas.fill(QColor("#FFFFFF"))
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.scale(scale, scale)
    painter.drawImage(QRect(0, 0, width, height),
                      pil_to_qimage(sample.resize((width * scale, height * scale))))
    painter.fillRect(QRect(0, 0, width, height), QColor(0, 0, 0, 110))
    selection = QRect(212, 150, 532, 320)
    source = QRectF(selection.x() * scale, selection.y() * scale,
                    selection.width() * scale, selection.height() * scale)
    painter.drawImage(QRectF(selection),
                      pil_to_qimage(sample.resize((width * scale, height * scale))),
                      source)
    accent = QColor("#E5484D")
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(accent, 2))
    painter.drawRect(selection.adjusted(1, 1, -1, -1))

    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor("#FFFFFF"))
    for point in (selection.topLeft(), selection.topRight(),
                  selection.bottomLeft(), selection.bottomRight()):
        painter.drawRect(QRect(point.x() - 3, point.y() - 3, 7, 7))

    font = QFont()
    font.setPixelSize(13)
    painter.setFont(font)
    chip = "533 × 321"
    metrics = painter.fontMetrics()
    w = metrics.horizontalAdvance(chip) + 20
    h = metrics.height() + 12
    chip_rect = QRectF(selection.right() - w, selection.bottom() + 10, w, h)
    painter.setBrush(QColor(28, 28, 32, 235))
    painter.drawRoundedRect(chip_rect, 6, 6)
    painter.setPen(QColor("#FFFFFF"))
    painter.drawText(chip_rect, Qt.AlignCenter, chip)

    hint = "拖拽选择录制区域　·　Esc 取消"
    font.setPixelSize(14)
    painter.setFont(font)
    metrics = painter.fontMetrics()
    w = metrics.horizontalAdvance(hint) + 32
    h = metrics.height() + 16
    hint_rect = QRectF((width - w) / 2, 26, w, h)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(20, 20, 24, 215))
    painter.drawRoundedRect(hint_rect, 9, 9)
    painter.setPen(QColor(255, 255, 255, 230))
    painter.drawText(hint_rect, Qt.AlignCenter, hint)
    painter.end()
    _save_image(canvas, "07-selector")


def shoot_annotate_demo(app: QApplication, sample: Image.Image) -> None:
    """录制中标注的实际效果：画笔 + 强调框 + 箭头都烘进画面。"""
    image = pil_to_qimage(sample).convertToFormat(QImage.Format.Format_RGB32)
    layer = AnnotationLayer(image.width(), image.height())
    layer.set_color("#E5484D")
    layer.set_pen_width(9)
    layer.begin(image.width() * 0.16, image.height() * 0.58)
    for step in range(1, 61):
        layer.extend(image.width() * (0.16 + step * 0.0055),
                     image.height() * (0.58 - step * 0.0022))
    layer.end()
    layer.draw_shape(TOOL_RECT, (image.width() * 0.52, image.height() * 0.22),
                     (image.width() * 0.84, image.height() * 0.46))
    layer.draw_shape(TOOL_ARROW, (image.width() * 0.30, image.height() * 0.24),
                     (image.width() * 0.48, image.height() * 0.30))
    painter = QPainter(image)
    painter.drawImage(0, 0, layer.image())
    painter.end()
    _save_image(image, "08-record-annotate")


def shoot_title_card() -> None:
    frames = render_frames(1920, 1080, "第 3 讲 · 气相色谱日常维护", "进样口维护要点", 15, 0.2)
    frame = next(iter(frames))
    rgb = np.ascontiguousarray(frame[:, :, :3][:, :, ::-1])
    Image.fromarray(rgb, "RGB").save(OUT / "09-title-card.png", "PNG")
    print("saved 09-title-card.png")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)
    font = QFont()
    font.setFamilies(theme.FONT_FAMILIES)
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(theme.qss())

    sample = demo_base()   # 用画出来的示例画面，截图里不出现别人的桌面
    settings = dict(load_settings())
    # 手册里的设置窗口用一套干净的示例值，别把调试路径拍进去
    settings["output_dir"] = r"C:\Users\admin\Videos\MarkRec"
    settings["title"] = "第 3 讲 · 气相色谱日常维护"
    settings["subtitle"] = "进样口维护要点"

    shoot_toolbar(app)
    shoot_record_setup(app, settings)
    shoot_record_bar(app)
    shoot_settings(app, settings)
    shoot_editor(app, sample)
    shoot_selector(app, sample)
    shoot_annotate_demo(app, sample)
    shoot_title_card()
    # 这两个窗口的 grab 结果比真实内容宽出一圈白边，单独裁
    crop_dark(OUT / "02-hover-tip.png")
    for name in ("03-record-setup.png", "05-settings.png",
                 "06-editor.png", "08-record-annotate.png"):
        autocrop(OUT / name)
    print("done ->", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())

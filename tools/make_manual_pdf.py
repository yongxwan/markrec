"""生成《MarkRec 使用说明》PDF（docs/MarkRec-使用说明.pdf）。

用法：python tools/make_manual_pdf.py
依赖：reportlab + Pillow，截图由 tools/make_manual_shots.py 生成到 docs/images/manual/。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    Image,
    KeepTogether,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "docs" / "images" / "manual"
OUT = ROOT / "docs" / "MarkRec-使用说明.pdf"

VERSION = "0.3.11"
ACCENT = colors.HexColor("#0067C0")
INK = colors.HexColor("#16161a")
MUTED = colors.HexColor("#5a5a63")
LINE = colors.HexColor("#e3e4e8")


def register_fonts() -> None:
    """直接用系统自带微软雅黑，中文不会变成方框。"""
    regular = r"C:\Windows\Fonts\msyh.ttc"
    bold = r"C:\Windows\Fonts\msyhbd.ttc"
    pdfmetrics.registerFont(TTFont("YaHei", regular, subfontIndex=0))
    pdfmetrics.registerFont(TTFont("YaHei-Bold", bold, subfontIndex=0))
    pdfmetrics.registerFontFamily("YaHei", normal="YaHei", bold="YaHei-Bold",
                                  italic="YaHei", boldItalic="YaHei-Bold")


STYLES = {}


def build_styles() -> None:
    STYLES["body"] = ParagraphStyle(
        "body", fontName="YaHei", fontSize=9.6, leading=16, textColor=INK,
        spaceAfter=5, alignment=TA_LEFT,
    )
    STYLES["small"] = ParagraphStyle(
        "small", parent=STYLES["body"], fontSize=8.2, leading=13, textColor=MUTED,
    )
    STYLES["h1"] = ParagraphStyle(
        "h1", fontName="YaHei-Bold", fontSize=17, leading=24, textColor=INK,
        spaceBefore=2, spaceAfter=8,
    )
    STYLES["h2"] = ParagraphStyle(
        "h2", fontName="YaHei-Bold", fontSize=11.6, leading=18, textColor=INK,
        spaceBefore=10, spaceAfter=4,
    )
    STYLES["bullet"] = ParagraphStyle(
        "bullet", parent=STYLES["body"], leftIndent=12, bulletIndent=2, spaceAfter=3,
    )
    STYLES["caption"] = ParagraphStyle(
        "caption", parent=STYLES["small"], alignment=TA_CENTER, spaceBefore=2,
    )
    STYLES["cover_title"] = ParagraphStyle(
        "cover_title", fontName="YaHei-Bold", fontSize=34, leading=44,
        textColor=INK, alignment=TA_CENTER,
    )
    STYLES["cover_sub"] = ParagraphStyle(
        "cover_sub", fontName="YaHei", fontSize=13, leading=22,
        textColor=MUTED, alignment=TA_CENTER,
    )


class HRule(Flowable):
    """细分隔线。"""

    def __init__(self, width: float, color=LINE, thickness: float = 0.8):
        super().__init__()
        self.width = width
        self.color = color
        self.thickness = thickness

    def wrap(self, availWidth, availHeight):  # noqa: N802
        self.width = availWidth
        return availWidth, self.thickness + 4

    def draw(self):
        self.canv.setStrokeColor(self.color)
        self.canv.setLineWidth(self.thickness)
        self.canv.line(0, 2, self.width, 2)


class Badge(Flowable):
    """小色块 + 白字，用来标「第 3 讲」这类标签。"""

    def __init__(self, text: str, width: float = 60, height: float = 15,
                 fill=ACCENT, font_size: float = 8.4):
        super().__init__()
        self.text = text
        self.width = width
        self.height = height
        self.fill = fill
        self.font_size = font_size

    def wrap(self, availWidth, availHeight):  # noqa: N802
        return self.width, self.height

    def draw(self):
        self.canv.setFillColor(self.fill)
        self.canv.roundRect(0, 0, self.width, self.height, 7.5, stroke=0, fill=1)
        self.canv.setFillColor(colors.white)
        self.canv.setFont("YaHei", self.font_size)
        self.canv.drawCentredString(self.width / 2, self.height / 2 - 2.6, self.text)


def img(name: str, max_width: float, caption: str = "") -> list:
    """按最大宽度等比缩放插图，可选图注。"""
    path = IMG / name
    if not path.exists():
        raise FileNotFoundError(path)
    with PILImage.open(path) as image:
        width, height = image.size
    # 截图按 3 倍尺寸重绘（3 像素 = 1 磅），缩到版心里还有 220～340 dpi
    draw_width = min(max_width, width / 3.0)
    draw_height = draw_width * height / width
    out = [Image(str(path), width=draw_width, height=draw_height)]
    if caption:
        out.append(Paragraph(caption, STYLES["caption"]))
    out.append(Spacer(1, 8))
    return out


def table(rows: list, widths: list, header: bool = True) -> Table:
    data = []
    for index, row in enumerate(rows):
        style = STYLES["small"] if index == 0 and header else STYLES["body"]
        data.append([Paragraph(cell, style) for cell in row])
    result = Table(data, colWidths=widths, hAlign="LEFT")
    commands = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 0), (-1, -1), 0.5, LINE),
    ]
    if header:
        commands += [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f6f7f9")),
        ]
    result.setStyle(TableStyle(commands))
    return result


def bullets(items: list) -> list:
    return [Paragraph(item, STYLES["bullet"], bulletText="·") for item in items]


def cover() -> list:
    story = [Spacer(1, 90)]
    story.append(Badge("MarkRec", width=96, height=22, font_size=11))
    story += [Spacer(1, 18)]
    story.append(Paragraph("MarkRec 使用说明", STYLES["cover_title"]))
    story += [Spacer(1, 10)]
    story.append(Paragraph("屏幕录制 · 标注 · 截图，一个悬浮小工具条就够", STYLES["cover_sub"]))
    story += [Spacer(1, 40), HRule(120), Spacer(1, 12)]
    story.append(Paragraph(f"版本 {VERSION}　|　Windows 10 / 11 x64", STYLES["cover_sub"]))
    story += [Spacer(1, 160)]
    story.append(Paragraph(
        "本手册按“装上就能用”的顺序写：装好、认识工具条、截图、录屏、调设置。"
        "遇到问题直接翻第 9 节。", STYLES["small"]))
    return story


def section_intro() -> list:
    return [
        Paragraph("1　它能做什么", STYLES["h1"]),
        Paragraph(
            "MarkRec 是一个常驻桌面顶端的小工具条，点两下就能开始录屏或者截图，"
            "录的时候还能直接在画面上画线、拉框、打箭头，把要说的地方圈给听众看。"
            "它的定位很窄：录讲解、录操作、录课件，不需要剪辑，录完就能发出去。", STYLES["body"]),
        Spacer(1, 6),
        table([
            ["能力", "说明"],
            ["录屏", "全屏或框选区域，H.264 + AAC 的 MP4，Windows 自带播放器、浏览器、手机、剪辑软件都能直接放"],
            ["声音", "麦克风 + 电脑播放的声音（可选其一或都录）"],
            ["片头", "录制开头插入 1～3 秒的标题帧，讲课题号、章节标题直接写上去"],
            ["录制中标注", "画笔 / 强调框 / 箭头，笔迹实时合成进视频，不是录像之后再画"],
            ["截图", "全屏、区域、窗口、滚动长截图，另存 / 直接进标注编辑器 / 复制到剪贴板"],
            ["轻量", "工具条不占任务栏，录制时自己也录不进去（系统级排除抓屏）"],
        ], [70, 350]),
        Spacer(1, 12),
        Paragraph("系统要求", STYLES["h2"]),
        *bullets([
            "Windows 10 1809 及以上 / Windows 11，64 位。",
            "4 GB 内存起步；录 4K 建议 8 GB 以上，并留出足够磁盘（见第 7 节体积估算）。",
            "不需要装 Python、不需要显卡编码，编码用的是随包附带的 ffmpeg。",
        ]),
    ]


def section_install() -> list:
    return [
        Paragraph("2　安装与卸载", STYLES["h1"]),
        Paragraph("两种用法，任选其一。", STYLES["body"]),
        Paragraph("安装版（推荐，带开始菜单和桌面快捷方式）", STYLES["h2"]),
        *bullets([
            "双击 <b>MarkRec-0.3.11-x64.msi</b>，一路「下一步」。",
            "选择安装位置那一页可以改目录，默认装在 <b>C:\\Program Files\\MarkRec</b>。",
            "最后一页有个复选框「<b>创建桌面快捷方式</b>」，默认勾上；不想要就取消勾选再点完成。",
            "装完开始菜单里会有 MarkRec，桌面（勾选了的话）也会有一个。",
            "卸载：设置 → 应用 → 已安装的应用 → MarkRec → 卸载；桌面快捷方式会一起清掉。",
        ]),
        Paragraph("免安装版（U 盘、临时机器用）", STYLES["h2"]),
        *bullets([
            "直接运行 <b>MarkRec-Portable-0.3.11-x64.exe</b>，首次启动会自解压到临时目录，慢几秒是正常的。",
            "配置写在 <b>%APPDATA%\\MarkRec\\settings.json</b>，两个版本共用同一份配置。",
        ]),
        Paragraph("第一次启动可能遇到的提示", STYLES["h2"]),
        *bullets([
            "如果系统弹「Windows 已保护你的电脑」，点「更多信息 → 仍要运行」——安装包没有买代码签名证书。",
            "部分杀毒软件会扫描首次解压出来的 200 MB 文件，第一次启动可能慢十几秒，之后就快了。",
        ]),
    ]


def section_ui() -> list:
    return [
        Paragraph("3　认识工具条", STYLES["h1"]),
        Paragraph(
            "启动后屏幕顶部会出现一条悬浮的小胶囊，拖动左边的 <b>M</b> 图标可以把它挪到顺手的位置，"
            "它会记住。鼠标移上去会临时变得不透明，移开一会儿自动变淡，不挡视线。", STYLES["body"]),
        *img("01-toolbar.png", 150 * mm, "图 3-1　悬浮工具条：截图 6 个按钮 + 录制 + 打开目录 / 设置 / 退出"),
        Paragraph("按钮从左到右", STYLES["h2"]),
        table([
            ["按钮", "作用", "快捷键"],
            ["M 图标", "拖动工具条；单击弹出菜单（打开保存目录、设置、退出）", "—"],
            ["截图·全屏", "抓整个屏幕，按设置决定是进编辑器、存文件还是复制到剪贴板", "F1"],
            ["截图·区域", "拖一个框，只抓框里的内容", "F2"],
            ["截图·窗口", "高亮跟随鼠标，单击选中一个窗口来抓", "F3"],
            ["截图·滚动长截图", "抓网页 / 长文档，自动向下滚动并拼接", "F4"],
            ["粘贴截图", "从剪贴板新建一张图，直接进标注编辑器", "F5"],
            ["红色圆点", "开始录制（先弹出录制设置窗口）", "F6"],
            ["摄像机", "录制全屏（跳过设置窗口，直接用上次的配置）", "Ctrl+F6"],
            ["文件夹", "打开录制 / 截图的保存目录", "—"],
            ["齿轮", "设置", "—"],
            ["×", "退出（录制中会先问你）", "—"],
        ], [78, 300, 42]),
        Spacer(1, 10),
        Paragraph(
            "每个按钮鼠标悬停都会弹出中文提示，不用记图标含义：", STYLES["body"]),
        *img("02-hover-tip.png", 105 * mm, "图 3-2　悬停提示：鼠标停住就出现，移开才消失"),
    ]


def section_shot() -> list:
    return [
        Paragraph("4　截图", STYLES["h1"]),
        Paragraph("四种抓法", STYLES["h2"]),
        *bullets([
            "全屏：F1，抓当前显示器整屏。",
            "区域：F2，按住左键拖一个框，松手即抓；拖动过程中框上会实时显示尺寸。",
            "窗口：F3，鼠标移到哪个窗口哪个窗口亮，单击即抓（会自动去掉窗口阴影）。",
            "滚动长截图：F4，拖框圈住要滚动的区域后，程序自己往下滚、自己拼接，"
            "滚不动（到底了、内容没变化）就自动收工。只支持纵向滚动。",
        ]),
        Paragraph("从剪贴板新建", STYLES["h2"]),
        Paragraph(
            "按 F5 或点工具条上的「粘贴截图」，剪贴板里的图片会直接打开在标注编辑器里。"
            "适合把微信、QQ、浏览器里复制的图拿来圈重点再发出去。", STYLES["body"]),
        Paragraph("截图之后去哪儿", STYLES["h2"]),
        Paragraph(
            "设置里可以选三种去向：<b>打开标注编辑器</b>（默认）、<b>直接存文件</b>、<b>复制到剪贴板</b>。"
            "编辑器里能画箭头、方框、荧光笔、马赛克、文字，改完 Ctrl+S 保存或 Ctrl+C 复制。", STYLES["body"]),
        *img("06-editor.png", 168 * mm, "图 4-1　标注编辑器：顶部是工具条，画完 Ctrl+S 保存成 PNG"),
        *img("07-selector.png", 168 * mm, "图 4-2　区域选择：背景压暗，红框里是选中的部分，右上是实时尺寸"),
    ]


def section_record() -> list:
    return [
        Paragraph("5　录屏", STYLES["h1"]),
        Paragraph("开始之前：录制设置窗口", STYLES["h2"]),
        Paragraph(
            "点工具条上的红点（或 F6），先弹出这个窗口，四件事在这里定：录哪儿、要不要片头、录不录声音。", STYLES["body"]),
        *bullets([
            "<b>录制范围</b>：选「全屏」直接录整屏；选「选择区域」后点开始，会让你在屏幕上拖一个框。",
            "<b>片头标题</b>：写了标题就会在开头插入 1～3 秒的标题帧，副标题可留空；两栏都空就不插片头。",
            "<b>麦克风</b>：下拉选设备，选「不录麦克风」就只录画面。",
            "<b>同时录电脑播放的声音</b>：录系统声音（放视频、放音频时用），默认关闭。",
        ]),
        *img("03-record-setup.png", 118 * mm, "图 5-1　开始录制：录制范围 / 片头标题 / 片头停留 / 声音"),
        Paragraph("录制中：控制胶囊", STYLES["h2"]),
        Paragraph(
            "开始录制后屏幕顶部出现黑色胶囊，左边是已录时长和文件体积，右边是标注工具和停止按钮。"
            "胶囊和工具条都做了系统级排除抓屏，不会出现在成片里。", STYLES["body"]),
        *img("04-record-bar.png", 120 * mm, "图 5-2　录制控制条：12:34 / 91.8 MB / 标注 / 画笔 / 强调框 / 箭头 / 清空 / 截图 / 停止"),
        Paragraph("录制中画标注（重点）", STYLES["h2"]),
        Paragraph(
            "先点胶囊上的「<b>标注</b>」进入标注状态（或按 <b>F7</b>），再从「画笔 / 强调框 / 箭头」里挑工具，"
            "然后在画面上按住左键拖。这时候鼠标会被标注层接管，画完点「标注」退出，鼠标就恢复成正常操作。", STYLES["body"]),
        *bullets([
            "画笔：自由画线，适合把一行字、一条曲线划出来。",
            "强调框：拖出一个半透明红框，圈住一块界面或一个参数。",
            "箭头：从起点拖到终点，指哪儿看哪儿。",
            "清空：把当前所有笔迹抹掉，重新说。",
            "截图：录制中途抓一张当前画面（含笔迹），存成 PNG，不影响录制。",
        ]),
        *img("08-record-annotate.png", 168 * mm, "图 5-3　标注的实际效果：箭头、红框、画笔线都直接烧进成片，观众看得见"),
        Paragraph("停止与保存", STYLES["h2"]),
        *bullets([
            "按 <b>F9</b> 或点胶囊上的「停止」，先封装 MP4（几秒到十几秒，看文件大小），然后弹出保存对话框。",
            "对话框里可以改名字、换目录；选过一次之后，下次默认还用这个目录。",
            "直接取消保存也没关系，文件已经在默认目录里了（默认 <b>用户\\Videos\\MarkRec</b>）。",
        ]),
    ]


def section_quality() -> list:
    return [
        Paragraph("6　画质、体积与长时录制", STYLES["h1"]),
        Paragraph("三档分寸", STYLES["h2"]),
        table([
            ["档位", "参数", "体积", "适合"],
            ["省空间", "crf 26 + stillimage", "最小", "长时间录课、发群、网盘存"],
            ["均衡（默认）", "crf 23", "中等", "一般讲解，文字清晰"],
            ["高画质", "crf 22 + medium", "偏大", "后期还要剪辑、放大看细节"],
        ], [70, 130, 50, 150]),
        Spacer(1, 8),
        Paragraph(
            f"{VERSION} 把关键帧间隔从 2 秒放宽到 10 秒。4K 画面一个关键帧就要 300～400 KB，"
            "以前每 2 秒插一个，光关键帧就把码率顶在 1.5 Mbps 以上，而画面其实几乎没动。"
            "实测同一段 28 秒 4K 讲解录像：<b>4.96 MB → 1.27 MB</b>，crf 和 preset 都没动，单帧画质不变。", STYLES["body"]),
        Paragraph("一小时大概多大", STYLES["h2"]),
        table([
            ["场景", "估算体积（每小时）", "备注"],
            ["4K 静态讲解（看文档、讲软件）", "约 150–250 MB", "本轮实测 28 秒 1.27 MB 折算"],
            ["4K 画面变化多（放视频、频繁切窗口）", "约 300–600 MB", "场景切换会自动补关键帧"],
            ["1080p 同内容", "约四分之一", "分辨率按面积折算"],
        ], [150, 110, 150]),
        Spacer(1, 6),
        Paragraph("连续录一小时，注意这几件事", STYLES["h2"]),
        *bullets([
            "磁盘留出至少「估算体积 × 2」的空间：录制时先写临时文件，停止后还要再封装一次。",
            "把保存目录加进杀毒软件的排除列表，避免边写边扫拖慢编码。",
            "电源计划设成「高性能」或至少关闭「硬盘 / 网络休眠」，别让屏幕保护把桌面锁了"
            "（锁屏时系统不允许抓屏，录制会中断）。",
            "4K + 30 fps 在核显机器上可能掉帧，建议默认 15 fps；讲解类内容 15 fps 完全够看。",
            "内存占用稳定在几十 MB 级别，长录主要吃磁盘和一点 CPU。",
        ]),
    ]


def section_settings() -> list:
    return [
        PageBreak(),
        Paragraph("7　设置项", STYLES["h1"]),
        Paragraph("点齿轮打开设置，改完点「保存」。", STYLES["body"]),
        *img("05-settings.png", 96 * mm, "图 7-1　设置窗口：帧率 / 画质 / 声音 / 鼠标光斑 / 片头 / 截图 / 保存位置"),
        table([
            ["项目", "说明"],
            ["帧率", "默认 15 fps。画面动作多可以调 30，4K 下 30 fps 比较吃性能。"],
            ["画质 / 体积", "三档，见上一节。"],
            ["麦克风", "默认设备，或指定某个输入设备。"],
            ["系统声音", "勾上就同时录电脑播放的声音。"],
            ["鼠标光斑", "在鼠标位置画一圈品牌蓝的柔光，观众更容易找到光标。"],
            ["片头标题 / 副标题", "录制的默认标题，每录一次还能在录制窗口里临时改。"],
            ["截图动作", "抓完图之后：进编辑器 / 存文件 / 复制到剪贴板。"],
            ["保存位置", "录制与截图的默认目录；停止录制时还会再问一次。"],
        ], [95, 320]),
    ]


def section_hotkeys() -> list:
    return [
        Paragraph("8　快捷键", STYLES["h1"]),
        table([
            ["快捷键", "作用"],
            ["F6", "打开录制设置窗口"],
            ["Ctrl+F6", "按上次的配置直接开录全屏"],
            ["F7", "进入 / 退出录制中的标注（画笔）"],
            ["F8", "录制中抓一张截图"],
            ["F9", "停止录制并保存"],
            ["F1 / F2 / F3 / F4", "全屏 / 区域 / 窗口 / 滚动长截图"],
            ["F5", "从剪贴板新建一张截图"],
            ["Esc", "退出当前的标注状态，或取消正在拖的选择框"],
        ], [95, 320]),
        Spacer(1, 10),
        Paragraph(
            "快捷键走系统全局热键（RegisterHotKey），不挂键盘钩子；被别的软件占用时工具条会标红。",
            STYLES["body"]),
    ]


def section_faq() -> list:
    return [
        PageBreak(),
        Paragraph("9　常见问题", STYLES["h1"]),
        Paragraph("点开始录制就闪退了", STYLES["h2"]),
        Paragraph(
            "先看崩溃日志：<b>%LOCALAPPDATA%\\MarkRec\\crash.log</b>，最后一段就是出错现场，"
            "把最后几行发给作者即可定位。", STYLES["body"]),
        Paragraph("画了标注，视频里却没有笔迹", STYLES["h2"]),
        Paragraph(
            "先确认真的进了标注状态：点「标注」后按钮变成实心高亮，鼠标指针变成十字。"
            "旧版本在 Windows 上有过一个点击穿透的 bug，画了等于没画，装 0.3.11 以上即可。", STYLES["body"]),
        Paragraph("录出来的文件偏大", STYLES["h2"]),
        Paragraph(
            "先切到「省空间」档，再看帧率是不是设成了 30。", STYLES["body"]),
        Paragraph("启动要等很久才出现工具条", STYLES["h2"]),
        Paragraph(
            "常见原因是杀毒软件在首次扫描解压出来的依赖文件。把安装目录加进排除列表即可；"
            "免安装版每次启动都要解压，等几秒是正常的。", STYLES["body"]),
        Paragraph("锁屏或者切换用户之后录制停了", STYLES["h2"]),
        Paragraph(
            "Windows 在锁屏 / 无交互桌面下不允许抓屏（BitBlt 会被拒绝），这是系统限制。"
            "长时录制前把电源计划里的「关闭显示器 / 睡眠」都关掉。", STYLES["body"]),
        Paragraph("滚动长截图卡住不动", STYLES["h2"]),
        Paragraph(
            "确认选中的区域里确实有可滚动的内容（浏览器正文、PDF、资源管理器列表）。"
            "滚到边界时程序会判断画面不再变化并自动结束；长时间无响应就按 Esc 取消重选。", STYLES["body"]),
    ]


def section_open_source() -> list:
    """开发者向的章节，用户手册不收录，保留函数备查。"""
    return []


class Doc(BaseDocTemplate):
    def __init__(self, filename: str, **kwargs):
        super().__init__(filename, pagesize=A4, **kwargs)
        frame = Frame(20 * mm, 18 * mm, A4[0] - 40 * mm, A4[1] - 36 * mm, id="main")
        self.addPageTemplates([
            PageTemplate(id="cover", frames=[frame]),
            PageTemplate(id="body", frames=[frame], onPage=self._footer),
        ])

    def _footer(self, canvas, doc):
        canvas.saveState()
        canvas.setFont("YaHei", 7.6)
        canvas.setFillColor(MUTED)
        canvas.drawString(20 * mm, 10 * mm, f"MarkRec {VERSION} 使用说明")
        canvas.drawRightString(A4[0] - 20 * mm, 10 * mm, f"{doc.page}")
        canvas.setStrokeColor(LINE)
        canvas.setLineWidth(0.6)
        canvas.line(20 * mm, 13.5 * mm, A4[0] - 20 * mm, 13.5 * mm)
        canvas.restoreState()


def main() -> int:
    register_fonts()
    build_styles()
    story = []
    story += cover()
    story.append(PageBreak())
    story += section_intro()
    story += section_install()
    story += section_ui()
    story += section_shot()
    story += section_record()
    story += section_quality()
    story += section_settings()
    story += section_hotkeys()
    story += section_faq()
    story += section_open_source()

    doc = Doc(str(OUT), title=f"MarkRec {VERSION} 使用说明", author="MarkRec")
    # 封面不显示页脚，正文才显示
    doc.build(story)
    print("saved", OUT, f"{OUT.stat().st_size / 1024 / 1024:.2f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())

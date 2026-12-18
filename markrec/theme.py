"""设计 token 与全局样式表。

设计纪律参考 Apple Human Interface Guidelines（4/8 栅格、圆角阶梯、一屏一个强调色、
阴影极轻、正文对比度 >= 4.5:1），视觉语言在此基础上换成 Win11 Fluent：
亚克力质感的中性底色、系统蓝强调色、Mica 风格分层卡片。

所有色值 / 间距 / 圆角只在这里定义，界面代码不允许散写。
"""

from __future__ import annotations

# ---------- 颜色 ----------
BG_TOP = "#F7F8FA"
BG_BOTTOM = "#EDEFF4"

SURFACE = "rgba(255,255,255,235)"        # 卡片底
SURFACE_SOFT = "rgba(255,255,255,150)"   # 次级卡片 / 区块
BORDER = "rgba(0,0,0,18)"                # 卡片描边
BORDER_STRONG = "rgba(0,0,0,32)"
HOVER = "rgba(0,0,0,16)"
PRESSED = "rgba(0,0,0,28)"

TEXT = "#1B1B1F"
TEXT_SECONDARY = "#5C5C66"
TEXT_TERTIARY = "#8A8A94"
TEXT_DISABLED = "#A8A8B0"

ACCENT = "#0067C0"          # Win11 系统蓝
ACCENT_HOVER = "#1975C5"
ACCENT_PRESSED = "#005A9E"
ACCENT_SOFT = "rgba(0,103,192,26)"

DANGER = "#C42B1C"
REC_RED = "#E23B2E"
OK_GREEN = "#0F7B0F"

# 标注可用笔色（强调色只用于主操作，这里属于语义「标记」色）
PEN_COLORS = ["#E23B2E", "#F2B90D", "#0078D4", "#0F7B0F"]

# ---------- 圆角阶梯（同页面不超过三档）----------
RADIUS_SM = 8
RADIUS_MD = 10
RADIUS_LG = 12
RADIUS_XL = 16

# ---------- 字体 ----------
FONT_FAMILIES = [
    "Microsoft YaHei UI",
    "Microsoft YaHei",
    "Segoe UI Variable Text",
    "Segoe UI",
    "PingFang SC",
    "Noto Sans CJK SC",
    "DejaVu Sans",
]

# ---------- 深色录制胶囊 ----------
BAR_BG = "rgba(28,28,32,238)"
BAR_BORDER = "rgba(255,255,255,26)"
BAR_TEXT = "#FFFFFF"
BAR_SUBTEXT = "rgba(255,255,255,178)"


def qss() -> str:
    """返回全局样式表。字体由 QApplication.setFont 统一设置，这里不写 font-family。"""
    return f"""
    QWidget {{
        color: {TEXT};
        font-size: 13px;
    }}

    /* ---------- 主窗体 ---------- */
    #Root {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                                    stop:0 {BG_TOP}, stop:1 {BG_BOTTOM});
        border: 1px solid {BORDER};
        border-radius: {RADIUS_XL}px;
    }}
    #AppTitle {{ font-size: 14px; font-weight: 600; }}
    #AppVersion {{ color: {TEXT_TERTIARY}; font-size: 11px; }}
    #Tagline {{ color: {TEXT_SECONDARY}; font-size: 12px; }}

    QPushButton#WinBtn {{
        background: transparent;
        border: none;
        border-radius: 6px;
        min-width: 30px; max-width: 30px;
        min-height: 26px; max-height: 26px;
        color: {TEXT_SECONDARY};
        font-size: 13px;
    }}
    QPushButton#WinBtn:hover {{ background: {HOVER}; }}
    QPushButton#WinBtn:pressed {{ background: {PRESSED}; }}
    QPushButton#CloseBtn:hover {{ background: {DANGER}; color: #FFFFFF; }}

    /* ---------- 滚动区（设置窗口） ---------- */
    QScrollArea#SettingsScroll {{ background: transparent; border: none; }}
    QScrollArea#SettingsScroll > QWidget > QWidget {{ background: transparent; }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 0;
    }}
    QScrollBar::handle:vertical {{
        background: rgba(0, 0, 0, 46);
        border-radius: 4px;
        min-height: 30px;
    }}
    QScrollBar::handle:vertical:hover {{ background: rgba(0, 0, 0, 78); }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}

    /* ---------- 卡片 ---------- */
    QFrame#Card {{
        background: {SURFACE};
        border: 1px solid {BORDER};
        border-radius: {RADIUS_LG}px;
    }}
    QLabel#CardTitle {{
        color: {TEXT_SECONDARY};
        font-size: 12px;
        font-weight: 600;
    }}
    QLabel#Hint {{ color: {TEXT_TERTIARY}; font-size: 11px; }}
    QLabel#Value {{ font-size: 13px; }}
    QLabel#StatusOk {{ color: {OK_GREEN}; font-size: 12px; }}
    QLabel#StatusErr {{ color: {DANGER}; font-size: 12px; }}

    /* ---------- 输入控件 ---------- */
    QComboBox, QLineEdit {{
        background: rgba(255,255,255,245);
        border: 1px solid {BORDER};
        border-bottom: 1px solid {BORDER_STRONG};
        border-radius: {RADIUS_SM}px;
        padding: 7px 30px 7px 12px;
        min-height: 22px;
        selection-background-color: {ACCENT_SOFT};
        selection-color: {TEXT};
    }}
    QComboBox:hover, QLineEdit:hover {{ background: #FFFFFF; }}
    QComboBox:focus, QLineEdit:focus {{
        border: 1px solid {ACCENT};
        border-bottom: 2px solid {ACCENT};
        padding-bottom: 6px;
    }}
    QComboBox:disabled, QLineEdit:disabled {{
        background: rgba(0,0,0,8);
        color: {TEXT_DISABLED};
        border-color: {BORDER};
    }}
    QComboBox::drop-down {{ border: none; width: 26px; }}
    QComboBox QAbstractItemView {{
        background: #FFFFFF;
        border: 1px solid {BORDER};
        border-radius: {RADIUS_SM}px;
        padding: 4px;
        outline: 0;
        selection-background-color: {ACCENT_SOFT};
        selection-color: {TEXT};
    }}

    /* ---------- 按钮 ---------- */
    QPushButton#Primary {{
        background: {ACCENT};
        color: #FFFFFF;
        border: none;
        border-radius: {RADIUS_SM}px;
        min-height: 40px;
        padding: 0 20px;
        font-size: 14px;
        font-weight: 600;
    }}
    QPushButton#Primary:hover {{ background: {ACCENT_HOVER}; }}
    QPushButton#Primary:pressed {{ background: {ACCENT_PRESSED}; }}
    QPushButton#Primary:disabled {{
        background: rgba(0,0,0,20);
        color: {TEXT_DISABLED};
    }}

    QPushButton#Secondary {{
        background: rgba(255,255,255,235);
        border: 1px solid {BORDER_STRONG};
        border-radius: {RADIUS_SM}px;
        min-height: 40px;
        padding: 0 16px;
        color: {TEXT};
    }}
    QPushButton#Secondary:hover {{ background: #FFFFFF; border-color: rgba(0,0,0,52); }}
    QPushButton#Secondary:pressed {{ background: rgba(0,0,0,14); }}
    QPushButton#Secondary:disabled {{ color: {TEXT_DISABLED}; border-color: {BORDER}; }}

    QPushButton#Link {{
        background: transparent;
        border: none;
        color: {ACCENT};
        font-size: 12px;
        padding: 2px 4px;
    }}
    QPushButton#Link:hover {{ color: {ACCENT_HOVER}; text-decoration: underline; }}

    QPushButton#Mini {{
        background: rgba(255,255,255,235);
        border: 1px solid {BORDER};
        border-radius: {RADIUS_SM}px;
        min-height: 28px;
        padding: 0 10px;
        font-size: 12px;
        color: {TEXT_SECONDARY};
    }}
    QPushButton#Mini:hover {{ background: #FFFFFF; color: {TEXT}; }}
    QPushButton#Mini:checked {{
        background: {ACCENT_SOFT};
        border-color: {ACCENT};
        color: {ACCENT};
    }}

    /* ---------- 分段控件 ---------- */
    QFrame#Segmented {{
        background: rgba(0,0,0,16);
        border: none;
        border-radius: {RADIUS_SM}px;
    }}
    QPushButton#Segment {{
        background: transparent;
        border: none;
        border-radius: 6px;
        min-height: 26px;
        padding: 0 14px;
        color: {TEXT_SECONDARY};
        font-size: 12px;
    }}
    QPushButton#Segment:hover:!checked {{ color: {TEXT}; }}
    QPushButton#Segment:checked {{
        background: #FFFFFF;
        color: {TEXT};
        font-weight: 600;
    }}

    QToolTip {{
        background: rgba(28, 28, 32, 242);
        color: #FFFFFF;
        border: 1px solid rgba(255, 255, 255, 26);
        border-radius: 7px;
        padding: 6px 10px;
        font-size: 12px;
    }}
    """

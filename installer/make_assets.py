"""生成安装包需要的图标与 WiX 向导位图。

用法：python installer/make_assets.py
产物：markrec/assets/icon.ico、installer/assets/banner.bmp、installer/assets/dialog.bmp
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "markrec" / "assets"
ASSET_DIR = ROOT / "installer" / "assets"

# 版本号只从 markrec/__init__.py 取，避免位图上的版本和代码对不上
VERSION = re.search(
    r'__version__\s*=\s*"([^"]+)"',
    (ROOT / "markrec" / "__init__.py").read_text(encoding="utf-8"),
).group(1)

ACCENT = "#0067C0"
REC_RED = "#E23B2E"
TEXT = "#1B1B1F"
TEXT_SECONDARY = "#5C5C66"
SURFACE = "#F7F8FA"
SURFACE_2 = "#EDF1F7"

CJK_BOLD = ["/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "C:/Windows/Fonts/msyhbd.ttc"]
CJK_REG = ["/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "C:/Windows/Fonts/msyh.ttc"]

# WiX 的 Bitmap 控件会按系统 DPI 拉伸位图（200% 时约 3 倍像素/单位），
# 所以按 3 倍尺寸出图，高分屏下才接近 1:1，不会糊。
SUPERSAMPLE = 3


def font(size: int, bold: bool = False):
    for path in CJK_BOLD if bold else CJK_REG:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size, index=0)
            except Exception:
                continue
    return ImageFont.load_default(size)


def draw_mark(draw: ImageDraw.ImageDraw, x: int, y: int, size: int) -> None:
    """和 assets/icon.svg 一致的标识：蓝色圆角方块 + 显示器轮廓 + 红色录制点。"""
    r = size * 0.22
    draw.rounded_rectangle([x, y, x + size, y + size], radius=r, fill=ACCENT)
    stroke = max(2, round(size * 0.055))
    pad = size * 0.22
    box = [x + pad, y + pad * 0.85, x + size - pad, y + size - pad * 1.5]
    draw.rounded_rectangle(box, radius=size * 0.08, outline="#FFFFFF", width=stroke)
    # 底座
    draw.line(
        [x + size * 0.36, y + size - pad * 0.85, x + size * 0.64, y + size - pad * 0.85],
        fill="#FFFFFF",
        width=stroke,
    )
    dot = size * 0.16
    cx, cy = x + size / 2, y + size * 0.45
    draw.ellipse([cx - dot, cy - dot, cx + dot, cy + dot], fill=REC_RED, outline="#FFFFFF", width=max(2, stroke - 1))


def make_ico() -> Path:
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = []
    for size in sizes:
        img = Image.new("RGBA", (size * 4, size * 4), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw_mark(draw, 0, 0, size * 4)
        images.append(img.resize((size, size), Image.LANCZOS))
    target = ICON_DIR / "icon.ico"
    images[-1].save(target, format="ICO", sizes=[(s, s) for s in sizes])
    return target


def _vgradient(width: int, height: int, top: str, bottom: str) -> Image.Image:
    top_rgb = tuple(int(top[i : i + 2], 16) for i in (1, 3, 5))
    bottom_rgb = tuple(int(bottom[i : i + 2], 16) for i in (1, 3, 5))
    base = Image.new("RGB", (1, height))
    for y in range(height):
        t = y / max(1, height - 1)
        base.putpixel(
            (0, y),
            tuple(round(top_rgb[i] + (bottom_rgb[i] - top_rgb[i]) * t) for i in range(3)),
        )
    return base.resize((width, height))


def make_banner() -> Path:
    """顶部横幅：3 倍超采样，避免高分屏下被 MSI 拉伸放大而发虚。"""
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    s = SUPERSAMPLE
    w, h = 493 * s, 58 * s
    img = _vgradient(w, h, "#FFFFFF", "#EEF2F8").convert("RGB")
    draw = ImageDraw.Draw(img)
    draw_mark(draw, 16 * s, 11 * s, 36 * s)
    draw.text((64 * s, 11 * s), "MarkRec", font=font(21 * s, bold=True), fill=TEXT)
    draw.text((64 * s, 35 * s), "录屏 · 标注 · 截屏", font=font(11 * s), fill=TEXT_SECONDARY)
    draw.line([(0, h - 1), (w, h - 1)], fill="#D6DDE8", width=s)
    target = ASSET_DIR / "banner.bmp"
    img.save(target, "BMP")
    return target


def make_dialog() -> Path:
    """向导背景板：MSI 会按 DPI 把位图放大，所以直接按 3 倍尺寸出图。

    基准样式仍是 493×312（100% DPI 下 1:1），全部坐标 ×3 →
    产物 1479×936，在 200% DPI 的对话框里几乎 1:1 显示，文字不再糊。
    """
    ASSET_DIR.mkdir(parents=True, exist_ok=True)
    s = SUPERSAMPLE
    w, h = 493 * s, 312 * s
    img = _vgradient(w, h, SURFACE, SURFACE_2).convert("RGB")
    draw = ImageDraw.Draw(img)
    # 左侧窄带：让文字区（x≈180px 起）保持干净的浅色
    band = 176 * s
    draw.rectangle([0, 0, band, h], fill="#FFFFFF")
    draw.line([(band, 0), (band, h)], fill="#E1E7F0", width=s)
    draw_mark(draw, 40 * s, 40 * s, 72 * s)
    draw.text((40 * s, 130 * s), "MarkRec", font=font(19 * s, bold=True), fill=TEXT)
    # 版本号不再画进位图：位图是构建时烘死的一次性资源，版本一升就变成「装的 0.3.12、
    # 向导上写着 0.3.2」。现在这块留白，由 MarkRec.wxs 里的 VersionText 控件用
    # {\MR_Version}v$(var.Version) 在运行时画，永远和 MSI 的 Package/@Version 一致。
    draw.text((40 * s, 256 * s), "录屏 · 标注 · 截屏", font=font(10 * s), fill=TEXT_SECONDARY)
    # 存 JPEG：Winodws Installer 的 Bitmap 控件一样吃 .jpg，而 3 倍尺寸的 BMP 进 cab
    # 压不干净（4 MB 未压缩只压到 ~3.5 MB），JPEG 只要一百多 KB，肉眼看不出差别。
    target = ASSET_DIR / "dialog.jpg"
    img.save(target, "JPEG", quality=92, subsampling=0, optimize=True)
    return target


if __name__ == "__main__":
    print("icon  :", make_ico())
    print("banner:", make_banner())
    print("dialog:", make_dialog())

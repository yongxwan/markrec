"""片头标题帧：录制开始时插入约 1.5 秒的标题卡，让视频有明确标题与出处。

只依赖 Pillow，输出 BGRA 原始帧以复用同一条 ffmpeg 管道，因此不需要在成片里做二次剪辑。
"""

from __future__ import annotations

import datetime as _dt
import os
from typing import List

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import APP_NAME, theme

_FONT_CANDIDATES_BOLD = [
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/malgunbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]
_FONT_CANDIDATES_REGULAR = [
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/segoeui.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


def _pick_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    for path in _FONT_CANDIDATES_BOLD if bold else _FONT_CANDIDATES_REGULAR:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size, index=0)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size)
    except Exception:
        return ImageFont.load_default()


def _wrap(text: str, font: ImageFont.FreeTypeFont, max_width: int) -> List[str]:
    text = " ".join(text.split())
    if not text:
        return []
    lines, current = [], ""
    for ch in text:
        trial = current + ch
        if font.getlength(trial) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = ch
    if current:
        lines.append(current)
    return lines[:3]


def _gradient(width: int, height: int, top: tuple, bottom: tuple) -> Image.Image:
    ramp = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    top_arr = np.array(top, dtype=np.float32)
    bottom_arr = np.array(bottom, dtype=np.float32)
    column = top_arr + (bottom_arr - top_arr) * ramp          # (h, 3)
    canvas = np.repeat(column[:, None, :], width, axis=1)     # (h, w, 3)
    return Image.fromarray(canvas.astype(np.uint8), "RGB")


def _hex(color: str) -> tuple:
    color = color.lstrip("#")
    return tuple(int(color[i : i + 2], 16) for i in (0, 2, 4))


def render_frames(
    width: int,
    height: int,
    title: str,
    subtitle: str,
    fps: int,
    seconds: float,
    accent: str = theme.ACCENT,
):
    """逐帧产出标题卡（BGRA, uint8）。生成器：4K 下一帧就是 37 MB，不能一次全算完。

    淡入淡出只算「不同透明度」的那几张（4~5 张），其余帧直接复用同一块缓冲区——
    3840×2400 下每帧全图混合要 0.13~0.28 秒，帧帧都算会让片头比实际时间长好几倍，
    进而把音画拉歪，所以这里必须省。
    """
    total = max(1, int(round(fps * max(seconds, 0.2))))
    bg = _gradient(width, height, _hex("#FBFCFE"), _hex("#E6ECF5"))

    # 轻微的对角柔光，制造 Mica 般的材质感，而不是直接加渐变
    glow = Image.new("L", (width, height), 0)
    gdraw = ImageDraw.Draw(glow)
    radius = int(min(width, height) * 0.75)
    gdraw.ellipse(
        [int(width * 0.55) - radius, -radius // 2, int(width * 0.55) + radius, radius],
        fill=26,
    )
    from PIL import ImageFilter

    glow = glow.filter(ImageFilter.GaussianBlur(max(1, radius // 4)))
    # glow 作为蒙版：灰度 26/255 ≈ 10% 白色叠加，形成极轻的 Mica 材质感
    bg = Image.composite(Image.new("RGB", (width, height), _hex("#FFFFFF")), bg, glow)

    draw = ImageDraw.Draw(bg)
    title = (title or "").strip()
    subtitle = (subtitle or "").strip()

    title_size = int(max(26, min(72, height * 0.062)))
    sub_size = int(max(15, min(30, title_size * 0.42)))
    f_title = _pick_font(title_size, bold=True)
    f_sub = _pick_font(sub_size)
    f_meta = _pick_font(int(max(12, title_size * 0.28)))

    inner = int(width - 2 * max(48, width * 0.08))
    t_lines = _wrap(title, f_title, inner) if title else []
    s_lines = _wrap(subtitle, f_sub, inner) if subtitle else []

    line_h = int(title_size * 1.28)
    sub_h = int(sub_size * 1.6)
    block_h = 12 + 8 + len(t_lines) * line_h + (12 + len(s_lines) * sub_h if s_lines else 0)
    start_y = int(height / 2 - block_h / 2) - int(height * 0.02)

    accent_rgb = _hex(accent)
    bar_w, bar_h = int(max(40, width * 0.032)), 4
    bar_x = width // 2 - bar_w // 2
    draw.rounded_rectangle(
        [bar_x, start_y, bar_x + bar_w, start_y + bar_h], radius=bar_h // 2, fill=accent_rgb
    )

    y = start_y + bar_h + 28
    for line in t_lines:
        w = f_title.getlength(line)
        draw.text(((width - w) / 2, y), line, font=f_title, fill=_hex("#16181D"))
        y += line_h

    if s_lines:
        y += 14
        for line in s_lines:
            w = f_sub.getlength(line)
            draw.text(((width - w) / 2, y), line, font=f_sub, fill=_hex("#5C5C66"))
            y += sub_h

    stamp = _dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    meta = f"{APP_NAME} · {stamp}"
    meta_w = f_meta.getlength(meta)
    draw.text(
        (width - meta_w - int(width * 0.045), height - int(height * 0.06)),
        meta,
        font=f_meta,
        fill=_hex("#98A0AE"),
    )
    logo = "●"
    draw.text(
        (int(width * 0.045), height - int(height * 0.06)),
        logo,
        font=f_meta,
        fill=accent_rgb,
    )
    draw.text(
        (int(width * 0.045) + f_meta.getlength(logo) + 6, height - int(height * 0.06)),
        f"{APP_NAME} 录屏",
        font=f_meta,
        fill=_hex("#98A0AE"),
    )

    base = bg
    white = Image.new("RGB", (width, height), (255, 255, 255))
    # 片头淡入淡出：帧数封顶 5，避免 4K 下逐帧全图混合拖慢实时性
    fade = max(2, min(int(fps * 0.28), 5))
    cache: dict = {}

    def frame_for(alpha: int) -> np.ndarray:
        cached = cache.get(alpha)
        if cached is not None:
            return cached
        rgb = base if alpha >= 255 else Image.blend(white, base, alpha / 255.0)
        rgb_arr = np.asarray(rgb, dtype=np.uint8)
        bgra = np.empty((height, width, 4), dtype=np.uint8)
        bgra[..., 0] = rgb_arr[..., 2]
        bgra[..., 1] = rgb_arr[..., 1]
        bgra[..., 2] = rgb_arr[..., 0]
        bgra[..., 3] = 255
        cache[alpha] = bgra
        return bgra

    for i in range(total):
        alpha = 255
        if i < fade:
            alpha = round(255 * (i + 1) / fade)
        elif i >= total - fade:
            alpha = round(255 * max(0.0, (total - i) / fade))
        yield frame_for(alpha)

"""性能与鲁棒性压测：接近真实 4K/2K 的选区尺寸，看每帧定位耗时与拼接准度。

用法：python tools\bench_stitch.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from markrec.capture.scroller import _find_anchor, _gray, stitch_scrolls  # noqa: E402


def font(size: int):
    for p in ("C:/Windows/Fonts/msyh.ttc",):
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size, index=0)
            except Exception:
                pass
    return ImageFont.load_default(size)


def make_page(width: int, height: int, repetitive: bool) -> Image.Image:
    page = Image.new("RGB", (width, height), (255, 255, 255))
    d = ImageDraw.Draw(page)
    f = font(24)
    y = 30
    i = 0
    while y < height - 40:
        text = "同一行内容反复出现，用来考验匹配" if repetitive else f"{i:04d} 第 {i} 行不同的内容 {i * 37 % 9973}"
        d.text((260, y), text, font=f, fill=(40, 44, 52))
        y += 34
        i += 1
    d.rectangle([0, 0, 240, page.height], fill=(247, 248, 250))
    d.line([(240, 0), (240, page.height)], fill=(226, 229, 235), width=1)
    return page


def run_fixed_sidebar(width: int, vh: int, frames_n: int, step: int, sidebar: int = 420) -> None:
    """真实网页的样子：左侧侧栏固定不动，只有右边正文滚动（用户遇到重复的场景）。"""
    body = make_page(max(80, width - sidebar), vh + step * frames_n + 40, False)
    frames = []
    for i in range(frames_n):
        page = Image.new("RGB", (width, vh + step * frames_n + 40), (250, 250, 252))
        page.paste(body, (sidebar, 0))
        d = ImageDraw.Draw(page)
        d.rectangle([0, 0, sidebar - 1, page.height], fill=(247, 248, 250))
        f = font(22)
        for j, name in enumerate(("豆包工作", "AI 创作", "历史会话", "设置")):
            d.text((28, 40 + j * 46), f"{name} {j}", font=f, fill=(60, 66, 78))
        d.line([(sidebar, 0), (sidebar, page.height)], fill=(226, 229, 235), width=1)
        frames.append(page.crop((0, i * step, width, i * step + vh)))

    canvas = _gray(frames[0])
    hint = None
    t0 = time.perf_counter()
    hits = 0
    for frame in frames[1:]:
        g = _gray(frame)
        k, score = _find_anchor(canvas, g, 90, hint)
        overlap = canvas.shape[0] - k if k >= 0 else 0
        hits += 1 if overlap == vh - step else 0
        if score <= 0.01 and k >= 0:
            hint = frame.height - overlap
        canvas = np.vstack([canvas, g[max(0, overlap):]])
    dt = (time.perf_counter() - t0) / max(1, len(frames) - 1)
    stitched = stitch_scrolls(frames)
    expect = vh + step * (frames_n - 1)
    print(f"{width}x{vh} 固定侧栏 帧={frames_n} 步长={step} | 定位正确 {hits}/{frames_n - 1} | "
          f"每帧 {dt * 1000:.0f} ms | 高度 {stitched.height} / 期望 {expect} "
          f"{'OK' if abs(stitched.height - expect) <= 2 else 'FAIL'}")


def run(width: int, vh: int, frames_n: int, step: int, repetitive: bool) -> None:
    page = make_page(width, vh + step * frames_n + 40, repetitive)
    frames = [page.crop((0, i * step, width, i * step + vh)) for i in range(frames_n)]
    canvas = _gray(frames[0])
    hint = None
    t0 = time.perf_counter()
    hits = 0
    for frame in frames[1:]:
        g = _gray(frame)
        k, score = _find_anchor(canvas, g, 90, hint)
        overlap = canvas.shape[0] - k if k >= 0 else 0
        ok = overlap == vh - step
        hits += 1 if ok else 0
        if score <= 0.01 and k >= 0:
            hint = frame.height - overlap
        canvas = np.vstack([canvas, g[max(0, overlap):]])
    dt = (time.perf_counter() - t0) / max(1, len(frames) - 1)
    t1 = time.perf_counter()
    stitched = stitch_scrolls(frames)
    dt2 = time.perf_counter() - t1
    expect = vh + step * (frames_n - 1)
    print(f"{width}x{vh} 帧={frames_n} 步长={step} 重复内容={'是' if repetitive else '否'} | "
          f"定位正确 {hits}/{frames_n - 1} | 每帧 {dt * 1000:.0f} ms | 拼接总耗时 {dt2:.1f}s | "
          f"高度 {stitched.height} / 期望 {expect} {'OK' if abs(stitched.height - expect) <= 2 else 'FAIL'}")


if __name__ == "__main__":
    run(900, 620, 13, 300, False)
    run(1920, 1080, 13, 700, False)
    run(1920, 1080, 25, 640, False)
    run(1920, 1080, 13, 700, True)
    run(2560, 1440, 11, 900, False)
    run_fixed_sidebar(2250, 1200, 13, 760)
    run_fixed_sidebar(1600, 900, 20, 520)

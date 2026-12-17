"""诊断滚动截图的拼接：造一页「真实网页」并模拟不规则滚动，看拼接准不准。

用法：python tools\diag_stitch.py
输出：报告每帧的偏移、拼接高度与期望的差、重复区块检测结果，
     并在 %TEMP%\markrec_stitch 里留下拼接结果便于肉眼核对。
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from markrec.capture.scroller import stitch_scrolls  # noqa: E402

OUT = Path(tempfile.gettempdir()) / "markrec_stitch"
OUT.mkdir(parents=True, exist_ok=True)


def font(size: int):
    for p in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"):
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size, index=0)
            except Exception:
                pass
    return ImageFont.load_default(size)


def make_page(width=900, height=4000) -> Image.Image:
    """模拟一个网页：左侧固定侧栏（每帧都一样）、右侧正文、若干段落和空白带。"""
    page = Image.new("RGB", (width, height), (255, 255, 255))
    d = ImageDraw.Draw(page)
    f_body = font(19)
    f_side = font(20)
    f_title = font(28)

    # 正文：标题 + 段落，行高 30，段间留白 40
    y = 40
    n = 0
    while y < height - 60:
        if n % 7 == 0:
            d.text((250, y), f"第 {n // 7 + 1} 节　色谱维护要点", font=f_title, fill=(24, 24, 28))
            y += 54
        for _ in range(4):
            if y > height - 40:
                break
            d.text((250, y), f"{n:03d}  进样口隔垫、衬管、分流平板与压力传感器的检查顺序", font=f_body,
                   fill=(48, 48, 56))
            y += 30
            n += 1
        y += 34
    # 一段纯空白（真实网页里很常见），正是误匹配的高发区
    d.rectangle([250, 1500, width - 40, 1650], fill=(255, 255, 255))

    # 左侧固定侧栏：每帧位置固定，不随滚动移动
    d.rectangle([0, 0, 220, height], fill=(247, 248, 250))
    d.line([(220, 0), (220, height)], fill=(225, 228, 234), width=1)
    sy = 30
    for item in ("新对话", "工作台", "AI 创作", "定时任务", "插件 · 技能", "资料库"):
        d.text((36, sy), item, font=f_side, fill=(30, 30, 36))
        sy += 46
    return page


def frames_from(page: Image.Image, viewport_h: int, steps) -> list[Image.Image]:
    frames, y = [], 0
    frames.append(page.crop((0, 0, page.width, viewport_h)))
    for step in steps:
        if y + step + viewport_h > page.height:
            break
        y += step
        frames.append(page.crop((0, y, page.width, y + viewport_h)))
    return frames


def duplicate_rows(stitched: Image.Image, viewport_h: int) -> list[tuple[int, int]]:
    """找出拼接结果里「整段重复」的接缝：接缝上方 120 行与下方 120 行几乎一样。"""
    g = stitched.convert("L")
    px = g.load()
    hits = []
    for y in range(120, g.height - 120, 4):
        same = 0
        diff = 0
        for yy in range(120):
            row_a = [px[x, y - 120 + yy] for x in range(0, g.width, 6)]
            row_b = [px[x, y + yy] for x in range(0, g.width, 6)]
            if all(abs(a - b) <= 12 for a, b in zip(row_a, row_b)):
                same += 1
            else:
                diff += 1
        if same > 110 and diff < 10:
            hits.append((y, 0))
    # 合并相邻命中
    merged: list[tuple[int, int]] = []
    for y, _ in hits:
        if merged and y - merged[-1][1] <= 12:
            merged[-1] = (merged[-1][0], y)
        else:
            merged.append((y, y))
    return merged


def trace(frames, truth) -> None:
    """逐帧打印定位结果，方便和 ground truth 对照。"""
    import numpy as np

    from markrec.capture.scroller import _find_anchor, _gray, _MATCH_OK

    canvas = _gray(frames[0])
    hint = None
    for i, frame in enumerate(frames[1:], start=1):
        g = _gray(frame)
        k, score = _find_anchor(canvas, g, 90, hint)
        overlap = canvas.shape[0] - k if k >= 0 else -1
        step = frame.height - overlap if overlap > 0 else -1
        expect = truth[i] - truth[i - 1]
        print(f"  帧{i:02d} k={k:5d} 误差={score:.4f} 位移={step:4d} 真值={expect:4d} "
              f"{'OK' if step == expect else '✗'}")
        if score <= _MATCH_OK and k >= 0:
            hint = step if hint is None else int(round(hint * 0.5 + step * 0.5))
        add = np.asarray(frame.convert("L"))[max(0, overlap):]
        canvas = np.vstack([canvas, add])


def main() -> int:
    viewport_h = 620
    page = make_page()
    # 不规则步长：模拟惯性滚动、网页内锚点吸附导致的实际位移不等于滚轮量
    steps = [300, 258, 322, 190, 300, 296, 308, 180, 300, 300, 244, 300]
    frames = frames_from(page, viewport_h, steps)
    expected = viewport_h + sum(steps[: len(frames) - 1])
    stitched = stitch_scrolls(frames)
    stitched.save(OUT / "stitched.png")
    page.save(OUT / "page.png")
    dups = duplicate_rows(stitched, viewport_h)
    truth = [0]
    for s in steps[: len(frames) - 1]:
        truth.append(truth[-1] + s)
    trace(frames, truth)
    print(f"帧数={len(frames)}  期望高度≈{expected}  实际={stitched.height}  "
          f"差值={stitched.height - expected}")
    print(f"重复接缝：{len(dups)} 处 {dups[:6]}")
    return 0 if abs(stitched.height - expected) <= 8 and not dups else 1


if __name__ == "__main__":
    raise SystemExit(main())

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np
from PIL import Image, ImageDraw
from markrec.capture.scroller import _find_anchor, stitch_scrolls

def make_tall(width=420, height=1500):
    img = Image.new("RGB", (width, height), (250, 250, 252))
    d = ImageDraw.Draw(img)
    for y in range(0, height, 20):
        d.line([(0, y), (width, y)], fill=(236, 238, 242))
    for i in range(30):
        y = 30 + i * 48
        d.rectangle([26, y, width - 26, y + 26], fill=(255, 255, 255), outline=(210, 214, 220))
        d.text((36, y + 7), f"row {i:02d}  MarkRec scrolling capture", fill=(40, 44, 52))
    return img

tall = make_tall()
vh, step = 340, 300
frames = [tall.crop((0, y, tall.width, y + vh)) for y in range(0, tall.height - vh + 1, step)]
canvas = np.asarray(frames[0].convert("RGB"))
print("frames", len(frames), "canvas", canvas.shape)
for i, f in enumerate(frames[1:], 1):
    arr = np.asarray(f.convert("RGB"))
    for probe in (60, 24, 10):
        k, score = _find_anchor(canvas, arr, probe)
        print(f"  frame{i} probe{probe}: k={k} score={score:.2f} (期望 k={i*step})")
        if score <= 12:
            break
    canvas = np.asarray(stitch_scrolls([Image.fromarray(canvas), f]))
    print("   canvas ->", canvas.shape)

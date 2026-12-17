"""开发用自检：不依赖人手点界面，验证截图、拼接、录制三条主链路。

用法：python tools/selftest.py
产出：%TEMP%\\markrec_selftest\\ 下的截图与 MP4
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402
from PySide6.QtCore import QCoreApplication, QRect  # noqa: E402

from markrec.capture.scroller import stitch_scrolls  # noqa: E402
from markrec.ffmpeg_utils import find_ffmpeg  # noqa: E402
from markrec.recorder import RecordConfig, Recorder  # noqa: E402
from markrec.shot import Geometry, grab_physical, save_image  # noqa: E402

OUT = Path(tempfile.gettempdir()) / "markrec_selftest"


def make_tall_image(width=420, height=1500) -> Image.Image:
    image = Image.new("RGB", (width, height), (250, 250, 252))
    draw = ImageDraw.Draw(image)
    for y in range(0, height, 20):
        draw.line([(0, y), (width, y)], fill=(236, 238, 242))
    for i in range(30):
        y = 30 + i * 48
        draw.rectangle([26, y, width - 26, y + 26], fill=(255, 255, 255), outline=(210, 214, 220))
        draw.text((36, y + 7), f"row {i:02d}  MarkRec scrolling capture", fill=(40, 44, 52))
    return image


def test_stitch() -> bool:
    tall = make_tall_image()
    viewport_h = 340
    step = 300
    frames = []
    for y in range(0, tall.height - viewport_h + 1, step):
        frames.append(tall.crop((0, y, tall.width, y + viewport_h)))
    stitched = stitch_scrolls(frames)
    expected = (len(frames) - 1) * step + viewport_h
    ok = abs(stitched.height - expected) <= 60
    print(f"[stitch] frames={len(frames)} 拼接高度={stitched.height} 期望≈{expected} "
          f"{'OK' if ok else 'FAIL'}")
    if not ok:
        stitched.save(OUT / "stitched.png")
    return ok


def test_screenshot() -> bool:
    geo = Geometry.current()
    rect = geo.to_physical(geo.logical)
    image = grab_physical(rect)
    path = save_image(image, str(OUT), prefix="selftest")
    ok = path.exists() and path.stat().st_size > 1024
    print(f"[shot] {image.size} -> {path.name} ({path.stat().st_size // 1024} KB) "
          f"{'OK' if ok else 'FAIL'}")
    return ok


def test_record(app, seconds: float = 2.0) -> bool:
    if find_ffmpeg() is None:
        print("[record] 跳过：没有 ffmpeg")
        return False
    from PySide6.QtCore import QTimer

    region = {"left": 80, "top": 80, "width": 640, "height": 360}
    cfg = RecordConfig(
        monitor=region, region=region, fps=20, out_dir=str(OUT), title="", system_audio=False,
    )
    recorder = Recorder()
    done = {"path": None, "error": None}

    recorder.finished.connect(lambda p: (done.__setitem__("path", p), app.quit()))
    recorder.failed.connect(lambda m: (done.__setitem__("error", m), app.quit()))
    if not recorder.start(cfg, None):
        print("[record] 启动失败")
        return False

    QTimer.singleShot(int(seconds * 1000), recorder.stop)
    QTimer.singleShot(int(seconds * 1000) + 60_000, app.quit)   # 兜底超时
    app.exec()

    if done["error"] or not done["path"]:
        print(f"[record] FAIL：{done['error']}")
        return False
    path = Path(done["path"])
    probe = subprocess.run(
        [find_ffmpeg(), "-i", str(path), "-f", "null", "-"],
        capture_output=True, text=True, errors="ignore",
    )
    info = [line for line in probe.stderr.splitlines() if "Stream #0" in line]
    print(f"[record] {path.name} ({path.stat().st_size // 1024} KB)")
    for line in info:
        print("         " + line.strip())
    return path.stat().st_size > 20_000


def test_audio() -> None:
    """系统声音（WASAPI 环回）能不能开起来并落下文件，只做尝试不判失败。"""
    try:
        from markrec.audio import AudioCapture

        capture = AudioCapture(mic_enabled=False, system_enabled=True)
        started = capture.start(OUT / "mic.wav", OUT / "system.wav")
        time.sleep(1.5)
        tracks = capture.stop()
        sizes = [(p.name, p.stat().st_size) for p in tracks]
        print(f"[audio] started={bool(started)} tracks={sizes} notes={capture.notes}")
    except Exception as exc:  # noqa: BLE001
        print(f"[audio] 跳过：{exc}")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    app = QCoreApplication(sys.argv)
    results = [test_stitch(), test_screenshot(), test_record(app)]
    test_audio()
    print("\n结果：", "全部通过" if all(results) else "有失败项")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())

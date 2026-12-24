"""录制核心：抓帧 -> 合成标注 -> 管道写 ffmpeg，最后把麦克风 WAV 封装进 MP4。"""

from __future__ import annotations

import datetime as _dt
import shutil
import tempfile
import threading
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
from PySide6.QtCore import QObject, Signal

try:
    import mss
except Exception:  # pragma: no cover
    mss = None

from PIL import Image

from .annotations import AnnotationLayer, LayerCompositor
from .audio import AudioCapture
from .cursor_spotlight import CursorSpotlight, cursor_position
from .ffmpeg_utils import (
    DEFAULT_QUALITY,
    FFmpegWriter,
    encoder_settings,
    find_ffmpeg,
    mux_audio,
    remux_faststart,
)
from .titlecard import render_frames


@dataclass
class RecordConfig:
    monitor: dict
    fps: int = 30
    mic_device: Optional[int] = None
    mic_name: str = ""
    out_dir: str = ""
    title: str = ""
    subtitle: str = ""
    title_seconds: float = 1.6
    quality: str = DEFAULT_QUALITY    # compact / balanced / high
    region: Optional[dict] = None      # 物理像素矩形；给了就只录这块（区域录制）
    system_audio: bool = False          # 是否混入电脑播放的声音
    cursor_spotlight: bool = True       # 鼠标位置画一圈光晕（观众才找得到光标）
    cursor_spotlight_color: tuple = (0, 103, 192)  # 光晕 RGB，默认品牌蓝 #0067C0

    def capture_rect(self) -> dict:
        source = self.region or self.monitor
        return {
            "left": int(source["left"]),
            "top": int(source["top"]),
            "width": int(source["width"]),
            "height": int(source["height"]),
        }

    @property
    def wants_mic(self) -> bool:
        return bool(self.mic_name) or self.mic_device is not None


def _timestamp() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for i in range(2, 999):
        candidate = path.with_name(f"{stem}_{i}{suffix}")
        if not candidate.exists():
            return candidate
    return path


class Recorder(QObject):
    started = Signal(str)          # 输出文件路径
    tick = Signal(float, int)      # 已录制秒数, 临时文件字节数
    # 收尾阶段进度：百分比 0–100（-1 = 进度不可知，只显示阶段文字），阶段文字
    finalizing = Signal(int, str)
    finished = Signal(str)         # 最终文件路径
    failed = Signal(str)
    notice = Signal(str)           # 非致命提示（例如麦克风不可用）

    def __init__(self, parent=None):
        super().__init__(parent)
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._elapsed = 0.0
        self._output: Optional[Path] = None
        self._recording = False

    # ---------- 对外接口 ----------
    @property
    def recording(self) -> bool:
        return self._recording

    @property
    def elapsed(self) -> float:
        with self._lock:
            return self._elapsed

    @property
    def output_path(self) -> Optional[Path]:
        return self._output

    def start(self, cfg: RecordConfig, layer: Optional[AnnotationLayer] = None) -> bool:
        if self._recording:
            return False
        if find_ffmpeg() is None:
            self.failed.emit("没有找到 ffmpeg，请先安装或在设置里指定路径（见 README）")
            return False
        out_dir = Path(cfg.out_dir or ".").expanduser()
        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            self.failed.emit(f"输出目录不可写：{exc}")
            return False

        self._stop_event.clear()
        self._recording = True
        self._output = _unique(out_dir / f"MarkRec_{_timestamp()}.mp4")
        self._thread = threading.Thread(target=self._run, args=(cfg, layer), daemon=True)
        self._thread.start()
        return True

    def stop(self, wait: bool = False) -> None:
        self._stop_event.set()
        if wait and self._thread is not None:
            self._thread.join(timeout=120)
            self._thread = None

    # ---------- 工作线程 ----------
    def _run(self, cfg: RecordConfig, layer: Optional[AnnotationLayer]) -> None:
        tmp_dir = Path(tempfile.mkdtemp(prefix="markrec_"))
        video_tmp = tmp_dir / "video.mp4"
        mic_tmp = tmp_dir / "mic.wav"
        system_tmp = tmp_dir / "system.wav"
        ffmpeg = find_ffmpeg()
        audio: Optional[AudioCapture] = None
        writer: Optional[FFmpegWriter] = None
        compositor = LayerCompositor()
        output = self._output

        try:
            # 给主界面一点时间让开，避免把自己的窗口录进前几帧
            time.sleep(0.25)
            source = cfg.capture_rect()
            width = int(source["width"]) - int(source["width"]) % 2
            height = int(source["height"]) - int(source["height"]) % 2
            if width < 16 or height < 16:
                raise RuntimeError("录制区域太小（至少 16×16）")
            region = {
                "left": int(source["left"]),
                "top": int(source["top"]),
                "width": width,
                "height": height,
            }
            fps = max(5, int(cfg.fps))

            preset, crf, tune = encoder_settings(cfg.quality)
            writer = FFmpegWriter(
                ffmpeg, video_tmp, width, height, fps, crf=crf, preset=preset, tune=tune
            )

            if cfg.wants_mic or cfg.system_audio:
                audio = AudioCapture(
                    mic_device=cfg.mic_device,
                    mic_enabled=cfg.wants_mic,
                    system_enabled=cfg.system_audio,
                )
                if not audio.start(mic_tmp, system_tmp):
                    for note in audio.notes:
                        self.notice.emit(note)
                    if not cfg.wants_mic and not cfg.system_audio:
                        audio = None
                else:
                    for note in audio.notes:
                        self.notice.emit(note)

            self.started.emit(str(output))

            # 片头标题帧：直接写进同一条编码管道，成片里剪辑点干净
            if cfg.title.strip() and cfg.title_seconds > 0:
                for frame in render_frames(
                    width, height, cfg.title, cfg.subtitle, fps, cfg.title_seconds
                ):
                    writer.write(frame)
                    self._written_update(writer.frames_written, fps, video_tmp)
                    # 停得比片头还快时，至少留下这一帧，不产出空文件
                    if self._stop_event.is_set():
                        break

            self._capture_loop(region, fps, writer, layer, compositor, video_tmp, cfg)

            # ---- 收尾：从这里开始界面进入「保存中」状态，逐步报进度 ----
            frames = writer.frames_written
            duration = frames / float(fps) if fps else 0.0

            def report(percent: float, stage: str) -> None:
                if percent is None or percent < 0:
                    value = -1
                else:
                    value = int(round(max(0.0, min(1.0, percent)) * 99))
                self.finalizing.emit(value, stage)

            if audio is not None:
                report(-1, "写入音轨")
            tracks = audio.stop() if audio is not None else []

            report(-1, "结束编码")
            writer.close()
            writer = None

            if tracks:
                try:
                    mux_audio(
                        ffmpeg, video_tmp, tracks, output,
                        duration=duration,
                        on_progress=lambda p: report(p, "封装音轨"),
                    )
                except Exception as exc:
                    self.notice.emit(f"音频封装失败，已保留无声视频：{exc}")
                    report(-1, "封装音轨")
                    remux_faststart(
                        ffmpeg, video_tmp, output,
                        duration=duration,
                        on_progress=lambda p: report(p, "整理文件索引"),
                    )
            else:
                remux_faststart(
                    ffmpeg, video_tmp, output,
                    duration=duration,
                    on_progress=lambda p: report(p, "整理文件索引"),
                )
            if not output.exists() or output.stat().st_size == 0:
                raise RuntimeError("编码结果为空，请检查 ffmpeg 是否完整")
            self.finished.emit(str(output))
        except Exception as exc:  # noqa: BLE001
            if audio is not None:
                try:
                    audio.stop()
                except Exception:
                    pass
            if writer is not None:
                writer.abort()
            detail = writer.error_text() if writer is not None else ""
            message = f"{exc}"
            if detail and detail not in message:
                message = f"{message}（{detail}）"
            traceback.print_exc()
            self.failed.emit(message)
        finally:
            self._recording = False
            self._stop_event.clear()
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _capture_loop(
        self,
        region: dict,
        fps: int,
        writer: FFmpegWriter,
        layer: Optional[AnnotationLayer],
        compositor: LayerCompositor,
        video_tmp: Path,
        cfg: RecordConfig,
    ) -> None:
        interval = 1.0 / fps
        sct = mss.mss()
        spotlight = None
        if cfg.cursor_spotlight:
            # 半径随画面短边缩放，只做「小光斑」：1080p 约 22 px，4K 约 40 px。
            # 之前的 0.061 是 66/120 px，挡住内容太多，缩到三分之一。
            spotlight = CursorSpotlight(
                radius=int(min(region["width"], region["height"]) * 0.0203),
                color=cfg.cursor_spotlight_color,
            )
        left, top = int(region["left"]), int(region["top"])
        try:
            start = time.perf_counter()
            written = writer.frames_written
            last_tick = start
            last_frame = None
            while not self._stop_event.is_set():
                shot = sct.grab(region)
                frame = np.asarray(shot)  # BGRA, 高度已按偶数裁剪
                if layer is not None and layer.version:
                    layer.composite_into(frame, compositor)
                if spotlight is not None:
                    pos = cursor_position()
                    if pos is not None:
                        # 光晕要跟着这一帧的内容走，所以补帧时用的是同一帧
                        spotlight.apply(frame, pos[0] - left, pos[1] - top)
                writer.write(frame)
                written += 1
                last_frame = frame

                now = time.perf_counter()
                target = start + written * interval
                if now < target:
                    time.sleep(min(target - now, interval))
                else:
                    # 落后于时间轴（4K 抓帧/编码慢）时一次补齐所有欠帧，
                    # 而不是每轮只补一帧——否则欠的时间永远追不回来，成片会比真实时长短
                    behind = now - target
                    missing = int(behind / interval)
                    for _ in range(min(missing, fps * 4)):
                        if self._stop_event.is_set():
                            break
                        writer.write(frame)
                        written += 1
                    if missing:
                        now = time.perf_counter()

                if now - last_tick >= 0.4:
                    last_tick = now
                    self._written_update(written, fps, video_tmp)

            # 收尾补齐：让视频时长严格对齐真实录制时长，音轨就不会越走越前
            if last_frame is not None:
                elapsed = time.perf_counter() - start
                pad = 0
                while written < int(elapsed * fps) and pad < fps * 4:
                    writer.write(last_frame)
                    written += 1
                    pad += 1
        finally:
            self._close_quietly(sct)

    def _written_update(self, written: int, fps: int, video_tmp: Path) -> None:
        elapsed = written / max(fps, 1)
        with self._lock:
            self._elapsed = elapsed
        try:
            size = video_tmp.stat().st_size if video_tmp.exists() else 0
        except Exception:
            size = 0
        self.tick.emit(elapsed, size)

    @staticmethod
    def _close_quietly(obj) -> None:
        try:
            obj.close()
        except Exception:
            pass


def capture_screenshot(
    monitor: dict,
    out_dir: str,
    layer: Optional[AnnotationLayer] = None,
) -> Path:
    """抓当前屏幕（含标注）另存为 PNG。"""
    if mss is None:
        raise RuntimeError("缺少 mss，无法截屏")
    region = {
        "left": int(monitor["left"]),
        "top": int(monitor["top"]),
        "width": int(monitor["width"]),
        "height": int(monitor["height"]),
    }
    with mss.mss() as sct:
        shot = sct.grab(region)
        frame = np.array(shot)
    if layer is not None and layer.version:
        layer.composite_into(frame, LayerCompositor())
    rgb = np.ascontiguousarray(frame[:, :, :3][:, :, ::-1])
    image = Image.fromarray(rgb, "RGB")
    target = _unique(Path(out_dir).expanduser() / f"MarkRec_{_timestamp()}.png")
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, "PNG")
    return target

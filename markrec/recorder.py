"""录制核心：抓帧 -> 合成标注 -> 管道写 ffmpeg，最后把麦克风 WAV 封装进 MP4。"""

from __future__ import annotations

import datetime as _dt
import queue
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
from .fastgrab import LAST_ERRORS, make_grabber
from .ffmpeg_utils import (
    DEFAULT_QUALITY,
    ENCODER_LABELS,
    FFmpegWriter,
    detect_encoder,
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
    encoder: str = "auto"               # auto = 有硬件编码就用，software = 强制 x264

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
        self.encoder_name = ""     # 本次录制实际用的编码器（记日志/排查用）
        self.last_stats: dict = {}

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
            encoder = detect_encoder(ffmpeg, cfg.encoder)
            writer = FFmpegWriter(
                ffmpeg, video_tmp, width, height, fps,
                crf=crf, preset=preset, tune=tune, encoder=encoder,
            )
            self.encoder_name = encoder
            self.started.emit(str(output))

            # 音频先开：环回设备打开要 ~1 秒，如果放在片头之后，这一秒里抓不到帧，
            # 片头会被拉长到两秒（0.3.23 就是这样）。音频先开、再写片头，
            # 片头时长才是准的，音轨对齐也有确定的 0 点。
            if cfg.wants_mic or cfg.system_audio:
                audio = AudioCapture(
                    mic_device=cfg.mic_device,
                    mic_enabled=cfg.wants_mic,
                    system_enabled=cfg.system_audio,
                )
                if not audio.start(mic_tmp, system_tmp):
                    for note in audio.notes:
                        self.notice.emit(note)
                    audio = None
                else:
                    for note in audio.notes:
                        self.notice.emit(note)
            audio_starts = []

            # 片头标题帧：直接写进同一条编码管道，成片里剪辑点干净。
            # 这里按真实时间铺开发帧——时间戳取的是墙钟，瞬发写完会让这 1.6 秒的
            # 片头在成片里只剩几毫秒。
            if cfg.title.strip() and cfg.title_seconds > 0:
                frame_interval = 1.0 / fps
                t_title = time.perf_counter()
                for index, frame in enumerate(
                    render_frames(width, height, cfg.title, cfg.subtitle, fps, cfg.title_seconds)
                ):
                    writer.write(frame)
                    target = t_title + (index + 1) * frame_interval
                    delay = target - time.perf_counter()
                    if delay > 0:
                        time.sleep(delay)
                    # 停得比片头还快时，至少留下这一帧，不产出空文件
                    if self._stop_event.is_set():
                        break

            duration, frames, video_start = self._capture_loop(
                region, fps, writer, layer, compositor, video_tmp, cfg
            )

            # 成片时长 = 片头 + 实录（mux 进度按这个算）
            first_write = writer.first_write_at
            if first_write is not None and video_start > first_write:
                duration += video_start - first_write

            # ---- 收尾：从这里开始界面进入「保存中」状态，逐步报进度 ----

            def report(percent: float, stage: str) -> None:
                if percent is None or percent < 0:
                    value = -1
                else:
                    value = int(round(max(0.0, min(1.0, percent)) * 99))
                self.finalizing.emit(value, stage)

            if audio is not None:
                report(-1, "写入音轨")
            # 起录时刻要等第一块数据真的到达才有值，所以放在 stop 之前取
            if audio is not None:
                audio_starts = audio.snapshot_starts()
            pairs = audio.stop_tracks() if audio is not None else []
            tracks = [path for _label, path in pairs]

            # ---- 音画对齐 ----
            # 基准是「成片时间轴上的 0 点」，也就是第一帧真正写进管道的时刻
            # （有片头时就是片头的第一帧）。每路音频各自有起录时刻
            # （麦克风几十毫秒、环回要一秒），所以按 label 一路一路算：
            #   base 晚于该路起录时刻 → 该路头部多录了一段，裁掉；
            #   base 早于该路起录时刻 → 该路开头缺了一段，补静音。
            base = first_write if first_write is not None else video_start
            starts = dict(audio_starts)
            offsets = []
            for label, _path in pairs:
                started = starts.get(label)
                shift = max(-30.0, min(30.0, base - started)) if started else 0.0
                offsets.append(shift)
                if started:
                    self._log(
                        f"音画对齐[{label}]：视频0点={base - video_start:+.3f}s（相对抓帧起点） "
                        f"该路起录={started - video_start:+.3f}s → 平移 {shift:+.3f}s"
                    )
            if not offsets:
                offsets = [0.0]

            report(-1, "结束编码")
            writer.close()
            writer = None

            if tracks:
                try:
                    mux_audio(
                        ffmpeg, video_tmp, tracks, output,
                        duration=duration,
                        on_progress=lambda p: report(p, "封装音轨"),
                        audio_offset=offsets,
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
            stats = self.last_stats or {}
            self._log(
                "录制完成：" + "  ".join([
                    f"编码器={self.encoder_name}",
                    f"抓帧器={stats.get('grabber', '?')}",
                    f"区域={width}x{height}",
                    f"目标={fps}fps",
                    f"实得={stats.get('fps', 0):.1f}fps",
                    f"帧数={stats.get('frames', 0)}",
                    f"丢帧={stats.get('dropped', 0)}",
                    f"抓帧={stats.get('grab_ms', 0):.1f}ms/帧",
                    f"编码={stats.get('encode_ms', 0):.1f}ms/帧",
                    f"时长={duration:.2f}s",
                ])
            )
            if stats.get("fps") and fps and stats["fps"] < fps * 0.8:
                grab_ms = stats.get("grab_ms", 0.0)
                enc_ms = stats.get("encode_ms", 0.0)
                where = "抓屏" if grab_ms >= enc_ms else "编码"
                self.notice.emit(
                    f"{where}跟不上了：目标 {fps} fps，实际 {stats['fps']:.0f} fps"
                    f"（{width}×{height}，抓帧 {grab_ms:.0f}ms/帧、编码 {enc_ms:.0f}ms/帧）。"
                    f"画面不会再错位，只是会略跳；把帧率调低，或只录需要的区域，会顺很多。"
                )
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
    ) -> tuple:
        """抓屏线程只负责「按拍子抓帧」，编码+合成在另一个线程里做。

        为什么必须拆开：往 ffmpeg 的 stdin 写一帧 1080p 要 8 MB、4K 要 33 MB，
        管道缓冲区很小，写操作会一直堵到编码器把这一帧吃掉（1080p 约 15–30 ms）。
        0.3.22 把抓帧和写管道放在同一个线程，等于抓一帧就要等编码器一口，
        30 fps 自然追不上；当时用「重复写同一帧补时长」来遮羞，成片就是一段
        静止画面突然跳一下 —— 用户看到的卡顿和掉帧都是这么来的。

        现在抓帧线程从不阻塞在编码上：队列满了就丢掉最旧的一帧。时间轴用墙钟
        时间戳（见 FFmpegWriter），丢帧只影响画面细腻度，不会缩短成片、不会
        让音画错位。
        """
        interval = 1.0 / fps
        grabber = make_grabber(region)
        spotlight = None
        if cfg.cursor_spotlight:
            # 半径随画面短边缩放，只做「小光斑」：1080p 约 22 px，4K 约 40 px。
            # 之前的 0.061 是 66/120 px，挡住内容太多，缩到三分之一。
            spotlight = CursorSpotlight(
                radius=int(min(region["width"], region["height"]) * 0.0203),
                color=cfg.cursor_spotlight_color,
            )
        left, top = int(region["left"]), int(region["top"])

        # 队列只留 2 帧：画面延迟最小（编码器落后超过 2 帧就说明它跟不上，
        # 此时多留帧只会让人看到「延迟播放」）
        frames: "queue.Queue" = queue.Queue(maxsize=2)
        errors: list = []
        timing = {"grab": 0.0, "grab_n": 0, "encode": 0.0, "encode_n": 0}

        def encode_loop() -> None:
            while True:
                frame = frames.get()
                if frame is None:
                    return
                t_encode = time.perf_counter()
                try:
                    if layer is not None and layer.version:
                        layer.composite_into(frame, compositor)
                    if spotlight is not None:
                        pos = cursor_position()
                        if pos is not None:
                            spotlight.apply(frame, pos[0] - left, pos[1] - top)
                    writer.write(frame)
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)
                    return
                finally:
                    timing["encode"] += time.perf_counter() - t_encode
                    timing["encode_n"] += 1
                    # 编码完这一帧才把缓冲区还给抓帧线程（零拷贝，必须等写完）
                    grabber.release(frame)

        encoder_thread = threading.Thread(target=encode_loop, name="markrec-encode", daemon=True)
        encoder_thread.start()

        start = time.perf_counter()
        deadline = start
        last_tick = start
        self.grabber_name = grabber.name
        if getattr(grabber, "name", "") != "dxgi" and LAST_ERRORS:
            self._log(
                "抓帧器回落：dxgi 不可用（"
                + "；".join(f"{k}={v}" for k, v in LAST_ERRORS.items()) + "）"
            )
        try:
            while not self._stop_event.is_set():
                if errors:
                    raise errors[0]
                t_grab = time.perf_counter()
                frame = grabber.acquire()
                timing["grab"] += time.perf_counter() - t_grab
                timing["grab_n"] += 1
                if frame is None:
                    # 三块缓冲区都在编码线程手里：说明编码跟不上，这一拍直接丢
                    pass
                else:
                    try:
                        frames.put_nowait(frame)
                    except queue.Full:
                        # 交接槽满了：把这一帧还回去，当作掉帧
                        grabber.release(frame)

                deadline += interval
                delay = deadline - time.perf_counter()
                if delay > 0:
                    time.sleep(min(delay, interval))
                else:
                    # 抓不过来（4K、多个显示器、机器正忙）：欠下的拍子直接作废，
                    # 不再像旧版那样重复写同一帧硬凑时长
                    deadline = time.perf_counter()

                now = time.perf_counter()
                if now - last_tick >= 0.4:
                    last_tick = now
                    self._written_update(now - start, video_tmp)
        finally:
            # 队列里剩下的帧也要编完，否则最后 0.1 秒会被吞掉
            try:
                frames.put(None, timeout=30)
            except queue.Full:
                pass
            encoder_thread.join(timeout=60)
            try:
                grabber.close()
            except Exception:
                pass

        elapsed = time.perf_counter() - start
        self._written_update(elapsed, video_tmp)
        self.last_stats = {
            "grabber": grabber.name,
            "target_fps": fps,
            "frames": writer.frames_written,
            "elapsed": elapsed,
            "fps": writer.frames_written / elapsed if elapsed > 0 else 0.0,
            "dropped": getattr(grabber, "dropped", 0),
            "size": [writer.width, writer.height],
            "grab_ms": (timing["grab"] / timing["grab_n"] * 1000) if timing["grab_n"] else 0.0,
            "encode_ms": (timing["encode"] / timing["encode_n"] * 1000) if timing["encode_n"] else 0.0,
        }
        return elapsed, writer.frames_written, start

    def _written_update(self, elapsed: float, video_tmp: Path) -> None:
        # 进度按真实时间走：成片时长本来就等于真实时长（墙钟时间戳）
        with self._lock:
            self._elapsed = max(0.0, float(elapsed))
        try:
            size = video_tmp.stat().st_size if video_tmp.exists() else 0
        except Exception:
            size = 0
        self.tick.emit(self._elapsed, size)

    @staticmethod
    def _close_quietly(obj) -> None:
        try:
            obj.close()
        except Exception:
            pass

    @staticmethod
    def _log(message: str) -> None:
        """把录制参数写进 %APPDATA%\\MarkRec\\record.log：卡顿/音画问题只能靠这些数字定位。"""
        try:
            from .config import config_dir

            line = f"{_dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}  {message}\n"
            with open(config_dir() / "record.log", "a", encoding="utf-8") as handle:
                handle.write(line)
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

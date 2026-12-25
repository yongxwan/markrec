"""ffmpeg 定位、原始帧写入与音视频封装。"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:                     # numpy 只在真正写帧时才需要
    import numpy as np


def find_ffmpeg() -> Optional[str]:
    """按优先级查找 ffmpeg：环境变量 > PATH > imageio-ffmpeg 内置 > 常见安装路径。"""
    env = os.environ.get("MARKREC_FFMPEG", "").strip()
    if env and Path(env).exists():
        return env

    found = shutil.which("ffmpeg")
    if found:
        return found

    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:
        pass

    candidates = [
        Path(__file__).resolve().parent.parent / "ffmpeg" / "ffmpeg.exe",
        Path("C:/ffmpeg/bin/ffmpeg.exe"),
        Path("/usr/local/bin/ffmpeg"),
        Path("/opt/homebrew/bin/ffmpeg"),
    ]
    for cand in candidates:
        if cand.exists():
            return str(cand)
    return None


def _no_window_kwargs() -> dict:
    if os.name == "nt":
        # 打包成 exe 后不要弹出黑色控制台窗口
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


# 录屏画质档位：(x264 preset, crf, tune)
# 实测（720p 30fps 仿真桌面：滚动 + 打字 + 色块，PSNR 对比原始帧）：
#   ultrafast/crf20（0.3.3 的默认）0.25 MB、61.2 dB  ← 体积基准
#   veryfast/crf26+tune             0.10 MB、44.2 dB  ← 省空间，约 40% 体积
#   veryfast/crf23                  0.11 MB、48.0 dB  ← 均衡，约 45% 体积
#   medium/crf24+tune               0.11 MB、49.4 dB  ← 高画质，约 45% 体积（更吃 CPU）
# 屏幕内容以文字/静态块为主，45 dB 以上肉眼基本看不出差别，
# 真正的浪费在于 ultrafast：同 crf 下码率是 veryfast 的两倍多。
QUALITY_PROFILES = {
    "compact": ("veryfast", 26, "stillimage"),
    "balanced": ("veryfast", 23, None),
    "high": ("medium", 22, "stillimage"),
}
DEFAULT_QUALITY = "balanced"


def encoder_settings(quality: str) -> tuple:
    """把档位名翻译成 (preset, crf, tune)。"""
    return QUALITY_PROFILES.get(str(quality), QUALITY_PROFILES[DEFAULT_QUALITY])


# ---------- 硬件编码器 ----------
# libx264 在 1080p 上能跑 70 fps、1440p 42 fps（Ultra 9 285HX 实测），30 fps 录制够用；
# 但 4K 就吃力了，而且录屏本身还要抓帧、合成光晕。有 QSV / NVENC / AMF 时优先交给 GPU，
# CPU 空出来给抓屏，掉帧会明显减少。
# 探测方式是真跑一遍小样编码：-encoders 里列出来但不等于这台机器能用
# （远程桌面、虚拟机、驱动不全时都会在真正打开编码器的瞬间失败）。
HARDWARE_ENCODERS = (
    ("nvenc", "h264_nvenc"),
    ("qsv", "h264_qsv"),
    ("amf", "h264_amf"),
)
ENCODER_LABELS = {
    "libx264": "软件编码（x264）",
    "h264_nvenc": "NVIDIA 硬件编码",
    "h264_qsv": "Intel 硬件编码",
    "h264_amf": "AMD 硬件编码",
}

# 各编码器的质量参数：尽量让 crf 这种「越大越糊」的语义在各家之间对齐
def _encoder_args(encoder: str, crf: int, preset: str, tune: Optional[str]) -> list:
    if encoder == "h264_nvenc":
        return ["-preset", "p4", "-rc", "vbr", "-cq", str(crf), "-b:v", "0"]
    if encoder == "h264_qsv":
        return ["-preset", preset, "-global_quality", str(crf)]
    if encoder == "h264_amf":
        return ["-quality", "balanced", "-rc", "cqp",
                "-qp_i", str(crf), "-qp_p", str(crf), "-qp_b", str(crf)]
    return ["-preset", preset, "-crf", str(crf), *(("-tune", tune) if tune else ())]


def _cache_path() -> Path:
    return Path(tempfile.gettempdir()) / "markrec_encoder_probe.json"


_version_cache: dict = {}


def ffmpeg_major(ffmpeg: str) -> int:
    """ffmpeg 主版本号；读不出来按 0 处理。"""
    if ffmpeg in _version_cache:
        return _version_cache[ffmpeg]
    major = 0
    try:
        out = subprocess.run(
            [ffmpeg, "-hide_banner", "-version"], capture_output=True, text=True,
            encoding="utf-8", errors="ignore", timeout=15, **_no_window_kwargs(),
        ).stdout.splitlines()[0]
        match = re.search(r"version\s+n?(\d+)\.", out)
        if match:
            major = int(match.group(1))
    except Exception:
        major = 0
    _version_cache[ffmpeg] = major
    return major


def _vfr_args(ffmpeg: str) -> list:
    """可变帧率的开关：ffmpeg 5 以前叫 -vsync vfr。"""
    if 0 < ffmpeg_major(ffmpeg) < 5:
        return ["-vsync", "vfr"]
    return ["-fps_mode", "vfr"]


def _probe_encoder(ffmpeg: str, encoder: str) -> bool:
    """真编 6 帧 320×240 看能不能成，避免选出个「列得出来但打不开」的编码器。"""
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pixel_format", "bgra",
        "-video_size", "320x240", "-framerate", "30", "-i", "-",
        "-an", "-c:v", encoder, *_encoder_args(encoder, 26, "veryfast", None),
        "-pix_fmt", "yuv420p", "-f", "null", "-",
    ]
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, **_no_window_kwargs(),
        )
        frame = bytes(320 * 240 * 4)
        for _ in range(6):
            proc.stdin.write(frame)
        proc.stdin.close()
        proc.wait(timeout=20)
        return proc.returncode == 0
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        return False


def detect_encoder(ffmpeg: str, prefer: str = "auto") -> str:
    """挑一个能用的 H.264 编码器。prefer='software' 时强制 libx264。

    探测结果按 ffmpeg 路径 + 修改时间缓存在临时目录：第一次启动多花 0.2 秒，
    之后直接读缓存，不会每次录制都探测一遍。
    """
    if str(prefer).lower() in ("software", "x264", "libx264"):
        return "libx264"
    try:
        stat = os.stat(ffmpeg)
        key = f"{ffmpeg}|{stat.st_size}|{int(stat.st_mtime)}"
    except Exception:
        key = ffmpeg
    cache: dict = {}
    path = _cache_path()
    try:
        if path.exists():
            cache = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    hit = cache.get(key)
    if isinstance(hit, str) and (hit == "libx264" or any(e[1] == hit for e in HARDWARE_ENCODERS)):
        if hit == "libx264" or _probe_encoder(ffmpeg, hit):
            return hit
    chosen = "libx264"
    for _name, enc in HARDWARE_ENCODERS:
        if _probe_encoder(ffmpeg, enc):
            chosen = enc
            break
    try:
        cache[key] = chosen
        path.write_text(json.dumps(cache), encoding="utf-8")
    except Exception:
        pass
    return chosen


class FFmpegWriter:
    """把 BGRA 原始帧通过 stdin 管道喂给 ffmpeg，编码成 H.264 MP4。

    时间轴用「墙钟时间戳 + 可变帧率」：
    ffmpeg 给每一帧打上它读到这帧时的真实时刻（-use_wallclock_as_timestamps），
    再按 vfr 输出。这样成片时长恒等于真实录制时长——少抓了几帧只是画面跳一下，
    不会像固定帧率那样把整段视频「压短」，音轨也就不会越跑越偏（0.3.22 的表现是
    录 3 秒只出 2 秒视频，声音听起来比画面慢半拍）。
    """

    def __init__(
        self,
        ffmpeg: str,
        output: Path,
        width: int,
        height: int,
        fps: int,
        crf: int = 23,
        preset: str = "veryfast",
        tune: Optional[str] = None,
        encoder: str = "libx264",
    ):
        self.width = width
        self.height = height
        self.fps = fps
        self.encoder = encoder
        self.output = Path(output)
        self.frames_written = 0
        # 第一帧真正写进管道的时刻（perf_counter）。这就是成片时间轴上的 0 点，
        # 音轨要按它来对齐——片头标题帧也会算进去，否则音频会整体提前一个片头的长度。
        self.first_write_at: Optional[float] = None
        self._log_path = Path(tempfile.mkstemp(prefix="markrec_ffmpeg_", suffix=".log")[1])
        self._log = open(self._log_path, "wb")
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            # 输入时间戳取「ffmpeg 读到这一帧的真实时刻」
            "-use_wallclock_as_timestamps", "1",
            "-f", "rawvideo",
            "-pixel_format", "bgra",
            "-video_size", f"{width}x{height}",
            "-framerate", str(fps),
            "-i", "-",
            "-an",
            "-c:v", encoder,
            *_encoder_args(encoder, crf, preset, tune),
            # 保持真实时间轴：帧不齐就少出帧，不靠重复帧凑数
            *_vfr_args(ffmpeg),
            "-pix_fmt", "yuv420p",
            # 关键帧（I 帧）间隔：4K 画面一个 I 帧就要 300 KB 左右，
            # 之前每 2 秒一个 I 帧，光 I 帧就吃掉 1.5 Mbps，画面其实几乎不动。
            # 拉到 10 秒一个，静态讲解、看文档这类场景体积能小 70% 以上，
            # 画质不变（crf 决定单帧质量，与 GOP 无关），只是拖进度条时定位粗一点。
            "-g", str(max(fps * 10, 60)),
            # 录屏多为静态画面，开启场景切换自适应：静止段几乎不花码率，切换窗口时补一个 I 帧
            "-sc_threshold", "40",
            # 临时文件用分片 MP4：边录边落盘，体积可实时显示，异常中断也能救回
            "-movflags", "+frag_keyframe+empty_moov",
            # 分片粒度必须留在 0.5 秒：0.3.21 曾改成 4 秒想让封装快一点，
            # 结果 muxer 要攒够一整片才落盘，一次写出几十 MB，把喂帧的管道堵住，
            # 采集线程跟着卡拍，成片出现明显的不连贯（0.3.22 改回）。
            "-frag_duration", "500000",
            "-flush_packets", "1",
            str(self.output),
        ]
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=self._log,
            **_no_window_kwargs(),
        )

    def write(self, frame: "np.ndarray") -> None:
        import numpy as np

        if self._proc is None or self._proc.stdin is None:
            raise RuntimeError("ffmpeg 进程未就绪")
        if frame.shape[0] != self.height or frame.shape[1] != self.width:
            frame = frame[: self.height, : self.width]
        data = memoryview(np.ascontiguousarray(frame)).cast("B")
        # 一帧 1080p 是 8 MB、4K 是 33 MB，BufferedWriter 单次 write 会自己循环写完，
        # 但这里显式循环，避免某些 Python 版本上 write 提前返回导致帧错位
        try:
            view = data
            while len(view):
                written = self._proc.stdin.write(view)
                if not written:
                    raise RuntimeError(self.error_text() or "写入 ffmpeg 失败")
                view = view[written:]
            if self.first_write_at is None:
                self.first_write_at = time.perf_counter()
            self.frames_written += 1
        except (BrokenPipeError, ValueError) as exc:
            raise RuntimeError(self.error_text() or str(exc)) from exc

    def close(self) -> Path:
        if self._proc is not None:
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
            except Exception:
                pass
            self._proc.wait(timeout=300)
            self._proc = None
        self._close_log()
        if not self.output.exists() or self.output.stat().st_size == 0:
            raise RuntimeError(self.error_text() or "编码失败：输出文件为空")
        return self.output

    def abort(self) -> None:
        if self._proc is not None:
            try:
                self._proc.kill()
            except Exception:
                pass
            self._proc = None
        self._close_log()

    def error_text(self) -> str:
        try:
            data = self._log_path.read_bytes().decode("utf-8", "ignore").strip()
        except Exception:
            return ""
        return data.splitlines()[-1] if data else ""

    def _close_log(self) -> None:
        try:
            self._log.close()
        except Exception:
            pass
        try:
            self._log_path.unlink(missing_ok=True)
        except Exception:
            pass


def _run_ffmpeg_with_progress(cmd: list, duration: Optional[float], on_progress) -> None:
    """跑一条 ffmpeg 命令，并按 `-progress` 的 `out_time_us` 回报 0–1 的进度。

    为什么要自己读进度：一次 50 分钟的录制，封装要几秒到十几秒，期间界面
    什么都不动，用的人会以为卡死了，于是反复点「停止」。

    两个细节：
    - stderr 走临时文件而不是管道，避免 -loglevel 之外的输出把管道塞满死锁；
    - 进度跑到 100% 之后 ffmpeg 还要为 `+faststart` 把整个文件重写一遍（大文件
      好几秒），这一段没有任何输出，所以先报一次 -1（不确定进度），让界面显示
      「整理文件索引…」，而不是停在 100% 假死。
    """
    cmd = list(cmd)
    # -progress / -nostats / -stats_period 是全局参数，插在 -hide_banner 后面即可
    cmd[2:2] = ["-nostats", "-progress", "pipe:1", "-stats_period", "0.4"]
    log = Path(tempfile.mkstemp(prefix="markrec_mux_", suffix=".log")[1])
    with open(log, "wb") as err:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err,
            text=True, encoding="utf-8", errors="ignore", **_no_window_kwargs(),
        )
        finished_pass = False
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                key, _, value = line.partition("=")
                if key == "out_time_us" and duration and on_progress and not finished_pass:
                    try:
                        seconds = int(value) / 1_000_000.0
                    except ValueError:
                        continue
                    if seconds >= float(duration) * 0.95:
                        # 数据已经写完了，接下来 ffmpeg 要为 +faststart 把整个文件
                        # 重写一遍（大文件好几秒，且没有任何输出），切到「不确定进度」
                        finished_pass = True
                        on_progress(-1.0)
                    else:
                        on_progress(max(0.0, min(1.0, seconds / float(duration))))
            proc.wait()
        finally:
            try:
                if proc.poll() is None:
                    proc.kill()
            except Exception:
                pass
    ok = proc.returncode == 0
    message = ""
    if not ok:
        try:
            message = log.read_bytes().decode("utf-8", "ignore").strip()
        except Exception:
            message = ""
    try:
        log.unlink(missing_ok=True)
    except Exception:
        pass
    if not ok:
        last = message.splitlines()[-1] if message else "ffmpeg 返回非 0"
        raise RuntimeError(last)


def mux_audio(ffmpeg: str, video: Path, audio, output: Path,
              duration: Optional[float] = None, on_progress=None,
              audio_offset=0.0) -> Path:
    """把已编码的视频与音频封装成 MP4。

    audio 可以是单个 WAV（0.2 的麦克风老路径），也可以是 WAV 列表：
    列表大于 1 时用 amix 混音，麦克风 1.0 增益、系统声音 0.7 增益，
    避免桌面音乐把人声盖掉。

    duration 是视频时长（秒），给了就能把封装进度报出来；on_progress 收到
    0–1 的比例，-1 表示「正在收尾、进度不可知」。

    audio_offset 是音轨相对成片时间轴 0 点要平移的秒数：正数从音轨头部裁掉
    （音轨录得比画面早），负数在头部补静音（音轨起得比画面晚）。可以传一个数
    （所有音轨同偏移），也可以传与音轨一一对应的列表——麦克风和环回设备的
    启动耗时差很多（实测环回要 ~1 秒），必须一路一路算。
    """
    tracks = [audio] if not isinstance(audio, (list, tuple)) else list(audio)
    tracks = [Path(t) for t in tracks]
    video = Path(video)
    output = Path(output)

    if isinstance(audio_offset, (list, tuple)):
        shifts = [float(x) for x in audio_offset][: len(tracks)]
        shifts += [0.0] * (max(0, len(tracks) - len(shifts)))
    else:
        try:
            shifts = [float(audio_offset)] * len(tracks)
        except (TypeError, ValueError):
            shifts = [0.0] * len(tracks)
    shifts = [0.0 if abs(s) < 0.03 else max(-30.0, min(30.0, s)) for s in shifts]

    base = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(video),
    ]
    for track in tracks:
        base += ["-i", str(track)]

    def _sync_filter(index: int) -> str:
        shift = shifts[index] if index < len(shifts) else 0.0
        if not shift:
            return ""
        if shift > 0:
            return f"atrim=start={shift:.3f},asetpts=PTS-STARTPTS"
        return f"adelay={int(round(-shift * 1000))}:all=1"

    # 输出长度钉死在视频时长上：音轨被延后（补静音）后可能比视频长，
    # 只靠 -shortest 有时压不住，会出现最后几帧定格、音轨还在走
    trim = ["-t", f"{float(duration):.3f}"] if duration else []

    if len(tracks) == 1:
        audio_args = []
        fix = _sync_filter(0)
        if fix:
            audio_args = ["-af", fix]
        cmd = base + [
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "160k",
            "-ac", "1",
            *audio_args,
            "-shortest",
            *trim,
            "-movflags", "+faststart",
        ]
    else:
        gains = [1.0, 0.7] + [0.8] * max(0, len(tracks) - 2)
        chains = []
        labels = []
        for index in range(len(tracks)):
            label = f"a{index + 1}"
            parts = [
                "aresample=48000",
                "aformat=sample_fmts=fltp:channel_layouts=mono",
                f"volume={gains[index]}",
            ]
            fix = _sync_filter(index)
            if fix:
                parts.append(fix)
            chains.append(f"[{index + 1}:a]" + ",".join(parts) + f"[{label}]")
            labels.append(f"[{label}]")
        chains.append(
            "".join(labels) + f"amix=inputs={len(tracks)}:duration=longest:normalize=0[a]"
        )
        cmd = base + [
            "-filter_complex", ";".join(chains),
            "-map", "0:v:0", "-map", "[a]",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "160k",
            "-ac", "1",
            "-shortest",
            *trim,
            "-movflags", "+faststart",
        ]
    cmd = cmd + [str(output)]
    _run_ffmpeg_with_progress(cmd, duration, on_progress)
    if not output.exists() or output.stat().st_size == 0:
        raise RuntimeError("音频封装失败：输出文件为空")
    return output


def remux_faststart(ffmpeg: str, source: Path, output: Path,
                    duration: Optional[float] = None, on_progress=None) -> Path:
    """无声录制时也把 moov 前置，方便网页直接播放。"""
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(source),
        "-c", "copy",
        "-movflags", "+faststart",
        str(output),
    ]
    try:
        _run_ffmpeg_with_progress(cmd, duration, on_progress)
    except RuntimeError:
        if on_progress:
            on_progress(-1.0)
        shutil.move(str(source), str(output))
        return output
    if not output.exists() or output.stat().st_size == 0:
        shutil.move(str(source), str(output))
    return output


def open_in_explorer(path: Path) -> None:
    """在系统文件管理器里定位到该文件。"""
    path = Path(path)
    try:
        if os.name == "nt":
            if path.is_file():
                subprocess.Popen(["explorer", "/select,", str(path)])
            else:
                os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R" if path.is_file() else "", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path if path.is_dir() else path.parent)])
    except Exception:
        pass

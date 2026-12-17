"""ffmpeg 定位、原始帧写入与音视频封装。"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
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


class FFmpegWriter:
    """把 BGRA 原始帧通过 stdin 管道喂给 ffmpeg，编码成 H.264 MP4。"""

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
    ):
        self.width = width
        self.height = height
        self.fps = fps
        self.output = Path(output)
        self.frames_written = 0
        self._log_path = Path(tempfile.mkstemp(prefix="markrec_ffmpeg_", suffix=".log")[1])
        self._log = open(self._log_path, "wb")
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-f", "rawvideo",
            "-pixel_format", "bgra",
            "-video_size", f"{width}x{height}",
            "-framerate", str(fps),
            "-i", "-",
            "-an",
            "-c:v", "libx264",
            "-preset", preset,
            "-crf", str(crf),
            *(("-tune", tune) if tune else ()),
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
        try:
            self._proc.stdin.write(np.ascontiguousarray(frame).tobytes())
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


def mux_audio(ffmpeg: str, video: Path, audio, output: Path) -> Path:
    """把已编码的视频与音频封装成 MP4。

    audio 可以是单个 WAV（0.2 的麦克风老路径），也可以是 WAV 列表：
    列表大于 1 时用 amix 混音，麦克风 1.0 增益、系统声音 0.7 增益，
    避免桌面音乐把人声盖掉。
    """
    tracks = [audio] if not isinstance(audio, (list, tuple)) else list(audio)
    tracks = [Path(t) for t in tracks]
    base = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(video),
    ]
    for track in tracks:
        base += ["-i", str(track)]

    if len(tracks) == 1:
        cmd = base + [
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "160k",
            "-ac", "1",
            "-shortest",
            "-movflags", "+faststart",
            str(output),
        ]
    else:
        gains = [1.0, 0.7] + [0.8] * max(0, len(tracks) - 2)
        chains = []
        labels = []
        for index in range(len(tracks)):
            label = f"a{index + 1}"
            chains.append(
                f"[{index + 1}:a]aresample=48000,"
                f"aformat=sample_fmts=fltp:channel_layouts=mono,"
                f"volume={gains[index]}[{label}]"
            )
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
            "-movflags", "+faststart",
            str(output),
        ]
    result = subprocess.run(
        cmd, capture_output=True, **_no_window_kwargs()
    )
    if result.returncode != 0 or not output.exists():
        msg = (result.stderr or b"").decode("utf-8", "ignore").strip()
        raise RuntimeError(msg.splitlines()[-1] if msg else "音频封装失败")
    return output


def remux_faststart(ffmpeg: str, source: Path, output: Path) -> Path:
    """无声录制时也把 moov 前置，方便网页直接播放。"""
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(source),
        "-c", "copy",
        "-movflags", "+faststart",
        str(output),
    ]
    result = subprocess.run(cmd, capture_output=True, **_no_window_kwargs())
    if result.returncode != 0 or not output.exists():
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

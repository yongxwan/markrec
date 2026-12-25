"""录音：麦克风（sounddevice）+ 系统声音（soundcard 的 WASAPI 环回），各落一个 WAV。

为什么分两个文件而不是自己混：两条流的块边界、时钟抖动都不一样，
在 Python 里对齐容易产生周期性爆音；丢给 ffmpeg 的 amix + aresample 更稳。

为什么系统声音不用 sounddevice：它没有暴露 WASAPI loopback 参数，
PortAudio 那条路要额外的虚拟声卡设备；soundcard 直接支持「录扬声器」。
两个库都是可选依赖，缺哪个就少录哪一路，不影响另一路。
"""

from __future__ import annotations

import threading
import time
import wave
from pathlib import Path
from typing import List, Optional

import numpy as np

try:
    import sounddevice as sd
except Exception:  # pragma: no cover
    sd = None


def _write_wav(target: Path, chunks: List[np.ndarray], channels: int, rate: int) -> Optional[Path]:
    if not chunks:
        return None
    data = np.concatenate(chunks, axis=0)
    target.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(target), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(np.ascontiguousarray(data).tobytes())
    return target if target.exists() and target.stat().st_size > 44 else None


class _MicStream:
    """麦克风：sounddevice 的 int16 回调。"""

    def __init__(self, device: Optional[int] = None):
        self.device = device
        self.channels = 1
        self.samplerate = 48000
        self.error: Optional[str] = None
        self.level = 0.0
        self.started_at: Optional[float] = None
        self._chunks: List[np.ndarray] = []
        self._lock = threading.Lock()
        self._stream = None
        self._active = False

    def open(self) -> bool:
        if sd is None:
            self.error = "缺少 sounddevice"
            return False
        try:
            info = sd.query_devices(self.device, "input") if self.device is not None \
                else sd.query_devices(kind="input")
            self.samplerate = int(info.get("default_samplerate", 48000)) or 48000
        except Exception as exc:
            self.error = f"麦克风信息读取失败：{exc}"
            return False
        try:
            self._stream = sd.InputStream(
                samplerate=self.samplerate, blocksize=1024, device=self.device,
                channels=1, dtype="int16", callback=self._callback,
            )
            self._stream.start()
            self._active = True
            # started_at 交给回调里的第一块数据来填（见 _callback）
            return True
        except Exception as exc:
            self.error = f"麦克风打开失败：{exc}"
            self._stream = None
            return False

    def _callback(self, indata, frames, time_info, status) -> None:  # noqa: ANN001
        if not self._active:
            return
        block = np.array(indata, copy=True)
        with self._lock:
            if self.started_at is None:
                # 第一块数据真正到达的时刻才是音频内容的 0 点；
                # 用 stream.start() 返回的时刻会早一个 block（1024 采样 ≈ 21 ms）
                self.started_at = time.perf_counter()
            self._chunks.append(block)
        try:
            self.level = float(np.abs(block).max()) / 32768.0
        except Exception:
            pass

    def close(self, target: Path) -> Optional[Path]:
        self._active = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        with self._lock:
            chunks, self._chunks = self._chunks, []
        return _write_wav(target, chunks, 1, self.samplerate)


class _LoopbackStream:
    """系统声音：soundcard 的扬声器环回，float32 转 int16 后落盘。"""

    def __init__(self):
        self.channels = 2
        self.samplerate = 48000
        self.error: Optional[str] = None
        self.level = 0.0
        self.started_at: Optional[float] = None
        self._chunks: List[np.ndarray] = []
        self._lock = threading.Lock()
        self._recorder = None
        self._thread: Optional[threading.Thread] = None
        self._active = False

    def open(self) -> bool:
        try:
            import soundcard as sc
        except Exception:
            self.error = "缺少 soundcard（pip install soundcard），无法录制系统声音"
            return False
        try:
            speaker = sc.default_speaker()
            if speaker is None:
                self.error = "没有找到默认扬声器"
                return False
            mic = sc.get_microphone(id=str(speaker.name), include_loopback=True)
            if mic is None:
                self.error = f"扬声器「{speaker.name}」不支持环回录制"
                return False
            self._recorder = mic.recorder(samplerate=self.samplerate, channels=2, blocksize=2048)
            self._recorder.__enter__()
            self._active = True
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
            # started_at 交给 _loop 里第一块数据来填
            return True
        except Exception as exc:  # noqa: BLE001
            self.error = f"系统声音打开失败：{exc}"
            self._recorder = None
            return False

    def _loop(self) -> None:
        while self._active:
            try:
                data = self._recorder.record(numframes=2048)
            except Exception as exc:  # noqa: BLE001
                self.error = f"系统声音读取中断：{exc}"
                break
            if data is None or len(data) == 0:
                continue
            pcm = np.clip(data, -1.0, 1.0) * 32767.0
            block = pcm.astype(np.int16)
            with self._lock:
                if self.started_at is None:
                    # 环回设备打开很慢（实测 ~1 秒），真正的 0 点是第一块数据到达时
                    self.started_at = time.perf_counter()
                self._chunks.append(block)
            try:
                self.level = float(np.abs(block).max()) / 32768.0
            except Exception:
                pass

    def close(self, target: Path) -> Optional[Path]:
        self._active = False
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        if self._recorder is not None:
            try:
                self._recorder.__exit__(None, None, None)
            except Exception:
                pass
            self._recorder = None
        with self._lock:
            chunks, self._chunks = self._chunks, []
        return _write_wav(target, chunks, 2, self.samplerate)


class AudioCapture:
    """按需打开麦克风 / 系统声音，任一路失败都不影响另一路。"""

    def __init__(self, mic_device: Optional[int] = None, mic_enabled: bool = False,
                 system_enabled: bool = False):
        self.mic_device = mic_device
        self.mic_enabled = bool(mic_enabled)
        self.system_enabled = bool(system_enabled)
        self.notes: List[str] = []
        self._mic: Optional[_MicStream] = None
        self._system: Optional[_LoopbackStream] = None
        # 最早一路音频真正开始入库的时间（perf_counter），给录制端算音画偏移用
        self.started_at: Optional[float] = None

    def start(self, mic_path: Path, system_path: Path) -> bool:
        self._mic_path = Path(mic_path)
        self._system_path = Path(system_path)
        if self.mic_enabled:
            self._mic = _MicStream(self.mic_device)
            if not self._mic.open():
                self.notes.append(f"麦克风未启用：{self._mic.error}")
                self._mic = None
            else:
                self._mark_started(self._mic.started_at)
        if self.system_enabled:
            self._system = _LoopbackStream()
            if not self._system.open():
                self.notes.append(f"系统声音未启用：{self._system.error}")
                self._system = None
            else:
                self._mark_started(self._system.started_at)
        return self._mic is not None or self._system is not None

    def _mark_started(self, stamp: Optional[float]) -> None:
        if stamp is None:
            return
        if self.started_at is None or stamp < self.started_at:
            self.started_at = stamp

    def stop(self) -> List[Path]:
        """停止采集，返回各条音轨的 WAV 路径（顺序：系统声音在前，麦克风在后）。"""
        return [path for _label, path in self.stop_tracks()]

    def stop_tracks(self) -> List[tuple]:
        """停止采集，返回 [(label, path)]，label 为 system / mic。

        带 label 是为了和 `snapshot_starts()` 一一对上：某一路失败没产出文件时，
        另一路的偏移量不能跟着错位。
        """
        out: List[tuple] = []
        if self._system is not None:
            path = self._system.close(self._system_path)
            if path:
                out.append(("system", path))
            self._system = None
        if self._mic is not None:
            path = self._mic.close(self._mic_path)
            if path:
                out.append(("mic", path))
            self._mic = None
        return out

    def snapshot_starts(self) -> List[tuple]:
        """(label, started_at)，顺序与 stop() 返回的路径一致：先系统声音，后麦克风。

        必须在 stop() 之前调用——stop() 会把两路都拆掉。
        """
        out: List[tuple] = []
        for label, stream in (("system", self._system), ("mic", self._mic)):
            if stream is None:
                continue
            out.append((label, stream.started_at))
        return out

    @property
    def mic_level(self) -> float:
        return self._mic.level if self._mic is not None else 0.0


# 兼容 0.1 / 0.2 的调用方式（老代码按 MicRecorder 写）
class MicRecorder:
    def __init__(self, device: Optional[int] = None, samplerate: int = 48000, channels: int = 1):
        self._capture = AudioCapture(device, mic_enabled=True, system_enabled=False)
        self.error: Optional[str] = None
        self.samplerate = samplerate
        self.channels = channels
        self.level = 0.0
        self.wav_path: Optional[Path] = None

    def start(self, target: Path) -> bool:
        self.wav_path = Path(target)
        ok = self._capture.start(self.wav_path, self.wav_path.with_name("unused.wav"))
        if not ok:
            self.error = "; ".join(self._capture.notes)
        return ok

    def stop(self) -> Optional[Path]:
        paths = self._capture.stop()
        return paths[0] if paths else None

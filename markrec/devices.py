"""枚举可录制的显示器与麦克风。"""

from __future__ import annotations

from typing import List, Optional

try:
    import mss
except Exception:  # pragma: no cover
    mss = None

try:
    import sounddevice as sd
except Exception:  # pragma: no cover  PortAudio 缺失时静默降级
    sd = None


def list_monitors() -> List[dict]:
    """返回物理像素坐标的显示器列表（不含 mss 的「全部显示器」虚拟屏）。"""
    if mss is None:
        return []
    try:
        with mss.mss() as sct:
            monitors = sct.monitors[1:] or sct.monitors[:1]
    except Exception:
        return []
    result = []
    for i, mon in enumerate(monitors, start=1):
        result.append(
            {
                "index": i,
                "label": f"显示器 {i}",
                "left": int(mon["left"]),
                "top": int(mon["top"]),
                "width": int(mon["width"]),
                "height": int(mon["height"]),
            }
        )
    return result


def monitor_by_index(index: int) -> Optional[dict]:
    monitors = list_monitors()
    for mon in monitors:
        if mon["index"] == index:
            return mon
    return monitors[0] if monitors else None


def list_microphones() -> List[dict]:
    """返回 [{'index': int, 'name': str}]；index 用于 sounddevice。"""
    if sd is None:
        return []
    try:
        devices = sd.query_devices()
        default_in = None
        try:
            default_in = sd.default.device[0]
        except Exception:
            pass
        result = []
        for idx, dev in enumerate(devices):
            if int(dev.get("max_input_channels", 0)) <= 0:
                continue
            name = str(dev.get("name", f"输入设备 {idx}")).strip()
            result.append({"index": idx, "name": name, "default": idx == default_in})
        return result
    except Exception:
        return []


def microphone_index_by_name(name: str) -> Optional[int]:
    if not name:
        return None
    for mic in list_microphones():
        if mic["name"] == name:
            return mic["index"]
    return None

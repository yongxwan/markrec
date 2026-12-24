"""用户设置的读写（纯 JSON，方便开源贡献者排查问题）。"""

from __future__ import annotations

import json
import os
from pathlib import Path

APP_FOLDER = "MarkRec"


def config_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    path = base / APP_FOLDER
    path.mkdir(parents=True, exist_ok=True)
    return path


def default_output_dir() -> Path:
    videos = Path.home() / "Videos"
    base = videos if videos.exists() else Path.home()
    path = base / APP_FOLDER
    path.mkdir(parents=True, exist_ok=True)
    return path


def _defaults() -> dict:
    return {
        "monitor_index": 1,
        "fps": 30,
        "mic_name": "",          # 空字符串 = 不录音
        "system_audio": False,
        "output_dir": str(default_output_dir()),
        "ask_save": True,        # 停止录制后是否弹「另存为」
        "last_save_dir": "",     # 上次另存到的目录
        "rec_scope": "full",     # 录制范围默认值：full / region
        "title_enabled": True,
        "title": "",
        "subtitle": "",
        "title_seconds": 1.6,
        "pen_color": 0,          # theme.PEN_COLORS 的下标
        "an_tool": "pen",        # 录制中标注工具：pen / rect / arrow
        "quality": "balanced",   # 编码档位：compact 省空间 / balanced 均衡 / high 高画质
        "encoder": "auto",       # 编码器：auto = 有硬件编码就优先用 / software = 强制 x264
        "cursor_spotlight": True,  # 鼠标位置画一圈光晕，观众才看得见光标
        "cursor_spotlight_color": "#0067C0",  # 光晕颜色，默认品牌蓝
        # 截图
        "shot_action": "editor",  # editor / clipboard / file
        "delay_seconds": 3,
        # 工具条
        "bar_pos": None,
    }


def load_settings() -> dict:
    data = _defaults()
    file = config_dir() / "settings.json"
    if file.exists():
        try:
            data.update(json.loads(file.read_text(encoding="utf-8")))
        except Exception:
            pass
    # 旧配置里可能有已经删掉的字段（0.3.3 的 crf 之类），顺手清掉
    data.pop("crf", None)
    # 输出目录被别人删了、或者指到一个不存在的临时目录，就退回默认的视频目录，
    # 否则录制会直接报「输出目录不可写」，用户看到的又是一次莫名其妙的失败
    out = Path(str(data.get("output_dir") or ""))
    try:
        out.mkdir(parents=True, exist_ok=True)
        writable = os.access(out, os.W_OK)
    except Exception:
        writable = False
    if not writable:
        data["output_dir"] = str(default_output_dir())
    return data


def save_settings(data: dict) -> None:
    file = config_dir() / "settings.json"
    try:
        file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass

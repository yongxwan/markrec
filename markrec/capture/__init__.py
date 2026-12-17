"""截图能力包：区域选择、窗口选择、滚动长截图。

`scroller` 依赖 numpy（60 MB 的 OpenBLAS 一起装进来），只在真的用滚动长截图时
才需要，所以这里做按需导入，别让启动路径替它付钱。
"""

from typing import Any

from .selector import RegionSelector
from .window_pick import WindowPicker

__all__ = ["RegionSelector", "WindowPicker", "ScrollingCapture", "stitch_scrolls"]

_LAZY = {"ScrollingCapture": "scroller", "stitch_scrolls": "scroller"}


def __getattr__(name: str) -> Any:
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib

    value = getattr(importlib.import_module(f".{module}", __name__), name)
    globals()[name] = value
    return value

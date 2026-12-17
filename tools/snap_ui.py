"""开发用：把各个窗口渲染成 PNG，方便在 PR 里比对界面变化。

用法：python tools/snap_ui.py [输出目录]
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QPoint, QRect  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from markrec import theme  # noqa: E402
from markrec.config import load_settings  # noqa: E402
from markrec.editor import Editor  # noqa: E402
from markrec.settings_dialog import SettingsDialog  # noqa: E402
from markrec.shot import grab_screen, pil_to_qimage  # noqa: E402
from markrec.toolbar import Toolbar  # noqa: E402


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/images")
    out.mkdir(parents=True, exist_ok=True)

    app = QApplication(sys.argv)
    font = QFont()
    font.setFamilies(theme.FONT_FAMILIES)
    font.setPointSize(10)
    app.setFont(font)
    app.setStyleSheet(theme.qss())

    # 先抓一张干净的桌面当标注编辑器的素材，免得把自己画进去
    screen_image, _geo = grab_screen()
    sample = screen_image.crop(
        (0, 0, min(1280, screen_image.width), min(760, screen_image.height))
    )

    # 1. 工具条
    toolbar = Toolbar()
    toolbar.show()
    app.processEvents()
    toolbar.grab().save(str(out / "ui-toolbar.png"))
    toolbar.hide()
    app.processEvents()

    # 2. 设置窗口
    dialog = SettingsDialog(load_settings())
    dialog.show()
    app.processEvents()
    dialog.grab().save(str(out / "ui-settings.png"))
    dialog.close()

    # 3. 开始录制前的设置窗口
    from markrec.ui.record_setup import RecordSetupDialog

    setup = RecordSetupDialog(load_settings(), "region")
    setup.show()
    app.processEvents()
    setup.grab().save(str(out / "ui-record-setup.png"))
    setup.close()

    # 3.5 录制控制条（展开标注工具组）
    from markrec.ui.record_bar import RecordBar

    bar = RecordBar()
    bar.update_stats(73, 12_400_000)
    bar.show()
    app.processEvents()
    bar.set_pen_checked(True)
    bar.set_tool("rect")
    app.processEvents()
    bar.grab().save(str(out / "ui-record-bar.png"))
    bar.close()

    # 4. 标注编辑器
    editor = Editor(sample, str(out), title="标注")
    editor.show()
    app.processEvents()
    editor._select_tool("arrow")
    editor.grab().save(str(out / "ui-editor.png"))
    editor.close()

    # 4. 区域选择遮罩（手工喂一张底图，避免真的铺满桌面）
    from markrec.capture.selector import RegionSelector

    selector = RegionSelector(mode="record")
    selector.setGeometry(QRect(0, 0, 1000, 620))
    selector._image = pil_to_qimage(sample.resize((1000, 620)))
    selector._geo.logical = QRect(0, 0, 1000, 620)
    selector._origin = QPoint(210, 150)
    selector._current = QPoint(742, 470)
    selector.show()
    app.processEvents()
    selector.grab().save(str(out / "ui-selector.png"))
    selector.close()

    print("saved to", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

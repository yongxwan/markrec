"""临时调试：录制链路为什么没回信号。"""

import sys, time, threading, traceback
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QCoreApplication
from markrec.recorder import RecordConfig, Recorder

app = QCoreApplication(sys.argv)
region = {"left": 80, "top": 80, "width": 640, "height": 360}
cfg = RecordConfig(monitor=region, region=region, fps=20, out_dir="C:/temp/mrtest", title="")
rec = Recorder()
rec.started.connect(lambda p: print("STARTED", p, flush=True))
rec.finished.connect(lambda p: print("FINISHED", p, flush=True))
rec.failed.connect(lambda m: print("FAILED", m, flush=True))
rec.notice.connect(lambda m: print("NOTICE", m, flush=True))
print("start ->", rec.start(cfg, None), flush=True)
time.sleep(2.0)
print("thread alive:", rec._thread.is_alive() if rec._thread else None, flush=True)
rec.stop(wait=True)
print("after stop, thread:", rec._thread, flush=True)
time.sleep(1.0)

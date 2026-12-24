"""Flushed diagnostic logging and faulthandler setup (safe under pythonw.exe)."""

from __future__ import annotations

import faulthandler
import threading
import time
from pathlib import Path

from core.config import APP_DATA_DIR

LOG_PATH = APP_DATA_DIR / "app.log"
_lock = threading.Lock()
_fault_fh = None


def init_logging() -> Path:
    global _fault_fh
    APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    if _fault_fh is None:
        try:
            _fault_fh = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
            faulthandler.enable(file=_fault_fh, all_threads=True)
        except Exception:
            pass
    log(f"=== Session start (log={LOG_PATH}) ===")
    return LOG_PATH


def log(msg: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}\n"
    with _lock:
        try:
            APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line)
                fh.flush()
        except Exception:
            pass

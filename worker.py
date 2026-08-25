"""Background worker thread for GUI — prevents UI freezes."""

from __future__ import annotations

import logging
import os
import queue
import sys
import tempfile
import threading
import traceback
from collections.abc import Callable
from pathlib import Path

def _select_log_file() -> tuple[Path, Path]:
    """Choose a writable per-user log path, with a temp fallback."""
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        preferred_root = (
            Path(appdata)
            if appdata
            else Path.home() / "AppData" / "Roaming"
        )
        candidates = [preferred_root / "HYDROGEN_EXE"]
    else:
        candidates = [Path.home() / ".hydrogen_exe"]
    candidates.append(Path(tempfile.gettempdir()) / "HYDROGEN_EXE")

    for directory in candidates:
        try:
            directory.mkdir(parents=True, exist_ok=True)
            log_file = directory / "hydrogen_exe.log"
            log_file.touch(exist_ok=True)
            return directory, log_file
        except OSError:
            continue

    # The system temp directory should normally be writable. Keep the import
    # usable even in a severely restricted environment so the GUI can report
    # the actual failure instead of crashing while importing worker.py.
    return candidates[-1], candidates[-1] / "hydrogen_exe.log"


_LOG_DIR, _LOG_FILE = _select_log_file()

logger = logging.getLogger("hydrogen_exe")
logger.setLevel(logging.DEBUG)
logger.propagate = False

if not logger.handlers:
    try:
        _file_handler = logging.FileHandler(_LOG_FILE, encoding="utf-8")
    except OSError:
        _file_handler = logging.NullHandler()
    _file_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    )
    logger.addHandler(_file_handler)


class Worker(threading.Thread):
    """Run a task function in a background thread.

    The background thread only writes to a result queue. Tk polling and
    callbacks are scheduled by start(), which must be called on the GUI thread.
    """

    _POLL_INTERVAL_MS = 10

    def __init__(
        self,
        tk_root,
        task_func: Callable,
        args: tuple = (),
        kwargs: dict | None = None,
        callback: Callable | None = None,
        error_callback: Callable | None = None,
    ) -> None:
        super().__init__(daemon=True)
        self._root = tk_root
        self._task_func = task_func
        self._args = args
        self._kwargs = kwargs or {}
        self._callback = callback
        self._error_callback = error_callback
        self._result_queue: queue.Queue[tuple[str, object]] = queue.Queue(maxsize=1)

    def start(self) -> None:
        """Start the task and register result polling from the caller thread."""
        super().start()
        self._schedule_poll(0)

    def _schedule_poll(self, delay_ms: int) -> None:
        try:
            self._root.after(delay_ms, self._poll_result)
        except Exception:
            logger.debug("Worker result polling stopped because Tk root is unavailable")

    def _poll_result(self) -> None:
        try:
            outcome, payload = self._result_queue.get_nowait()
        except queue.Empty:
            if self.is_alive():
                self._schedule_poll(self._POLL_INTERVAL_MS)
            return

        if outcome == "success":
            if self._callback:
                self._callback(payload)
        elif self._error_callback:
            self._error_callback(payload)

    def run(self) -> None:
        try:
            logger.info("Worker started: %s", self._task_func.__name__)
            result = self._task_func(*self._args, **self._kwargs)
            logger.info("Worker finished: %s", self._task_func.__name__)
            self._result_queue.put(("success", result))
        except Exception:
            tb = traceback.format_exc()
            logger.error("Worker error: %s\n%s", self._task_func.__name__, tb)
            self._result_queue.put(("error", tb))

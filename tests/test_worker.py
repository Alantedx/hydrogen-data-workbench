"""Tests for thread-safe Tkinter worker result dispatch."""

from __future__ import annotations

import threading
import time

import pytest

import worker
from worker import Worker


class _QueuedRoot:
    def __init__(self) -> None:
        self.main_thread_id = threading.get_ident()
        self.after_thread_ids: list[int] = []
        self.pending: list[tuple[object, tuple]] = []

    def after(self, _delay_ms, callback, *args):
        self.after_thread_ids.append(threading.get_ident())
        self.pending.append((callback, args))

    def pump_once(self) -> bool:
        if not self.pending:
            return False
        callback, args = self.pending.pop(0)
        callback(*args)
        return True


class _NoTkRoot:
    def after(self, *_args, **_kwargs):
        raise AssertionError("Worker.run() must not call Tkinter APIs")


def _pump_until(root: _QueuedRoot, predicate, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if root.pump_once() and predicate():
            return
        time.sleep(0.001)
    raise AssertionError("Timed out waiting for worker callback")


def test_run_never_calls_tk_api_directly():
    callback_values = []
    worker = Worker(
        _NoTkRoot(),
        task_func=lambda: 42,
        callback=callback_values.append,
    )

    worker.run()

    assert callback_values == []


def test_success_callback_is_dispatched_once_from_main_thread():
    root = _QueuedRoot()
    callback_calls: list[tuple[int, str]] = []
    worker = Worker(
        root,
        task_func=lambda: "done",
        callback=lambda value: callback_calls.append((threading.get_ident(), value)),
    )

    worker.start()
    _pump_until(root, lambda: bool(callback_calls))
    worker.join(timeout=1)

    assert callback_calls == [(root.main_thread_id, "done")]
    assert root.after_thread_ids
    assert set(root.after_thread_ids) == {root.main_thread_id}


def test_error_callback_is_dispatched_once_from_main_thread():
    root = _QueuedRoot()
    callback_calls: list[tuple[int, str]] = []

    def fail():
        raise ValueError("bad cycle file")

    worker = Worker(
        root,
        task_func=fail,
        error_callback=lambda text: callback_calls.append((threading.get_ident(), text)),
    )

    worker.start()
    _pump_until(root, lambda: bool(callback_calls))
    worker.join(timeout=1)

    assert len(callback_calls) == 1
    assert callback_calls[0][0] == root.main_thread_id
    assert "ValueError: bad cycle file" in callback_calls[0][1]
    assert set(root.after_thread_ids) == {root.main_thread_id}


def test_restarting_same_worker_keeps_thread_runtime_error():
    root = _QueuedRoot()
    worker = Worker(root, task_func=lambda: None)
    worker.start()
    worker.join(timeout=1)

    with pytest.raises(RuntimeError):
        worker.start()


def test_log_file_prefers_user_appdata_directory(monkeypatch, tmp_path):
    monkeypatch.setattr(worker.sys, "platform", "win32")
    appdata = tmp_path / "AppData" / "Roaming"
    monkeypatch.setenv("APPDATA", str(appdata))

    log_dir, log_file = worker._select_log_file()

    assert log_dir == appdata / "HYDROGEN_EXE"
    assert log_file == log_dir / "hydrogen_exe.log"
    assert log_file.is_file()

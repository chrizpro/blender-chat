# SPDX-License-Identifier: GPL-3.0-or-later
"""
Run callables on Blender's main thread from worker threads.

Worker threads must never touch ``bpy``. They call :func:`call`, which queues the
function and blocks until the timer (running on the main thread) has executed it.
"""

import queue
import threading

import bpy

__all__ = ("call", "start", "stop", "add_pump_hook")

_queue = queue.Queue()
_hooks = []
_running = False

_INTERVAL = 0.1


class _Job:
    __slots__ = ("fn", "args", "event", "value", "error")

    def __init__(self, fn, args):
        self.fn = fn
        self.args = args
        self.event = threading.Event()
        self.value = None
        self.error = None


def call(fn, *args, timeout=600.0):
    """Run ``fn(*args)`` on the main thread and return its result (raises on error/timeout)."""
    if not _running:
        raise RuntimeError("Blender Chat main-thread pump is not running")
    job = _Job(fn, args)
    _queue.put(job)
    if not job.event.wait(timeout):
        raise TimeoutError("Timed out waiting for Blender's main thread")
    if job.error is not None:
        raise job.error
    return job.value


def add_pump_hook(fn):
    """Register a no-argument callable run on every tick (main thread)."""
    if fn not in _hooks:
        _hooks.append(fn)


def _pump():
    while True:
        try:
            job = _queue.get_nowait()
        except queue.Empty:
            break
        try:
            job.value = job.fn(*job.args)
        except BaseException as ex:  # pylint: disable=broad-exception-caught
            job.error = ex
        finally:
            job.event.set()
    for hook in list(_hooks):
        try:
            hook()
        except Exception:  # pylint: disable=broad-exception-caught
            import traceback
            traceback.print_exc()
    return _INTERVAL if _running else None


def start():
    global _running
    _running = True
    if not bpy.app.timers.is_registered(_pump):
        bpy.app.timers.register(_pump, first_interval=_INTERVAL, persistent=True)


def stop():
    global _running
    _running = False
    if bpy.app.timers.is_registered(_pump):
        bpy.app.timers.unregister(_pump)
    # Release anything still waiting.
    while True:
        try:
            job = _queue.get_nowait()
        except queue.Empty:
            break
        job.error = RuntimeError("Blender Chat stopped")
        job.event.set()

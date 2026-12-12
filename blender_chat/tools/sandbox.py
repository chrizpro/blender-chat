# SPDX-License-Identifier: GPL-3.0-or-later
"""
Weak guard rails for LLM generated code (not a security boundary).

The blocked operator list follows the Blender Lab MCP add-on's ``weak_sandbox.py``
(GPL-3.0-or-later, Blender Authors).
"""

import io
import sys

__all__ = ("Guard", "BLOCKED_OPS")

BLOCKED_OPS = {
    "wm.quit_blender": "Terminates the Blender process",
    "wm.read_factory_settings": "Resets all user preferences and the startup file",
    "wm.read_factory_userpref": "Resets all user preferences",
    "wm.read_userpref": "May reset user preferences and disable add-ons",
}


def _blocked_exit(*_args, **_kwargs):
    raise RuntimeError("sys.exit() is not allowed in generated code")


class Guard:
    """Context manager: captures stdout/stderr, blocks a few destructive calls."""

    def __init__(self):
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()

    def __enter__(self):
        import bpy.ops as bpy_ops

        self._old_out, self._old_err = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = self.stdout, self.stderr
        self._old_exit = sys.exit
        sys.exit = _blocked_exit
        self._bpy_ops = bpy_ops
        self._old_create = bpy_ops._op_create_function
        original = self._old_create

        def filtered(module, func):
            key = "{:s}.{:s}".format(module, func)
            if key in BLOCKED_OPS:
                reason = BLOCKED_OPS[key]

                def blocked(*_a, **_k):
                    raise RuntimeError("bpy.ops.{:s} is not allowed in generated code: {:s}".format(key, reason))

                return blocked
            return original(module, func)

        bpy_ops._op_create_function = filtered
        return self

    def __exit__(self, *_exc):
        self._bpy_ops._op_create_function = self._old_create
        sys.exit = self._old_exit
        sys.stdout, sys.stderr = self._old_out, self._old_err
        return False

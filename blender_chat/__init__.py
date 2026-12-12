# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender Chat: an AI chat panel that can inspect and edit the open scene."""

import os
import threading

import bpy

from . import chat_state, mainthread, prefs, session_glue, tools, ui
from .providers import ProviderError, cli, codex_models

__all__ = ("register", "unregister")


def _prepare_codex(p):
    """Background: fetch Codex's current model list (so "Latest" is the latest) and its feature list."""
    try:
        exe = ui._cli_exe(p, "CODEX")  # pylint: disable=protected-access
    except ProviderError:
        return

    def work():
        cli.codex_disable_flags(exe)  # cached; makes the first message start faster
        if codex_models.needs_refresh() and codex_models.refresh(exe):
            chat_state.STATE.touch()

    threading.Thread(target=work, daemon=True, name="BlenderChatModels").start()


def _late_init():
    """Runs once shortly after registration, when preferences are available."""
    p = prefs.get_prefs()
    if p is None:
        return None
    codex_models.set_cache_dir(os.path.join(bpy.utils.user_resource('CONFIG'), "blender_chat"))
    if prefs.apply_new_defaults(p):
        bpy.context.preferences.is_dirty = True
    prefs.sync_tool_toggles(p)
    if not chat_state.STATE.entries:  # Resume this file's conversation (skipped on a live reload).
        session_glue.attach_current_file()
    if p.use_mcp and bpy.app.online_access:
        ui.start_mcp_refresh(p)
    if p.transport == 'CLI':
        if p.provider == 'CODEX':
            _prepare_codex(p)
        ui.check_login_async(p, p.provider)  # Show "Log in" before the first message fails, not after.
    return None


def register():
    for cls in prefs.classes:
        bpy.utils.register_class(cls)
    ui.register()
    session_glue.register()
    mainthread.start()
    bpy.app.timers.register(_late_init, first_interval=0.5, persistent=False)


def unregister():
    if bpy.app.timers.is_registered(_late_init):
        bpy.app.timers.unregister(_late_init)
    chat_state.shutdown()
    session_glue.unregister()
    mainthread.stop()
    ui.unregister()
    for cls in reversed(prefs.classes):
        bpy.utils.unregister_class(cls)

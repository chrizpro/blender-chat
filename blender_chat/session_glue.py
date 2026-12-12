# SPDX-License-Identifier: GPL-3.0-or-later
"""
Ties the chat session to the open .blend file.

- The .blend stores only a random session id (a custom property on a Scene).
- The transcript, model-session ids and project notes live in the user's config folder, keyed by that id.
- Opening a file resumes its session; saving a copy under a new name forks it; unsaved files stay temporary.

Modes (Preferences > Session Memory): REMEMBER (persist per .blend), RUN (memory only, while Blender is open),
FRESH (no model memory between messages, a short recap), NONE (nothing from earlier messages).
"""

import os

import bpy
from bpy.app.handlers import persistent

from . import prefs as prefs_mod, scene_context, sessions
from .chat_state import STATE

__all__ = ("register", "unregister", "ensure_id", "persist", "new_session", "attach_current_file", "transcript_text",
           "scene_brief")

_ID_KEY = "blender_chat_session"
_store = None
_snapshots = {}  # in-memory session snapshots for this Blender run, by key
_UNSAVED = "unsaved"
_pending_fork = {}  # set by save_pre when a save writes the session to a new file name


def store():
    global _store
    if _store is None:
        base = os.path.join(bpy.utils.user_resource('CONFIG'), "blender_chat", "sessions")
        _store = sessions.SessionStore(base)
    return _store


def mode():
    prefs = prefs_mod.get_prefs()
    return prefs.session_mode if prefs is not None else "FRESH"


def _same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def read_scene_id():
    for scene in bpy.data.scenes:
        value = scene.get(_ID_KEY)
        if value:
            return str(value)
    return None


def write_scene_id(sid):
    """Store *sid* on the current scene and on every scene that already carries an id (read_scene_id reads the
    first one it finds, so a stale id on another scene must not survive)."""
    for scene in bpy.data.scenes:
        if scene.get(_ID_KEY):
            scene[_ID_KEY] = sid
    bpy.context.scene[_ID_KEY] = sid


def _key(sid, path):
    return sid or ("path:" + path if path else _UNSAVED)


def ensure_id():
    """Call on the main thread before a message is sent: makes sure the session knows its id/file/key."""
    path = bpy.data.filepath
    sid = STATE.session.get("id")
    if mode() == "REMEMBER":
        sid = sid or read_scene_id() or sessions.new_id()
        if read_scene_id() != sid:
            write_scene_id(sid)
    else:
        sid = None
    STATE.session = {"id": sid, "file": path, "key": _key(sid, path)}


def persist():
    """Save the session after a turn (safe on a worker thread: touches no bpy data)."""
    session = STATE.session
    key = session.get("key")
    if key is None:
        return
    data = STATE.snapshot()
    _snapshots[key] = data
    if STATE.mode == "REMEMBER" and session.get("id") and session.get("file"):
        store().save(session["id"], dict(data, file=session["file"]))


def new_session():
    """Start over with an empty conversation (notes are kept). Main thread."""
    if STATE.busy:
        return False
    STATE.clear()
    persist_now()
    sid = STATE.session.get("id")
    if sid:
        store().delete_archive(sid)
    return True


def archive(items):
    """Old turns trimmed from the panel: kept on disk for the transcript (Remember per .blend only)."""
    session = STATE.session
    if STATE.mode == "REMEMBER" and session.get("id") and session.get("file"):
        store().append_archive(session["id"], items)


def scene_brief():
    """The scene-context block for the next message (main thread). Empty if it cannot be computed."""
    try:
        sel = scene_context.selection()
        last = STATE.last_selection
        changed = last is not None and (last.get("active") != sel.get("active")
                                        or set(last.get("selected", ())) != set(sel.get("selected", ())))
        count = len(bpy.context.view_layer.objects)
        recent = [] if mode() == "NONE" else STATE.recent_changes(5)  # No memory: no hints about earlier messages.
        return scene_context.brief(sel, recent, changed, count)
    except Exception:  # pylint: disable=broad-exception-caught
        return ""


def persist_now():
    """Main-thread variant of persist(): refreshes the mode and session key first."""
    STATE.mode = mode()
    ensure_id()
    persist()


def _empty():
    return {"entries": [], "cli_sessions": {}, "usage": {}, "notes": [], "context": {}}


def attach_current_file():
    """Switch to the session that belongs to the file that is open now."""
    if STATE.busy:
        return
    path = bpy.data.filepath
    sid = read_scene_id() if mode() == "REMEMBER" else None
    key = _key(sid, path)
    data = None
    forked = False
    if mode() == "REMEMBER" and sid and path:
        data = store().load(sid)
        if data:
            hint = data.get("file", "")
            if hint and not _same_file(hint, path) and os.path.exists(hint):
                # The same session id sits in another file that still exists: this one is a copy. Fork.
                sid = sessions.new_id()
                write_scene_id(sid)
                key = sid
                data = dict(data, cli_sessions={}, id=sid)
                forked = True
    if data is None and key != _UNSAVED:  # File > New is a new conversation, not the last unsaved one
        data = _snapshots.get(key)
    STATE.session = {"id": sid, "file": path, "key": key}
    STATE.restore(data or _empty())
    if forked:
        STATE.note("This file looks like a copy of another .blend. It keeps the transcript and notes but starts a "
                   "new model session.", "info")


@persistent
def _on_load_pre(_arg=None):
    key = STATE.session.get("key")
    if key and key != _UNSAVED and not STATE.busy and (STATE.entries or STATE.notes):
        _snapshots[key] = STATE.snapshot()


@persistent
def _on_load_post(_arg=None):
    attach_current_file()


@persistent
def _on_save_pre(target=None, *_args):
    """
    Saving to a new name while the session's file still exists makes a copy: give it its own session id *before*
    Blender writes the file, so the copy on disk carries the new id (save_post runs after the write).
    """
    _pending_fork.clear()
    if mode() != "REMEMBER" or STATE.busy or not isinstance(target, str) or not target:
        return
    sid = STATE.session.get("id") or read_scene_id()
    if not sid:
        if not (STATE.entries or STATE.notes):
            return  # nothing to keep: files saved without using the chat get no id
        # The chat ran in another mode (no id), and Remember is on now: give it an id before the write.
        sid = sessions.new_id()
        write_scene_id(sid)
        STATE.session = dict(STATE.session, id=sid)
        return
    if read_scene_id() != sid:
        write_scene_id(sid)
    hint = (store().load(sid) or {}).get("file", "") or bpy.data.filepath
    if hint and not _same_file(hint, target) and os.path.exists(hint):
        new = sessions.new_id()
        write_scene_id(new)
        _pending_fork.update(old=sid, new=new, target=target)


@persistent
def _on_save_post(target=None, *_args):
    """A temporary session becomes saved; Save As forks; Save Copy gives the copy its own session."""
    if mode() != "REMEMBER" or STATE.busy:
        _pending_fork.clear()
        return
    path = bpy.data.filepath
    fork = dict(_pending_fork)
    _pending_fork.clear()
    if fork:
        if path and _same_file(path, fork["target"]):  # Save As: this open file is now the copy
            STATE.cli_sessions = {"CLAUDE": {"id": None}, "CODEX": {"id": None}}
            STATE.session = {"id": fork["new"], "file": path, "key": fork["new"]}
            STATE.note("Saved as a copy: this file now has its own session and a fresh model memory.", "info")
            persist()
        else:  # Save Copy: the open file keeps its session; the copy on disk gets its own
            write_scene_id(fork["old"])
            data = dict(STATE.snapshot(), cli_sessions={}, file=fork["target"])
            store().save(fork["new"], data)
        return
    sid = STATE.session.get("id") or read_scene_id()
    if not path or not sid:
        return
    STATE.mode = "REMEMBER"  # the setting now, not the mode of the last message (it may have been Recap)
    STATE.session = {"id": sid, "file": path, "key": sid}
    persist()


def transcript_text():
    """Plain-text transcript of the whole conversation (for the Text Editor)."""
    lines = []
    with STATE.lock:
        entries = list(STATE.entries)
        archived = list(STATE.archived)
    sid = STATE.session.get("id")
    if STATE.mode == "REMEMBER" and sid:
        archived = store().load_archive(sid) or archived
    if archived:
        entries = sessions.deserialize_entries(archived) + entries
        lines.append("(The first {:d} turns are archived: no longer shown in the panel.)".format(
            sum(1 for e in archived if e.get("role") == "user")))
    for e in entries:
        role = e.get("role")
        if role == "user":
            lines += ["", "=== You ===", e.get("text", "")]
            for img in e.get("images", ()):
                lines.append("[image: {:s}]".format(img.get("name", "")))
        elif role == "assistant" and (e.get("text") or "").strip():
            lines += ["", "=== Assistant ===", e["text"]]
        elif role == "note":
            if e.get("kind") == "tool":
                lines.append("[tool: {:s} ({:s})]".format(e.get("name", ""), str(e.get("state", ""))))
                code = (e.get("args") or {}).get("code")
                if isinstance(code, str):
                    lines += ["```python", code, "```"]
            else:
                lines.append("[{:s}] {:s}".format(e.get("kind", "info"), e.get("text", "")))
    return "\n".join(lines).strip() + "\n"


def register():
    STATE.on_turn_end = persist
    STATE.on_archive = archive
    for handlers, fn in ((bpy.app.handlers.load_pre, _on_load_pre), (bpy.app.handlers.load_post, _on_load_post),
                         (bpy.app.handlers.save_pre, _on_save_pre), (bpy.app.handlers.save_post, _on_save_post)):
        if fn not in handlers:
            handlers.append(fn)


def unregister():
    STATE.on_turn_end = None
    STATE.on_archive = None
    for handlers, fn in ((bpy.app.handlers.load_pre, _on_load_pre), (bpy.app.handlers.load_post, _on_load_post),
                         (bpy.app.handlers.save_pre, _on_save_pre), (bpy.app.handlers.save_post, _on_save_post)):
        if fn in handlers:
            handlers.remove(fn)

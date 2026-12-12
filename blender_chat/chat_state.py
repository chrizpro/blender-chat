# SPDX-License-Identifier: GPL-3.0-or-later
"""
Conversation state and the agent loop.

The loop runs on a worker thread and never touches ``bpy``: scene access goes through
``mainthread.call`` (inside ``tools.run_tool``), and settings arrive as a plain dict snapshot.
"""

import threading
import time
import uuid

from . import mainthread, providers, sessions, tools
from .providers import AuthError, ProviderError, SessionLost, Stopped, cli
from .tools import inprocess as _inprocess
from .tools.bridge import Bridge

__all__ = ("STATE", "ChatState", "shutdown")

_API_ROLES = {"user", "assistant", "tool"}


def build_system_prompt(settings, enabled_names, notes=()):
    lines = [
        "You are Blender Chat, an assistant embedded in Blender {:s}. You can only see and change the open scene "
        "through the tools you are given.".format(settings.get("blender_version", "")),
        "",
        "Guidelines:",
        "- Look before you edit: use the inspection tools for object names and state instead of guessing.",
        "- Scripts use bpy and should be small and focused. Assign a dict to `result` to return data. Prefer the data "
        "API; when using bpy.ops, set the active object and mode explicitly first.",
        "- Each script run is one undo step, so the user can undo with Ctrl+Z.",
        "- Be concise. Do not paste long code into the chat unless asked; after making changes, say what changed in "
        "a sentence or two.",
        "- Screenshots are expensive; only take one when appearance matters.",
        "- Scripts have a preinstalled `gn` module for Geometry Nodes (call gn.help() before using it).",
        "- Messages may start with a [Scene context] block computed by the add-on (mode, active object, selection, "
        "what you changed recently) and sometimes a recap of earlier messages. Trust it: do not call inspection "
        "tools just to re-check what it already says. Use it to resolve 'it', 'that', 'the cube' and similar "
        "references. Never mention the block itself to the user.",
        "- Save steps: do related edits in one script. A script's result already lists the scene changes it made.",
        "- If a script, document or list would run past about 40 lines, create a Text datablock "
        "(bpy.data.texts.new) holding it and reply with a short summary plus the datablock's name.",
    ]
    if "search_manual" in enabled_names:
        lines.append("- For how-do-I-do-this-in-Blender questions, answer with the menu path and keyboard shortcut first, "
                     "then one line on what it does and the manual page you used (search_manual, then read_doc_page for "
                     "details). If the manual has no exact click path, say that rather than inventing one. Do not write "
                     "a script unless asked.")
    if "remember" in enabled_names:
        lines.append("- Use `remember` sparingly for durable preferences and decisions (style, units, naming, things "
                     "not to touch). One short note each; never store secrets.")
    if settings.get("build_mode") == "NODES":
        lines.append(
            "- Build approach: Geometry Nodes first. The user chose this because they want to see and edit the node "
            "graph. Build every new shape or structure as a Geometry Nodes modifier on an object rather than with "
            "primitives or baked geometry, even simple ones like a ring (for example Curve Circle + Curve to Mesh). "
            "Use gn.help() once, expose adjustable values as group inputs with sensible defaults and ranges, name the "
            "group and key nodes, keep the graph tidy with gn.layout, and verify with gn.check(obj). Materials, "
            "lights, cameras, renaming, moving and deleting need no nodes. In your reply name the object and tell the "
            "user which inputs they can tweak; the add-on selects it and offers a Show Nodes button.")
    if "execute_script" not in enabled_names:
        lines.append("- Script execution is disabled, so you cannot modify the scene. Explain what to do in words, "
                     "with short snippets if useful.")
    if notes:
        lines += ["", "Project notes (saved with this file):"] + ["- " + n for n in notes]
    return "\n".join(lines)


def _fmt_k(n):
    return "{:.0f}k".format(n / 1000.0) if n >= 1000 else str(n)


def compose_prompt(text, scene_brief="", recap="", notes=()):
    """The text actually sent for one message: notes, recap, scene context, then the user's words."""
    parts = []
    if notes:
        parts.append("[Project notes: " + "; ".join(notes) + "]")
    if recap:
        parts.append("[Earlier in this conversation]\n" + recap)
    if scene_brief:
        parts.append(scene_brief)
    if not parts:
        return text
    return "\n\n".join(parts) + "\n\n[User message]\n" + text


def with_context(entries):
    """API transport: copy user entries with their recap (always) and scene context (latest message only)."""
    last_user = max((i for i, e in enumerate(entries) if e["role"] == "user"), default=-1)
    out = []
    for i, e in enumerate(entries):
        if e["role"] == "user" and (e.get("recap") or (i == last_user and e.get("context"))):
            e = dict(e, text=compose_prompt(e["text"], e.get("context", "") if i == last_user else "",
                                            e.get("recap", "")))
        out.append(e)
    return out


def trim_history(entries, max_turns):
    """Keep the last *max_turns* user turns (whole turns, so tool calls stay paired with results)."""
    user_idx = [i for i, e in enumerate(entries) if e["role"] == "user"]
    if max_turns <= 0 or len(user_idx) <= max_turns:
        return entries
    return entries[user_idx[-max_turns]:]


class ChatState:
    def __init__(self):
        self.lock = threading.RLock()
        self.entries = []
        self.busy = False
        self.status = ""
        self.streaming = ""
        self.pending = None  # approval request dict, or None
        self.usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
        self.last_usage = {}
        self.dirty = True
        self.cli_sessions = {"CLAUDE": {"id": None}, "CODEX": {"id": None}}
        self.attachments = []  # images queued for the next message (dicts from attachments.py)
        self.view_turn = None  # None follows the latest turn; otherwise the turn index being viewed
        self.expanded = set()  # UI keys such as "steps:3" / "text:3" the user has opened
        self.limits = {}  # provider -> {"windows": [...], "plan": str, "updated": unix time}
        self.notes = []  # short durable project notes (kept across "new session")
        self.context = {}  # {"tokens", "window"}: size of the conversation as of the last request
        self.revealed = {}  # reveal key -> number of lines currently shown for long replies
        self.session = {"id": None, "file": ""}  # which .blend session this is (see session_glue)
        self.mode = "FRESH"
        self.on_turn_end = None  # callable run (on the worker thread) after each turn
        self.on_archive = None  # callable(serialized entries) when old turns are trimmed from the chat
        self.archived = []  # serialized entries trimmed from the chat this Blender run (for the transcript)
        self.last_selection = None  # selection() at the end of the last turn, to tell if the user changed it
        self.login = {}  # provider -> {"ok": bool, "detail": str}; filled by login checks and by errors
        self.retry_requested = False  # set by the login watcher; the UI pump resends on the main thread
        self.compact_requested = False  # the user pressed "Summarize now"
        self._api_floor = 0  # API transport: entries before this index were summarized away
        self._bridge = None
        self._turn_entry = None
        self._stop = threading.Event()
        self._thread = None

    # -- helpers --------------------------------------------------------------

    def touch(self):
        self.dirty = True

    def should_stop(self):
        return self._stop.is_set()

    def note(self, text, kind="info", **extra):
        with self.lock:
            self.entries.append({"role": "note", "kind": kind, "text": text, **extra})
        self.touch()

    def add_attachment(self, att, limit):
        with self.lock:
            if len(self.attachments) >= limit:
                return False
            self.attachments.append(att)
        self.touch()
        return True

    def remove_attachment(self, index):
        with self.lock:
            if not 0 <= index < len(self.attachments):
                return
            att = self.attachments.pop(index)
        self._discard_files([att])
        self.touch()

    @staticmethod
    def _discard_files(atts):
        import os
        for att in atts:
            try:
                os.remove(att.get("path", ""))
            except OSError:
                pass

    def clear(self):
        if self.busy:
            return
        with self.lock:
            leftovers = list(self.attachments)
            for e in self.entries:
                leftovers.extend(e.get("images", []))
            self.attachments = []
        self._discard_files(leftovers)
        with self.lock:
            self.entries = []
            self.usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
            self.last_usage = {}
            self.streaming = ""
            self.status = ""
            self.cli_sessions = {"CLAUDE": {"id": None}, "CODEX": {"id": None}}
            self.view_turn = None
            self.expanded = set()
            self.revealed = {}
            self.context = {}
            self.archived = []
            self._api_floor = 0
            self.compact_requested = False
        self.touch()

    # -- notes ----------------------------------------------------------------

    def add_note(self, text):
        text = " ".join(text.split())[:200]
        with self.lock:
            if text in self.notes:
                return "Already noted."
            if len(self.notes) >= 20:
                return "Notes are full (20). Ask the user to remove some."
            self.notes.append(text)
        self.touch()
        return "Noted: " + text

    def remove_note(self, index):
        with self.lock:
            if 0 <= index < len(self.notes):
                self.notes.pop(index)
        self.touch()

    # -- sessions (storage format lives in sessions.py) -------------------------

    def snapshot(self):
        with self.lock:
            return {
                "entries": sessions.serialize_entries(self.entries),
                "cli_sessions": {k: dict(v) for k, v in self.cli_sessions.items()},
                "usage": dict(self.usage),
                "notes": list(self.notes),
                "context": dict(self.context),
            }

    def restore(self, data, keep_notes=False):
        """Replace the conversation with a stored session (never while a turn is running)."""
        if self.busy:
            return False
        with self.lock:
            self.entries = sessions.deserialize_entries(data.get("entries"))
            sess = data.get("cli_sessions") or {}
            self.cli_sessions = {"CLAUDE": dict(sess.get("CLAUDE") or {"id": None}),
                                 "CODEX": dict(sess.get("CODEX") or {"id": None})}
            self.usage = dict({"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}, **(data.get("usage") or {}))
            if not keep_notes:
                self.notes = list(data.get("notes") or [])
            self.context = dict(data.get("context") or {})
            self.view_turn = None
            self.expanded = set()
            self.revealed = {}
            self.streaming = ""
            self.last_usage = {}
            self.archived = []
            self._api_floor = 0
        self.touch()
        return True

    def reveal(self, key, mode, step):
        """Page through a long reply: MORE adds *step* lines, ALL shows everything, LESS collapses."""
        with self.lock:
            if mode == "LESS":
                self.revealed.pop(key, None)
            elif mode == "ALL":
                self.revealed[key] = 10 ** 6
            else:
                self.revealed[key] = self.revealed.get(key, step) + step
        self.touch()

    def add_usage(self, usage):
        """Add one request's usage to the session totals and to the current turn."""
        with self.lock:
            turn = self._turn_entry["usage"] if self._turn_entry is not None else {}
            for key in ("input", "output", "cache_read", "cache_write"):
                value = int((usage or {}).get(key, 0) or 0)
                self.usage[key] += value
                turn[key] = turn.get(key, 0) + value
            cost = (usage or {}).get("cost_usd")
            if cost:
                turn["cost_usd"] = turn.get("cost_usd", 0.0) + float(cost)
            self.last_usage = dict(usage or {})

    def set_limits(self, provider, data):
        if data and data.get("windows"):
            with self.lock:
                self.limits[provider] = dict(data, updated=time.time())
            self.touch()

    def _on_text(self, delta):
        self.streaming += delta
        self.touch()

    # -- public actions -------------------------------------------------------

    def send(self, text, settings, specs, scene_brief=""):
        """
        Start a turn. *scene_brief* is the scene-context block computed on the main thread (scene_context.brief).
        Returns False when there is nothing to send or a turn is already running.
        """
        text = text.strip()
        images_off = not settings.get("send_images", True)
        if self.busy or not (text or (self.attachments and not images_off)):
            return False
        text = text or "Please look at the attached image(s)."
        self._gn_begin_turn()
        self.mode = settings.get("session_mode", "FRESH")
        recap = ""
        compacted = 0
        history_reset = 0
        if self.mode in ("FRESH", "NONE"):  # No model memory between messages: each one starts a new model session.
            self.cli_sessions = {"CLAUDE": {"id": None}, "CODEX": {"id": None}}
            if self.mode == "FRESH":  # ...seeded with a short recap. NONE sends nothing from earlier messages.
                with self.lock:
                    recap = sessions.digest(self.entries, max_turns=2, max_chars=1500, answer_chars=400)
        elif self._should_compact(settings):
            with self.lock:
                recap = sessions.digest(self.entries, max_turns=4, max_chars=3500)
            self.cli_sessions = {"CLAUDE": {"id": None}, "CODEX": {"id": None}}
            self._api_floor = len(self.entries)
            compacted = self.context.get("tokens", 0) or 1
            self.context = {}
            self.compact_requested = False
        elif self._history_full(settings):
            # The CLI keeps the whole conversation in its own session, so History Turns is applied by starting a
            # fresh session seeded with a recap of the last N turns (the API transport trims per request instead).
            history_reset = int(settings.get("history_turns", 20))
            with self.lock:
                recap = sessions.digest(self.entries, max_turns=history_reset,
                                        max_chars=min(12000, max(3500, 700 * history_reset)))
            self.cli_sessions = {"CLAUDE": {"id": None}, "CODEX": {"id": None}}
            self.context = {}
        dropped = []
        with self.lock:
            entry = {"role": "user", "text": text, "t0": time.time(), "usage": {}}
            if scene_brief and settings.get("scene_context", True):
                entry["context"] = scene_brief
            if recap:
                entry["recap"] = recap
            if self.attachments:
                if images_off:
                    dropped = list(self.attachments)
                else:
                    entry["images"] = list(self.attachments)
                self.attachments = []
            self.entries.append(entry)
            if dropped:
                self.entries.append({"role": "note", "kind": "warn", "text": (
                    "{:d} image{:s} not sent: Send Images to Model is off (Advanced > Behavior).".format(
                        len(dropped), "" if len(dropped) == 1 else "s"))})
            if compacted:
                self.entries.append({"role": "note", "kind": "info", "text": (
                    "Long chat: the model now starts from a short summary of the recent messages instead of the full "
                    "history{:s}. Your transcript is unchanged.".format(
                        " (" + _fmt_k(compacted) + " tokens)" if compacted > 1 else ""))})
            if history_reset:
                self.entries.append({"role": "note", "kind": "info", "text": (
                    "History Turns Sent is {:d}: the model now starts from a recap of the last {:d} turn{:s}. "
                    "Your transcript is unchanged.".format(history_reset, history_reset,
                                                           "" if history_reset == 1 else "s"))})
            self._turn_entry = entry
            self.busy = True
            self.status = "Thinking..."
            self.streaming = ""
            self.view_turn = None
        self._discard_files(dropped)
        self._stop.clear()
        self.touch()
        target = self._run_cli if settings.get("transport") == "CLI" else self._run
        self._thread = threading.Thread(target=target, args=(settings, specs, text), daemon=True, name="BlenderChat")
        self._thread.start()
        return True

    def _should_compact(self, settings):
        if self.compact_requested:
            return True
        limit = int(settings.get("compact_tokens") or 0)
        return bool(limit) and self.context.get("tokens", 0) > limit

    def _history_full(self, settings):
        """CLI transport: the current model session already holds History Turns Sent turns."""
        if settings.get("transport") != "CLI":
            return False
        session = self.cli_sessions.get(settings.get("provider"), {})
        limit = int(settings.get("history_turns") or 0)
        return bool(limit) and bool(session.get("id")) and int(session.get("turns", 0)) >= limit

    def retry(self, settings, specs, scene_brief=""):
        """Resend the last message (after a login or network error). Main thread; returns True if sent."""
        if self.busy:
            return False
        with self.lock:
            starts = [i for i, e in enumerate(self.entries) if e["role"] == "user"]
            if not starts:
                return False
            cut = starts[-1]
            user = self.entries[cut]
            images = [im for im in user.get("images", ()) if im.get("b64")]  # restored sessions have no pixels
            self.entries = self.entries[:cut]
            self.attachments = images + [a for a in self.attachments if a not in images]
            self._api_floor = min(self._api_floor, cut)
            self.retry_requested = False
        return self.send(user.get("text", ""), settings, specs, scene_brief)

    def last_turn_failed(self):
        """``(kind, provider)`` of the error that ended the last turn, or ``(None, None)``."""
        with self.lock:
            for e in reversed(self.entries):
                if e["role"] == "user":
                    break
                if e["role"] == "note" and e.get("kind") in ("auth", "error"):
                    return e["kind"], e.get("provider")
        return None, None

    def recent_changes(self, limit=5):
        """``[(turn_number, changes), ...]`` for the last turns that changed the scene, oldest first."""
        out = []
        with self.lock:
            users = [e for e in self.entries if e["role"] == "user"]
        offset = self.turn_offset()
        for number, e in enumerate(users, 1):
            if e.get("changes"):
                out.append((number + offset, e["changes"]))
        return out[-limit:]

    def turn_offset(self):
        """How many turns were archived before the first one still in the chat (for stable turn numbers)."""
        return sum(1 for e in self.archived if e.get("role") == "user")

    def record_changes(self, changes):
        """Called (main thread) by execute_script with the scene changes it made."""
        from .scene_context import merge_changes
        with self.lock:
            if self._turn_entry is not None and self.busy:
                self._turn_entry["changes"] = merge_changes(self._turn_entry.get("changes"), changes)
        self.touch()

    def stop(self):
        self._stop.set()
        self.resolve_pending(False)

    def resolve_pending(self, approved):
        pending = self.pending
        if pending is not None:
            pending["approved"] = approved
            pending["event"].set()

    # -- agent loop -----------------------------------------------------------

    def _api_history(self, settings):
        with self.lock:
            entries = [e for e in self.entries[self._api_floor:] if e["role"] in _API_ROLES]
        turns = 1 if settings.get("session_mode") in ("FRESH", "NONE") else settings.get("history_turns", 20)
        return with_context(trim_history(entries, turns))

    def _run(self, settings, specs, _text=""):
        by_name = {s.name: s for s in specs}
        provider_tools = [tools.tool_schema_for_provider(s) for s in specs]
        system = build_system_prompt(settings, set(by_name), self.notes)
        completer = providers.get_completer(settings["provider"], settings["transport"])
        try:
            for _step in range(settings.get("max_steps", 12)):
                self.status = "Thinking..."
                self.streaming = ""
                turn = completer(settings, system, self._api_history(settings), provider_tools,
                                 self._on_text, self.should_stop)
                with self.lock:
                    self.streaming = ""
                    self.entries.append({
                        "role": "assistant", "text": turn.text,
                        "tool_calls": turn.tool_calls, "raw": turn.raw,
                    })
                self.add_usage(turn.usage)
                size = sum(int(turn.usage.get(k, 0) or 0) for k in ("input", "cache_read", "cache_write"))
                if size:
                    self.context = {"tokens": size, "window": 1_000_000 if settings["provider"] == "CLAUDE" else 0}
                self.touch()
                if not turn.tool_calls:
                    break
                self._run_tool_calls(turn.tool_calls, by_name, settings)
            else:
                self.note("Stopped after {:d} tool steps (limit in Advanced settings).".format(
                    settings.get("max_steps", 12)), "warn")
        except Stopped:
            self.note("Stopped.", "warn")
        except AuthError as ex:
            self.login[settings["provider"]] = {"ok": False, "detail": "Login expired or missing"}
            self.note(str(ex), "auth", provider=settings["provider"])
        except ProviderError as ex:
            self.note(str(ex), "error")
        except Exception as ex:  # pylint: disable=broad-exception-caught
            import traceback
            traceback.print_exc()
            self.note("Unexpected error: {!r}".format(ex), "error")
        finally:
            self._finish_turn(settings)

    @staticmethod
    def _gn_begin_turn():
        try:
            from .tools import gn_helpers
            gn_helpers.begin_turn()
        except Exception:  # pylint: disable=broad-exception-caught
            pass

    def _reveal_gn(self):
        """After a turn: select what was built with Geometry Nodes and add a 'Show nodes' row to the turn."""
        try:
            from .tools import gn_helpers
            found = mainthread.call(gn_helpers.reveal)
        except Exception:  # pylint: disable=broad-exception-caught
            return
        with self.lock:
            for item in found or ():
                self.entries.append({"role": "note", "kind": "gn", "object": item["object"], "group": item["group"]})

    def _focus_created(self):
        """Select what this turn created (as Blender does when you add an object), and remember the selection."""
        from . import scene_context
        created = [n.rsplit(" (", 1)[0] for n in ((self._turn_entry or {}).get("changes") or {}).get("created", ())]

        def work():
            import bpy
            layer_objects = bpy.context.view_layer.objects  # (timer context: no context.selected_objects)
            objs = [bpy.data.objects.get(n) for n in created]
            objs = [o for o in objs if o is not None and o.name in layer_objects]
            active = layer_objects.active
            if objs and (active is None or active.mode == 'OBJECT'):
                for o in layer_objects:
                    if o.select_get():
                        o.select_set(False)
                for o in objs:
                    o.select_set(True)
                layer_objects.active = objs[-1]
            return scene_context.selection()

        try:
            self.last_selection = mainthread.call(work)
        except Exception:  # pylint: disable=broad-exception-caught
            pass

    def _trim_old_turns(self, keep):
        with self.lock:
            old, kept = sessions.split_old_turns(self.entries, keep)
            if not old:
                return
            self.entries = kept
            self._api_floor = max(0, self._api_floor - len(old))
            self.view_turn = None
            self.expanded = set()
            self.revealed = {}
            archived = sessions.serialize_entries(old)
            self.archived.extend(archived)
        if self.on_archive is not None:
            try:
                self.on_archive(archived)
            except Exception:  # pylint: disable=broad-exception-caught
                import traceback
                traceback.print_exc()

    def _finish_turn(self, settings=None):
        self._focus_created()
        self._reveal_gn()
        if self._turn_entry is not None:
            self._turn_entry["elapsed"] = time.time() - self._turn_entry.get("t0", time.time())
        self.status = ""
        self.streaming = ""
        self.busy = False
        self.pending = None
        if settings and settings.get("max_chat_turns"):
            self._trim_old_turns(int(settings["max_chat_turns"]))
        self.touch()
        if self.on_turn_end is not None:
            try:
                self.on_turn_end()
            except Exception:  # pylint: disable=broad-exception-caught
                import traceback
                traceback.print_exc()

    def bridge(self):
        if self._bridge is None:
            self._bridge = Bridge()
        self._bridge.start()
        return self._bridge

    def _run_cli(self, settings, specs, text):
        """Drive the claude/codex CLI; it owns the loop and calls our tools through the local MCP bridge."""
        by_name = {s.name: s for s in specs}
        provider = settings["provider"]
        bridge = None
        exec_lock = threading.Lock()
        max_steps = int(settings.get("max_steps", 12))
        steps = [0]

        def handler(name, args):
            with exec_lock:  # One approval card at a time, even if the CLI calls tools in parallel.
                steps[0] += 1
                if steps[0] > max_steps:  # The CLI owns the loop, so the step limit is enforced at the tool bridge.
                    if steps[0] == max_steps + 1:
                        self.note("Stopped after {:d} tool steps (limit in Advanced settings).".format(max_steps),
                                  "warn")
                    return tools.ToolResult("Tool step limit reached ({:d} per message). Do not call more tools: "
                                            "tell the user what was done and what is left.".format(max_steps),
                                            None, True)
                result = self._execute({"id": uuid.uuid4().hex, "name": name, "args": args}, by_name, settings)
            return tools.ToolResult(result["text"], result["image_b64"], result["is_error"])

        def on_message(message):
            with self.lock:
                self.streaming = ""
                if message.strip():
                    self.entries.append({"role": "assistant", "text": message, "tool_calls": [], "raw": None})
            self.touch()

        try:
            bridge = self.bridge()
            bridge.configure(specs, handler)
            runner = cli.run_claude if provider == "CLAUDE" else cli.run_codex
            system = build_system_prompt(settings, set(by_name), self.notes)
            self.status = "Thinking..."
            turn = self._turn_entry or {}
            images = list(turn.get("images", []))
            recap = turn.get("recap", "")
            if not recap and not self.cli_sessions[provider].get("id") and self.mode != "NONE":
                # A brand-new model session in the middle of a chat (e.g. a copied .blend): bring it up to speed.
                with self.lock:
                    cut = self.entries.index(turn) if turn in self.entries else len(self.entries)
                    recap = sessions.digest(self.entries[:cut])
            notes = self.notes if (provider == "CODEX" and self.cli_sessions[provider].get("id")) else ()
            # A resumed Codex session does not re-read our system prompt, so the notes are repeated.
            prompt = compose_prompt(text, turn.get("context", ""), recap, notes)

            def on_status(message):
                self.status = message
                self.touch()

            try:
                out = runner(settings, system, prompt, bridge.url, self.cli_sessions[provider],
                             self._on_text, on_message, self.should_stop, images, on_status)
            except SessionLost:
                self.cli_sessions[provider] = {"id": None}
                with self.lock:
                    cut = self.entries.index(self._turn_entry) if self._turn_entry in self.entries else len(self.entries)
                    recap = sessions.digest(self.entries[:cut])
                self.note("The earlier model session expired, so a fresh one was started with a short recap.", "warn")
                prompt = compose_prompt(text, turn.get("context", ""), recap)
                system = build_system_prompt(settings, set(by_name), self.notes)
                out = runner(settings, system, prompt, bridge.url, self.cli_sessions[provider],
                             self._on_text, on_message, self.should_stop, images, on_status)
            self.login[provider] = {"ok": True, "detail": ""}
            session = self.cli_sessions[provider]
            session["turns"] = int(session.get("turns", 0)) + 1
            if self.mode in ("FRESH", "NONE"):
                # A throwaway session: never resume it later (switching back to a Remember mode must start from
                # the transcript, not from a session that only holds this one message).
                self.cli_sessions[provider] = {"id": None}
            self.add_usage(out["usage"])
            if out.get("context"):
                self.context = dict(out["context"])
            self.set_limits(provider, out.get("limits"))
        except Stopped:
            self.note("Stopped.", "warn")
        except AuthError as ex:
            self.login[provider] = {"ok": False, "detail": "Login expired or missing"}
            self.note(str(ex), "auth", provider=provider)
        except ProviderError as ex:
            self.note(str(ex), "error")
        except Exception as ex:  # pylint: disable=broad-exception-caught
            import traceback
            traceback.print_exc()
            self.note("Unexpected error: {!r}".format(ex), "error")
        finally:
            if bridge is not None:
                bridge.configure([], None)
            self._finish_turn(settings)

    def _run_tool_calls(self, calls, by_name, settings):
        results = []
        stopped = False
        try:
            for call in calls:
                if self.should_stop():
                    stopped = True
                    break
                results.append(self._execute(call, by_name, settings))
        finally:
            # Always answer every tool call so the history stays valid.
            done = {r["id"] for r in results}
            for call in calls:
                if call["id"] not in done:
                    results.append({"id": call["id"], "name": call["name"], "text": "Cancelled by the user.",
                                    "image_b64": None, "is_error": True})
            with self.lock:
                self.entries.append({"role": "tool", "results": results})
            self.touch()
        if stopped:
            raise Stopped()

    def _execute(self, call, by_name, settings):
        name = call["name"]
        spec = by_name.get(name)
        args = call.get("args") or {}
        note = {"role": "note", "kind": "tool", "name": name, "state": "running", "args": args}
        with self.lock:
            self.entries.append(note)

        def finish(text, is_error=False, image=None, state=None):
            note["state"] = state or ("error" if is_error else "done")
            self.touch()
            return {"id": call["id"], "name": name, "text": text, "image_b64": image, "is_error": is_error}

        if spec is None:
            return finish("Tool {!r} is not available. Available: {:s}".format(name, ", ".join(by_name) or "none"), True)
        if call.get("bad_json"):
            return finish("The tool arguments were not valid JSON. Try again.", True)

        if not spec.read_only and settings.get("ask_before_run", True):
            self.status = "Approve?"
            note["state"] = "waiting"
            text = args.get("code") if isinstance(args.get("code"), str) else tools.dump_args(args)
            pending = {"id": call["id"], "name": name, "text": text, "event": threading.Event(), "approved": None}
            self.pending = pending
            self.touch()
            while not pending["event"].wait(0.2):
                if self.should_stop():
                    pending["approved"] = False
                    break
            self.pending = None
            if not pending["approved"]:
                return finish("The user declined to run this. Ask what they would like instead.", False, state="declined")

        self.status = "Running {:s}...".format(name)
        self.touch()
        result = tools.run_tool(spec, args, settings, mainthread.call)
        image = result.image_b64 if settings.get("send_images", True) else None
        text = result.text
        if result.image_b64 and image is None:
            text += "\n[image not sent: disabled in settings]"
        return finish(text, result.is_error, image)


STATE = ChatState()
_inprocess.NOTE_HOOK[0] = STATE.add_note
_inprocess.CHANGE_HOOK[0] = STATE.record_changes


def shutdown():
    """Stop the local MCP bridge (called when the add-on unregisters)."""
    STATE.stop()
    if STATE._bridge is not None:  # pylint: disable=protected-access
        STATE._bridge.stop()

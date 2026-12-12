# SPDX-License-Identifier: GPL-3.0-or-later
"""
Session storage (no bpy imports, so it can be unit-tested).

A *session* is one conversation tied to a .blend file: the visible transcript, the Claude/Codex CLI
session ids that carry the model's memory, project notes and usage totals. The .blend itself only
stores a random session id; the transcript lives in the user's config folder, so sharing a .blend
never leaks a chat.
"""

import json
import os
import re
import time
import uuid

__all__ = (
    "SessionStore", "new_id", "serialize_entries", "deserialize_entries", "digest", "split_old_turns",
    "SCHEMA_VERSION",
)

SCHEMA_VERSION = 1
_ID_RE = re.compile(r"^[0-9a-f]{8,32}$")
_MAX_CODE_CHARS = 20000
_MAX_TEXT_CHARS = 200000


def new_id():
    return uuid.uuid4().hex


def serialize_entries(entries):
    """Reduce live entries to JSON-safe display entries (no pixels, no raw provider payloads)."""
    out = []
    for e in entries:
        role = e.get("role")
        if role == "user":
            item = {"role": "user", "text": e.get("text", "")[:_MAX_TEXT_CHARS], "usage": dict(e.get("usage") or {})}
            if e.get("elapsed"):
                item["elapsed"] = e["elapsed"]
            if e.get("changes"):
                item["changes"] = e["changes"]
            if e.get("images"):
                item["images"] = [{"name": i.get("name", ""), "width": i.get("width", 0), "height": i.get("height", 0),
                                   "tokens": i.get("tokens", 0)} for i in e["images"]]
            out.append(item)
        elif role == "assistant":
            if (e.get("text") or "").strip():
                out.append({"role": "assistant", "text": e["text"][:_MAX_TEXT_CHARS]})
        elif role == "note":
            item = {"role": "note", "kind": e.get("kind", "info")}
            if e.get("kind") == "tool":
                item["name"] = e.get("name", "")
                item["state"] = e.get("state", "done") if e.get("state") not in ("running", "waiting") else "error"
                code = (e.get("args") or {}).get("code")
                if isinstance(code, str):
                    item["args"] = {"code": code[:_MAX_CODE_CHARS]}
            elif e.get("kind") == "gn":
                item.update(object=e.get("object", ""), group=e.get("group", ""))
            else:
                item["text"] = e.get("text", "")[:2000]
            out.append(item)
    return out


def deserialize_entries(items):
    """Rebuild live entries from stored ones. Stored images have no pixels, so they become labels only."""
    entries = []
    for item in items or []:
        role = item.get("role")
        if role == "user":
            entry = {"role": "user", "text": item.get("text", ""), "t0": 0.0, "usage": dict(item.get("usage") or {})}
            if item.get("elapsed"):
                entry["elapsed"] = item["elapsed"]
            if isinstance(item.get("changes"), dict):
                entry["changes"] = item["changes"]
            if item.get("images"):
                entry["images"] = [dict(i, path="", b64="", media_type="image/png", id="", restored=True)
                                   for i in item["images"]]
            entries.append(entry)
        elif role == "assistant":
            entries.append({"role": "assistant", "text": item.get("text", ""), "tool_calls": [], "raw": None})
        elif role == "note":
            entry = {"role": "note", "kind": item.get("kind", "info")}
            if entry["kind"] == "tool":
                entry.update(name=item.get("name", ""), state=item.get("state", "done"), args=dict(item.get("args") or {}))
            elif entry["kind"] == "gn":
                entry.update(object=item.get("object", ""), group=item.get("group", ""))
            else:
                entry["text"] = item.get("text", "")
            entries.append(entry)
    return entries


def digest(entries, max_turns=3, max_chars=3000, answer_chars=900):
    """
    Short plain-text recap of the last few exchanges (with what each one changed in the scene), used when a
    model session starts fresh: Fresh mode, an expired session, or a long chat being summarized.
    """
    from .scene_context import describe_changes

    turns, current = [], None
    for e in entries:
        if e.get("role") == "user":
            current = {"q": e.get("text", ""), "a": "", "changes": e.get("changes") or {}}
            turns.append(current)
        elif e.get("role") == "assistant" and current is not None and (e.get("text") or "").strip():
            current["a"] = e["text"]
    lines = []
    for t in turns[-max_turns:]:
        lines.append("User: " + " ".join(t["q"].split())[:600])
        if t["a"]:
            lines.append("Assistant: " + " ".join(t["a"].split())[:answer_chars])
        changed = describe_changes(t["changes"], limit=6)
        if changed:
            lines.append("(scene: " + changed + ")")
    text = "\n".join(lines)
    return text[-max_chars:]


def split_old_turns(entries, keep_turns):
    """``(archived, kept)``: everything before the last *keep_turns* user turns goes to the archive."""
    starts = [i for i, e in enumerate(entries) if e.get("role") == "user"]
    if keep_turns <= 0 or len(starts) <= keep_turns:
        return [], entries
    cut = starts[-keep_turns]
    return entries[:cut], entries[cut:]


class SessionStore:
    """JSON files in one folder, one per session id."""

    def __init__(self, base_dir):
        self.base_dir = base_dir

    def _path(self, sid):
        if not _ID_RE.match(sid or ""):
            raise ValueError("bad session id {!r}".format(sid))
        return os.path.join(self.base_dir, sid + ".json")

    def load(self, sid):
        try:
            with open(self._path(sid), "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or data.get("version", 0) > SCHEMA_VERSION:
            return None
        return data

    def save(self, sid, data):
        os.makedirs(self.base_dir, exist_ok=True)
        data = dict(data, version=SCHEMA_VERSION, id=sid, updated=time.time())
        data.setdefault("created", data["updated"])
        path = self._path(sid)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)  # Atomic: a crash mid-write never leaves a corrupt session.
        return path

    def append_archive(self, sid, items):
        """Append serialized entries that were trimmed from the live chat (one JSON object per line)."""
        if not items:
            return
        os.makedirs(self.base_dir, exist_ok=True)
        path = self._path(sid)[:-5] + ".archive.jsonl"
        with open(path, "a", encoding="utf-8") as fh:
            for item in items:
                fh.write(json.dumps(item) + "\n")

    def load_archive(self, sid):
        try:
            with open(self._path(sid)[:-5] + ".archive.jsonl", "r", encoding="utf-8") as fh:
                return [json.loads(line) for line in fh if line.strip()]
        except (OSError, ValueError):
            return []

    def delete_archive(self, sid):
        try:
            os.remove(self._path(sid)[:-5] + ".archive.jsonl")
        except (OSError, ValueError):
            pass

    def delete(self, sid):
        try:
            os.remove(self._path(sid))
        except (OSError, ValueError):
            pass

# SPDX-License-Identifier: GPL-3.0-or-later
"""
Live Codex model list. The ``codex`` CLI keeps its own catalog (``~/.codex/models_cache.json``) and can fetch a
fresh one with ``codex debug models``, so we read that instead of hard-coding model names. A fetched list is
also saved in the add-on's own cache file (``set_cache_dir``), because the CLI's file can lag behind.

Each model: ``{"id", "label", "description", "efforts": [...], "default_effort", "context_window", "images"}``.
"""

import json
import os
import subprocess
import time

__all__ = ("cached_models", "refresh", "latest", "find", "efforts_for", "clamp_effort", "set_cache_dir",
           "EFFORT_ORDER", "needs_refresh")

_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
EFFORT_ORDER = ("low", "medium", "high", "xhigh", "max", "ultra")
_memo = {"key": None, "models": [], "live": None, "fetched": 0.0}
_cache_dir = [None]
_REFRESH_AFTER = 6 * 3600  # seconds; older lists are refreshed in the background


def set_cache_dir(path):
    """Where the add-on keeps its copy of the last fetched catalog (the Blender config folder)."""
    _cache_dir[0] = path
    _load_own_cache()


def _codex_cache_path():
    home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    return os.path.join(home, "models_cache.json")


def _own_cache_path():
    return os.path.join(_cache_dir[0], "codex_models.json") if _cache_dir[0] else None


def _convert(payload):
    """Catalog JSON -> model dicts for user-visible models, best (lowest priority number) first."""
    rows = []
    for m in (payload or {}).get("models", []):
        slug = m.get("slug")
        if not slug or m.get("visibility", "list") != "list":
            continue
        efforts = [r.get("effort") if isinstance(r, dict) else r for r in m.get("supported_reasoning_levels") or []]
        efforts = [e for e in EFFORT_ORDER if e in efforts]
        rows.append((m.get("priority", 999), {
            "id": slug,
            "label": m.get("display_name") or slug,
            "description": m.get("description") or "",
            "efforts": efforts,
            "default_effort": m.get("default_reasoning_level") or "",
            "context_window": int(m.get("context_window") or 0),
            "images": "image" in (m.get("input_modalities") or ["image"]),
        }))
    rows.sort(key=lambda r: r[0])
    return [r[1] for r in rows]


def _load_own_cache():
    path = _own_cache_path()
    if not path:
        return
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("models"):
            _memo["live"] = data["models"]
            _memo["fetched"] = float(data.get("fetched", 0))
    except (OSError, ValueError, AttributeError):
        pass


def _save_own_cache(models):
    path = _own_cache_path()
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"fetched": _memo["fetched"], "models": models}, fh)
        os.replace(tmp, path)
    except OSError:
        pass


def cached_models():
    """
    Best known model list: the last fetched list if we have one, else Codex's own cache file. ``[]`` if neither
    is readable. Re-reads the CLI's file only when it changes.
    """
    if _memo["live"]:
        return list(_memo["live"])
    path = _codex_cache_path()
    try:
        stat = os.stat(path)
    except OSError:
        return list(_memo["models"])
    key = (stat.st_mtime_ns, stat.st_size)
    if key != _memo["key"]:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                _memo["models"] = _convert(json.load(fh))
        except (OSError, ValueError, AttributeError):
            pass  # Keep whatever we had; a half-written file is retried on the next call.
        _memo["key"] = key
    return list(_memo["models"])


def needs_refresh():
    return not _memo["live"] or time.time() - _memo["fetched"] > _REFRESH_AFTER


def refresh(exe):
    """Ask the CLI to fetch the current catalog (blocking, ~seconds). Returns the model list, or ``[]`` on failure."""
    try:
        out = subprocess.run([exe, "debug", "models"], capture_output=True, timeout=60, creationflags=_NO_WINDOW,
                             check=False, stdin=subprocess.DEVNULL)
        models = _convert(json.loads(out.stdout.decode("utf-8", errors="replace")))
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return []
    if models:
        _memo["live"] = models
        _memo["fetched"] = time.time()
        _save_own_cache(models)
    return models


def latest():
    """The newest recommended model (first in the catalog), or ``None`` when no list is available."""
    models = cached_models()
    return models[0] if models else None


def find(model_id):
    for m in cached_models():
        if m["id"] == model_id:
            return m
    return None


def efforts_for(model_id):
    """Reasoning levels the model accepts (``[]`` when unknown)."""
    m = latest() if model_id in ("latest", "", None) else find(model_id)
    return list(m["efforts"]) if m else []


def clamp_effort(effort, supported):
    """Highest supported level that is not above *effort* (or the lowest supported one). Unknown list -> as is."""
    if not supported or effort in supported:
        return effort
    if effort not in EFFORT_ORDER:
        return supported[0]
    rank = EFFORT_ORDER.index(effort)
    below = [e for e in supported if e in EFFORT_ORDER and EFFORT_ORDER.index(e) <= rank]
    return below[-1] if below else supported[0]

# SPDX-License-Identifier: GPL-3.0-or-later
"""
Subscription usage / rate-limit windows for the Claude and Codex CLIs (no bpy imports).

Shape returned everywhere: ``{"windows": [{"label", "used", "resets_at"}], "plan": str}`` where
``used`` is 0..1 and ``resets_at`` is a unix timestamp (or None).

- Claude: the CLI emits a ``rate_limit_event`` on every turn (free). A probe makes one tiny request.
- Codex: its session files record ``rate_limits`` on every ``token_count`` event (free to read).
"""

import glob
import json
import os
import subprocess

from .base import ProviderError

__all__ = (
    "claude_limits_from_event",
    "claude_probe",
    "codex_context_for_thread",
    "codex_limits_for_thread",
    "codex_limits_latest",
)

_LABELS = {"five_hour": "5-hour", "seven_day": "Weekly", "seven_day_opus": "Weekly (Opus)",
           "seven_day_sonnet": "Weekly (Sonnet)"}


def claude_limits_from_event(info):
    windows = []
    for key, win in (info.get("unifiedWindows") or {}).items():
        if not isinstance(win, dict) or "utilization" not in win:
            continue
        windows.append({
            "label": _LABELS.get(key, key.replace("_", " ")),
            "used": float(win["utilization"]),
            "resets_at": win.get("resetsAt"),
        })
    if not windows and "utilization" in info:  # older / simpler shape
        windows.append({"label": _LABELS.get(info.get("rateLimitType", ""), "Limit"),
                        "used": float(info["utilization"]), "resets_at": info.get("resetsAt")})
    order = {"5-hour": 0, "Weekly": 1}
    windows.sort(key=lambda w: order.get(w["label"], 9))
    return {"windows": windows, "plan": "", "status": info.get("status", "")}


def _window_label(minutes):
    if minutes == 300:
        return "5-hour"
    if minutes == 10080:
        return "Weekly"
    if minutes and minutes % 1440 == 0:
        return "{:d}-day".format(minutes // 1440)
    if minutes and minutes % 60 == 0:
        return "{:d}-hour".format(minutes // 60)
    return "Limit"


def _codex_from_rate_limits(rate_limits):
    windows = []
    for key in ("primary", "secondary"):
        win = (rate_limits or {}).get(key)
        if not isinstance(win, dict) or "used_percent" not in win:
            continue
        windows.append({
            "label": _window_label(win.get("window_minutes")),
            "used": float(win["used_percent"]) / 100.0,
            "resets_at": win.get("resets_at"),
        })
    return {"windows": windows, "plan": (rate_limits or {}).get("plan_type") or "", "status": ""}


def _codex_home():
    return os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")


def _last_rate_limits(path):
    last = None
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if "rate_limits" not in line:
                    continue
                try:
                    payload = json.loads(line).get("payload", {})
                except ValueError:
                    continue
                if payload.get("type") == "token_count" and payload.get("rate_limits"):
                    last = payload["rate_limits"]
    except OSError:
        return None
    return last


def codex_limits_for_thread(thread_id):
    if not thread_id:
        return None
    pattern = os.path.join(_codex_home(), "sessions", "**", "rollout-*-{:s}.jsonl".format(thread_id))
    files = glob.glob(pattern, recursive=True)
    if not files:
        return None
    limits = _last_rate_limits(max(files, key=os.path.getmtime))
    return _codex_from_rate_limits(limits) if limits else None


def codex_context_for_thread(thread_id):
    """``{"tokens", "window"}``: size of Codex's last request and its model's context window."""
    if not thread_id:
        return None
    pattern = os.path.join(_codex_home(), "sessions", "**", "rollout-*-{:s}.jsonl".format(thread_id))
    files = glob.glob(pattern, recursive=True)
    if not files:
        return None
    info = None
    try:
        with open(max(files, key=os.path.getmtime), "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"token_count"' not in line:
                    continue
                try:
                    payload = json.loads(line).get("payload", {})
                except ValueError:
                    continue
                if payload.get("type") == "token_count" and payload.get("info"):
                    info = payload["info"]
    except OSError:
        return None
    if not info:
        return None
    last = info.get("last_token_usage") or {}
    return {"tokens": int(last.get("input_tokens", 0) or 0), "window": int(info.get("model_context_window", 0) or 0)}


def codex_limits_latest():
    """Newest recorded limits across all sessions (free; may be a little stale)."""
    pattern = os.path.join(_codex_home(), "sessions", "**", "rollout-*.jsonl")
    files = sorted(glob.glob(pattern, recursive=True), key=os.path.getmtime, reverse=True)
    for path in files[:8]:
        limits = _last_rate_limits(path)
        if limits:
            return _codex_from_rate_limits(limits)
    return None


def claude_probe(exe):
    """Make one tiny Claude request to read the current limits. Costs a few hundred tokens."""
    workdir = os.path.join(os.path.expanduser("~"), ".blender_chat_probe")
    os.makedirs(workdir, exist_ok=True)
    cmd = [exe, "-p", "--output-format", "stream-json", "--verbose", "--tools", "", "--model", "claude-haiku-5-5",
           "--effort", "low", "--strict-mcp-config", "--disable-slash-commands", "--no-chrome",
           "--setting-sources", "project", "--no-session-persistence", "--system-prompt", "Reply with: ok"]
    try:
        proc = subprocess.run(cmd, input=b"ok", capture_output=True, cwd=workdir, timeout=90,
                              creationflags=0x08000000 if os.name == "nt" else 0)
    except (OSError, subprocess.TimeoutExpired) as ex:
        raise ProviderError("Could not query Claude usage: {!s}".format(ex)) from ex
    found = None
    for raw in proc.stdout.decode("utf-8", errors="replace").splitlines():
        if '"rate_limit_event"' not in raw:
            continue
        try:
            found = json.loads(raw).get("rate_limit_info")
        except ValueError:
            continue
    if not found:
        raise ProviderError("Claude did not report usage limits (is the CLI logged in?)")
    return claude_limits_from_event(found)

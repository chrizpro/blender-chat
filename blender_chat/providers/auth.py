# SPDX-License-Identifier: GPL-3.0-or-later
"""Login helpers for the ``claude`` and ``codex`` CLIs: detect auth failures, check status, start a login."""

import json
import os
import subprocess

from .base import ProviderError

__all__ = ("looks_like_auth_error", "check_status", "start_login", "login_command_text")

_MARKERS = (
    "not logged in", "please run /login", "run /login", "/login", "invalid authentication", "authentication_error",
    "authentication failed", "failed to authenticate", "invalid api key", "invalid x-api-key", "unauthorized",
    "401", "token expired", "token has expired", "refresh token", "log in again", "sign in again",
    "please log in", "please sign in", "codex login", "not authenticated", "missing bearer", "no credentials",
)

_LOGIN_ARGS = {"claude": ("auth", "login"), "codex": ("login",)}
_STATUS_ARGS = {"claude": ("auth", "status"), "codex": ("login", "status")}
_NEW_CONSOLE = 0x00000010 if os.name == "nt" else 0
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def looks_like_auth_error(text):
    low = (text or "").lower()
    return any(marker in low for marker in _MARKERS)


def login_command_text(name):
    return "{:s} {:s}".format(name, " ".join(_LOGIN_ARGS[name]))


def check_status(name, exe):
    """Return ``(logged_in, detail)`` using the CLI's own status command. Raises ProviderError if it cannot run."""
    try:
        out = subprocess.run([exe, *_STATUS_ARGS[name]], capture_output=True, timeout=20, creationflags=_NO_WINDOW,
                             check=False, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as ex:
        raise ProviderError("Could not check {:s} login: {!s}".format(name, ex)) from ex
    text = (out.stdout + b"\n" + out.stderr).decode("utf-8", errors="replace").strip()
    if name == "claude":
        try:
            data = json.loads(out.stdout.decode("utf-8", errors="replace"))
            logged = bool(data.get("loggedIn"))
            return logged, (data.get("email") or data.get("authMethod") or "") if logged else "Not logged in"
        except ValueError:
            pass
    logged = out.returncode == 0 and "not logged in" not in text.lower()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return logged, (lines[-1] if lines else ("Logged in" if logged else "Not logged in"))


def start_login(name, exe):
    """Open a console window running the CLI's interactive login (it opens the browser by itself)."""
    cmd = [exe, *_LOGIN_ARGS[name]]
    try:
        if os.name == "nt":
            _start_windows_terminal(cmd)
        else:
            _start_posix_terminal(cmd)
    except OSError as ex:
        raise ProviderError("Could not start login: {!s}. Run `{:s}` in a terminal instead.".format(
            ex, login_command_text(name))) from ex


def _start_windows_terminal(cmd):
    """Prefer Windows Terminal / PowerShell over the legacy console: Ctrl+V pastes the sign-in code there."""
    import shutil
    ps = shutil.which("pwsh") or shutil.which("powershell")
    inner = ["-NoExit", "-Command", "& " + " ".join("'{:s}'".format(c.replace("'", "''")) for c in cmd)]
    wt = shutil.which("wt")
    if wt and ps:
        subprocess.Popen([wt, ps, *inner])
    elif ps:
        subprocess.Popen([ps, *inner], creationflags=_NEW_CONSOLE)
    else:
        subprocess.Popen(cmd, creationflags=_NEW_CONSOLE)


def _start_posix_terminal(cmd):
    import shlex
    import shutil
    import sys
    line = " ".join(shlex.quote(c) for c in cmd)
    if sys.platform == "darwin":
        script = 'tell application "Terminal" to do script {:s}'.format(json.dumps(line))
        subprocess.Popen(["osascript", "-e", script])
        return
    for term in ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm"):
        if shutil.which(term):
            flag = "--" if term == "gnome-terminal" else "-e"
            subprocess.Popen([term, flag, "sh", "-c", line + "; echo; read -r -p 'Press Enter to close' _"])
            return
    raise OSError("no terminal emulator found")

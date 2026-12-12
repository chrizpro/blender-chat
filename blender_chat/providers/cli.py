# SPDX-License-Identifier: GPL-3.0-or-later
"""
CLI transport: drive the user's installed ``claude`` or ``codex`` CLI with their own login.

The CLI owns the agent loop. Blender tools reach it through the add-on's local MCP bridge
(``tools/bridge.py``), so approvals and main-thread execution stay inside Blender Chat.
Conversation continuity uses the CLI's own sessions (``--resume`` / ``exec resume``).
"""

import json
import os
import shutil
import subprocess
import tempfile
import threading
import uuid

from . import auth, usage as usage_mod
from .base import AuthError, ProviderError, SessionLost, Stopped

__all__ = ("run_claude", "run_codex", "find_cli", "codex_disable_flags")

_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_WORKDIR = os.path.join(tempfile.gettempdir(), "blender_chat_cli")

_FALLBACKS = {
    "claude": (
        os.path.join("~", ".local", "bin", "claude.exe"),
        os.path.join("~", ".local", "bin", "claude"),
        os.path.join("~", "AppData", "Roaming", "npm", "claude.cmd"),
        os.path.join("~", ".claude", "local", "claude"),
    ),
    "codex": (
        os.path.join("~", "AppData", "Local", "Programs", "OpenAI", "Codex", "bin", "codex.exe"),
        os.path.join("~", "AppData", "Roaming", "npm", "codex.cmd"),
        os.path.join("~", ".local", "bin", "codex"),
    ),
}


def find_cli(name, custom=""):
    if custom and os.path.exists(custom):
        return custom
    found = shutil.which(name)
    if found:
        return found
    for candidate in _FALLBACKS.get(name, ()):
        path = os.path.expanduser(candidate)
        if os.path.exists(path):
            return path
    raise ProviderError("Could not find the {:s} CLI. Install it, or set its path in Preferences > Add-ons > "
                        "Blender Chat.".format(name))


def _fail(name, message):
    """Build the right exception: a login problem gets AuthError so the UI can offer a Log in button."""
    if auth.looks_like_auth_error(message):
        print("Blender Chat: {:s} auth error: {!s}".format(name, message)[:800])  # full detail for the console
        label = {"codex": "Codex", "claude": "Claude"}.get(name, name)
        return AuthError("Your {:s} login has expired or is missing. Log in, and your message is sent again "
                         "(or press Retry).".format(label))
    return ProviderError("{:s}: {:s}".format(name, str(message)[:500]))


def _spawn(cmd, stdin_text, env=None):
    os.makedirs(_WORKDIR, exist_ok=True)
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=_WORKDIR, creationflags=_CREATE_NO_WINDOW, env=env,
        )
    except OSError as ex:
        raise ProviderError("Failed to start CLI: {!s}".format(ex)) from ex
    stderr_lines = []

    def drain():
        for raw in proc.stderr:
            stderr_lines.append(raw.decode("utf-8", errors="replace").rstrip())

    threading.Thread(target=drain, daemon=True).start()
    try:
        proc.stdin.write(stdin_text.encode("utf-8"))
        proc.stdin.close()
    except OSError:
        pass
    return proc, stderr_lines


def _watch_stop(proc, should_stop):
    done = threading.Event()

    def watch():
        while not done.wait(0.2):
            if should_stop():
                try:
                    proc.kill()
                except OSError:
                    pass
                return

    threading.Thread(target=watch, daemon=True).start()
    return done


def _events(proc):
    for raw in proc.stdout:
        line = raw.decode("utf-8", errors="replace").strip()
        if not line.startswith("{"):
            continue
        try:
            yield json.loads(line)
        except ValueError:
            continue


def _clean_stderr(lines):
    """Drop log noise from unrelated MCP servers; keep the last few meaningful lines."""
    keep = [ln for ln in lines if ln and " ERROR rmcp::" not in ln and " WARN " not in ln]
    return "\n".join(keep[-6:])[-600:]


# -----------------------------------------------------------------------------
# Claude

def run_claude(settings, system, prompt, bridge_url, session, on_delta, on_message, should_stop, images=(),
               on_status=None):
    """
    Run one user turn through ``claude -p``. Returns ``{"usage": {...}}``.

    *session* is a dict persisted by the caller: ``{"id": str|None}``.
    ``on_delta(text)`` receives streamed text; ``on_message(text)`` fires when an assistant
    message is complete (text may be empty when the message only contained tool calls).
    """
    del on_status  # Claude streams text, so it needs no extra status line.
    exe = find_cli("claude", settings.get("cli_path_claude", ""))
    os.makedirs(_WORKDIR, exist_ok=True)
    config_path = os.path.join(_WORKDIR, "mcp-{:s}.json".format(uuid.uuid4().hex[:8]))
    with open(config_path, "w", encoding="utf-8") as fh:
        json.dump({"mcpServers": {"blender": {"type": "http", "url": bridge_url}}}, fh)

    cmd = [
        exe, "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
        "--strict-mcp-config", "--mcp-config", config_path,
        "--tools", "", "--allowedTools", "mcp__blender",
        "--disable-slash-commands", "--no-chrome",
        "--setting-sources", "project",
        "--system-prompt", system,
        "--model", settings["model"],
    ]
    if settings.get("effort"):
        cmd += ["--effort", settings["effort"]]
    resumed = bool(session.get("id"))
    if resumed:
        cmd += ["--resume", session["id"]]
    else:
        session["id"] = str(uuid.uuid4())
        cmd += ["--session-id", session["id"]]

    stdin_text = prompt
    if images:
        # Images need structured input: one JSON user message with image blocks, then EOF.
        cmd += ["--input-format", "stream-json"]
        content = [{"type": "image", "source": {"type": "base64", "media_type": im.get("media_type", "image/png"),
                                                 "data": im["b64"]}} for im in images]
        content.append({"type": "text", "text": prompt})
        stdin_text = json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"

    env = None
    if settings.get("max_tokens"):  # Claude Code reads its output cap from the environment.
        env = dict(os.environ, CLAUDE_CODE_MAX_OUTPUT_TOKENS=str(int(settings["max_tokens"])))
    proc, stderr_lines = _spawn(cmd, stdin_text, env)
    done = _watch_stop(proc, should_stop)
    usage = {}
    context = None
    limits = None
    final = None
    try:
        for event in _events(proc):
            kind = event.get("type")
            if kind == "rate_limit_event":
                limits = usage_mod.claude_limits_from_event(event.get("rate_limit_info") or {}) or limits
            elif kind == "system" and event.get("subtype") == "init":
                session["id"] = event.get("session_id") or session["id"]
            elif kind == "stream_event":
                inner = event.get("event", {})
                delta = inner.get("delta", {}) if inner.get("type") == "content_block_delta" else {}
                if delta.get("type") == "text_delta":
                    on_delta(delta.get("text", ""))
            elif kind == "assistant":
                blocks = event.get("message", {}).get("content", [])
                on_message("".join(b.get("text", "") for b in blocks if b.get("type") == "text"))
            elif kind == "result":
                final = event
                u = event.get("usage") or {}
                usage = {
                    "input": u.get("input_tokens", 0),
                    "output": u.get("output_tokens", 0),
                    "cache_read": u.get("cache_read_input_tokens", 0),
                    "cache_write": u.get("cache_creation_input_tokens", 0),
                    "cost_usd": event.get("total_cost_usd") or 0,
                }
                steps = u.get("iterations") or []
                if steps:  # The last request's input is the conversation size right now.
                    last = steps[-1]
                    context = {"tokens": int(last.get("input_tokens", 0) + last.get("cache_read_input_tokens", 0)
                                             + last.get("cache_creation_input_tokens", 0)), "window": 1_000_000}
                session["id"] = event.get("session_id") or session["id"]
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    finally:
        done.set()
        try:
            os.remove(config_path)
        except OSError:
            pass

    if should_stop():
        raise Stopped()
    if resumed and (any("No conversation found" in ln for ln in stderr_lines)
                    or (final is not None and final.get("is_error") and not final.get("num_turns"))):
        raise SessionLost("The previous model session no longer exists.")
    if final is None:
        detail = _clean_stderr(stderr_lines)
        if auth.looks_like_auth_error(detail):
            raise _fail("claude", detail)
        raise ProviderError("claude CLI ended without a result (exit {!s}). {:s}".format(proc.returncode, detail))
    if final.get("is_error"):
        raise _fail("claude", final.get("result") or final.get("subtype") or "error")
    return {"usage": usage, "limits": limits, "context": context}


# -----------------------------------------------------------------------------
# Codex

# Codex features this add-on never uses. Each one costs startup time (apps/plugins connect over the network) and
# prompt tokens (tool definitions). Turning them off took a turn from ~43 s to ~17 s and ~19k to ~14k input tokens
# (Codex 0.175). Codex's own shell goes too: Blender tools arrive through our MCP bridge.
_UNUSED_FEATURES = (
    "apps", "plugins", "remote_plugin", "browser_use", "browser_use_external", "computer_use", "in_app_browser",
    "image_generation", "multi_agent", "goals", "hooks", "tool_suggest", "skill_mcp_dependency_install", "pets",
    "shell_tool", "shell_snapshot", "unified_exec", "sleep_tool", "unbounded_connection_retries",
)
_features_memo = {}  # (exe, mtime) -> ["--disable", name, ...]


def codex_disable_flags(exe):
    """``--disable`` flags for the unused features this Codex build knows (an unknown name is a hard error)."""
    try:
        key = (exe, os.path.getmtime(exe))
    except OSError:
        key = (exe, 0)
    if key in _features_memo:
        return list(_features_memo[key])
    flags = []
    try:
        out = subprocess.run([exe, "features", "list"], capture_output=True, timeout=30, creationflags=_CREATE_NO_WINDOW,
                             check=False, stdin=subprocess.DEVNULL)
        enabled = set()
        for line in out.stdout.decode("utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[-1] == "true" and "removed" not in parts:
                enabled.add(parts[0])
        for name in _UNUSED_FEATURES:
            if name in enabled:
                flags += ["--disable", name]
    except (OSError, subprocess.TimeoutExpired):
        flags = []
    _features_memo[key] = flags
    return list(flags)


def run_codex(settings, system, prompt, bridge_url, session, on_delta, on_message, should_stop, images=(),
              on_status=None):
    exe = find_cli("codex", settings.get("cli_path_codex", ""))
    cmd = [exe, "exec", "--json", "--skip-git-repo-check", "--sandbox", "read-only", "--ignore-user-config",
           *(codex_disable_flags(exe) if settings.get("codex_lean", True) else ()),
           "-c", 'mcp_servers.blender.url="{:s}"'.format(bridge_url),
           # Blender Chat shows its own Approve/Reject card, so Codex's approval gate is redundant here.
           "-c", 'mcp_servers.blender.default_tools_approval_mode="approve"']
    model = settings.get("model", "")
    if model and model not in ("default", "latest"):
        cmd += ["-m", model]
    effort = settings.get("effort")  # already clamped to the model's supported levels (prefs.effective_effort)
    if effort:
        cmd += ["-c", 'model_reasoning_effort="{:s}"'.format(effort)]
    resuming = bool(session.get("id"))
    image_args = []
    for im in images:
        image_args += ["-i", im["path"]]
    if image_args:
        image_args.append("--")  # -i takes a list of files; the separator keeps the "-" (stdin prompt) out of it
    if session.get("id"):
        cmd += ["resume", session["id"]] + image_args + ["-"]
        text = prompt
    else:
        cmd += image_args + ["-"]
        text = system + "\n\n" + prompt

    proc, stderr_lines = _spawn(cmd, text)
    done = _watch_stop(proc, should_stop)
    usage = {}
    error = None
    try:
        for event in _events(proc):
            kind = event.get("type")
            if kind == "thread.started":
                session["id"] = event.get("thread_id") or session.get("id")
            elif kind == "item.completed":
                item = event.get("item", {})
                if item.get("type") == "agent_message":
                    message = item.get("text", "")
                    on_delta(message)
                    on_message(message)
            elif kind == "turn.completed":
                u = event.get("usage") or {}
                cached = u.get("cached_input_tokens", 0)
                usage = {
                    # Codex reports cached tokens inside input_tokens; split them so "input" means uncached only.
                    "input": max(0, u.get("input_tokens", 0) - cached),
                    "output": u.get("output_tokens", 0),
                    "cache_read": cached,
                }
            elif kind in ("error", "turn.failed"):
                raw = event.get("message") or (event.get("error") or {}).get("message") or ""
                try:
                    inner = json.loads(raw)
                    raw = inner.get("error", {}).get("message", raw)
                except (ValueError, AttributeError):
                    pass
                if auth.looks_like_auth_error(raw):
                    # Logged out / expired: Codex would retry 5 times (~1 minute) before giving up. Fail now.
                    error = raw
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    break
                if kind == "error" and str(raw).startswith("Reconnecting") and on_status is not None:
                    on_status(str(raw).split("(")[0].strip())  # "Reconnecting... 2/5"
                    continue
                error = raw or error
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
    finally:
        done.set()

    if should_stop():
        raise Stopped()
    if resuming and (any("no rollout found" in ln for ln in stderr_lines) or (error and "rollout" in str(error))):
        raise SessionLost("The previous model session no longer exists.")
    if error:
        raise _fail("codex", error)
    if proc.returncode not in (0, None):
        detail = _clean_stderr(stderr_lines)
        if auth.looks_like_auth_error(detail):
            raise _fail("codex", detail)
        raise ProviderError("codex exited with code {:d}. {:s}".format(proc.returncode, detail))
    return {"usage": usage, "limits": usage_mod.codex_limits_for_thread(session.get("id")),
            "context": usage_mod.codex_context_for_thread(session.get("id"))}

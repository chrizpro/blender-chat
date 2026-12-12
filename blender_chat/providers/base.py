# SPDX-License-Identifier: GPL-3.0-or-later
"""Provider interface and HTTP helpers shared by the API backends (no bpy imports)."""

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

__all__ = ("ProviderError", "AuthError", "SessionLost", "AssistantTurn", "post_json", "iter_sse", "Stopped")

_RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}


class ProviderError(RuntimeError):
    pass


class AuthError(ProviderError):
    """The provider rejected our credentials (CLI not logged in, expired login, bad API key)."""


class SessionLost(ProviderError):
    """A stored CLI session no longer exists (expired or cleaned up), so it cannot be resumed."""


class Stopped(RuntimeError):
    """Raised when the user pressed Stop."""


@dataclass
class AssistantTurn:
    text: str = ""
    tool_calls: list = field(default_factory=list)  # [{"id", "name", "args"}]
    raw: object = None  # provider-native content, replayed verbatim to the same provider
    stop_reason: str = ""
    usage: dict = field(default_factory=dict)  # input / output / cache_read / cache_write


def _error_message(ex):
    try:
        body = json.loads(ex.read().decode("utf-8", errors="replace"))
        err = body.get("error", body)
        if isinstance(err, dict):
            return "{:s}: {:s}".format(str(err.get("type", ex.code)), str(err.get("message", err)))
        return str(err)
    except Exception:  # pylint: disable=broad-exception-caught
        return "HTTP {:d} {:s}".format(ex.code, ex.reason)


def open_request(url, headers, body, timeout, should_stop=None, retries=2):
    """POST JSON, retrying transient failures. Returns the open response object."""
    data = json.dumps(body).encode("utf-8")
    delay = 1.5
    for attempt in range(retries + 1):
        if should_stop and should_stop():
            raise Stopped()
        request = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            return urllib.request.urlopen(request, timeout=timeout)
        except urllib.error.HTTPError as ex:
            if ex.code in _RETRY_STATUS and attempt < retries:
                time.sleep(delay)
                delay *= 2
                continue
            raise ProviderError(_error_message(ex)) from ex
        except (urllib.error.URLError, OSError) as ex:
            if attempt < retries:
                time.sleep(delay)
                delay *= 2
                continue
            raise ProviderError("Network error: {!s}".format(ex)) from ex
    raise ProviderError("Request failed")


def post_json(url, headers, body, timeout=600.0, should_stop=None):
    with open_request(url, headers, body, timeout, should_stop) as response:
        return json.loads(response.read().decode("utf-8"))


def iter_sse(response, should_stop=None):
    """Yield ``(event, data_dict)`` from a server-sent-events response."""
    event = None
    for raw in response:
        if should_stop and should_stop():
            raise Stopped()
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        if not line:
            event = None
            continue
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            payload = line[5:].strip()
            if payload == "[DONE]":
                return
            try:
                yield event, json.loads(payload)
            except ValueError:
                continue

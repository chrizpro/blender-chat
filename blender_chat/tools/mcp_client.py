# SPDX-License-Identifier: GPL-3.0-or-later
"""
Minimal MCP client (Streamable HTTP, stdlib only).

Blender's bundled Python has no ``mcp`` SDK, so this speaks the small part of the protocol
we need: ``initialize``, ``tools/list`` and ``tools/call``.

The Blender Lab MCP server can be started over HTTP (``blender-mcp --transport http``),
which defaults to ``http://127.0.0.1:8000/`` and is stateless.
"""

import json
import urllib.error
import urllib.request

from .base import ToolResult, ToolSpec

__all__ = ("McpClient", "McpError", "guess_category")

_PROTOCOL_VERSION = "2025-03-26"

# Blender Lab tools that duplicate the local script runner or only apply to background mode.
HIDDEN_TOOLS = frozenset({
    "execute_blender_code",
    "execute_blender_code_for_cli",
})

_CATEGORY_BY_PREFIX = (
    ("get_blendfile_summary", "FILE"),
    ("get_screenshot", "VISION"),
    ("render_", "VISION"),
    ("jump_to", "NAV"),
    ("search_", "DOCS"),
    ("get_python_api_docs", "DOCS"),
    ("get_object", "SCENE"),
    ("execute", "RUN"),
)


class McpError(RuntimeError):
    pass


def guess_category(name):
    for prefix, category in _CATEGORY_BY_PREFIX:
        if name.startswith(prefix):
            return category
    return "OTHER"


def _parse_body(raw, content_type, request_id):
    """Return the JSON-RPC message matching *request_id* from a JSON or SSE body."""
    text = raw.decode("utf-8", errors="replace")
    if "text/event-stream" in (content_type or ""):
        found = None
        for line in text.splitlines():
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload:
                continue
            try:
                message = json.loads(payload)
            except ValueError:
                continue
            if isinstance(message, dict) and message.get("id") == request_id:
                found = message
        if found is None:
            raise McpError("No response for request {!r} in event stream".format(request_id))
        return found
    return json.loads(text)


class McpClient:
    def __init__(self, url, timeout=300.0):
        self.url = url
        self.timeout = timeout
        self._next_id = 1
        self._session_id = None
        self._initialized = False

    # -- transport ------------------------------------------------------------

    def _post(self, payload, expect_response=True):
        data = json.dumps(payload).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        request = urllib.request.Request(self.url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                sid = response.headers.get("Mcp-Session-Id")
                if sid:
                    self._session_id = sid
                raw = response.read()
                content_type = response.headers.get("Content-Type", "")
        except urllib.error.HTTPError as ex:
            raise McpError("MCP server returned HTTP {:d}: {:s}".format(ex.code, ex.reason)) from ex
        except (urllib.error.URLError, OSError) as ex:
            raise McpError(
                "Cannot reach MCP server at {:s} ({!s}). Start it with `blender-mcp --transport http`.".format(
                    self.url, ex)
            ) from ex
        if not expect_response or not raw.strip():
            return None
        return _parse_body(raw, content_type, payload.get("id"))

    def _rpc(self, method, params=None):
        request_id = self._next_id
        self._next_id += 1
        message = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        reply = self._post(message)
        if reply is None:
            raise McpError("Empty reply to {:s}".format(method))
        if "error" in reply:
            raise McpError("{:s}: {!s}".format(method, reply["error"].get("message", reply["error"])))
        return reply.get("result", {})

    def _ensure_initialized(self):
        if self._initialized:
            return
        self._rpc("initialize", {
            "protocolVersion": _PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "blender-chat", "version": "0.1.0"},
        })
        try:
            self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, expect_response=False)
        except McpError:
            pass  # Stateless servers don't need it.
        self._initialized = True

    # -- API ------------------------------------------------------------------

    def list_tools(self):
        self._ensure_initialized()
        specs = []
        cursor = None
        while True:
            result = self._rpc("tools/list", {"cursor": cursor} if cursor else {})
            for tool in result.get("tools", []):
                name = tool["name"]
                if name in HIDDEN_TOOLS or name.endswith("_for_cli"):
                    continue
                annotations = tool.get("annotations") or {}
                specs.append(ToolSpec(
                    name=name,
                    description=(tool.get("description") or "").strip(),
                    schema=tool.get("inputSchema") or {"type": "object", "properties": {}},
                    category=guess_category(name),
                    read_only=bool(annotations.get("readOnlyHint", False)),
                    source="mcp",
                ))
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return specs

    def call_tool(self, name, arguments):
        self._ensure_initialized()
        result = self._rpc("tools/call", {"name": name, "arguments": arguments or {}})
        texts = []
        image = None
        for item in result.get("content", []):
            kind = item.get("type")
            if kind == "text":
                texts.append(item.get("text", ""))
            elif kind == "image" and image is None:
                image = item.get("data")
        return ToolResult("\n".join(texts), image_b64=image, is_error=bool(result.get("isError")))

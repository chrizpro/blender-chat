# SPDX-License-Identifier: GPL-3.0-or-later
"""
Tiny local MCP server (Streamable HTTP, JSON responses) that exposes Blender Chat's enabled tools
to a CLI agent (``claude`` / ``codex``) running as a subprocess.

The CLI owns the agent loop; every tool call lands in ``handler(name, args)``, which runs the
normal approval + main-thread execution path of the add-on. Bound to 127.0.0.1 with a random
port and a secret path token, so other local processes cannot call it by accident.
"""

import http.server
import json
import secrets
import threading

from .base import ToolResult

__all__ = ("Bridge",)

_SERVER_NAME = "blender"


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def _send(self, status, payload=None):
        body = b"" if payload is None else json.dumps(payload).encode("utf-8")
        self.send_response(status)
        if payload is not None:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def do_GET(self):  # pylint: disable=invalid-name
        self._send(405)

    def do_DELETE(self):  # pylint: disable=invalid-name
        self._send(200)

    def do_POST(self):  # pylint: disable=invalid-name
        bridge = self.server.bridge
        if self.path.rstrip("/") != "/mcp/" + bridge.token:
            self._send(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            message = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._send(400)
            return
        if isinstance(message, list):  # batches
            replies = [r for r in (bridge.handle(m) for m in message) if r is not None]
            self._send(200, replies) if replies else self._send(202)
            return
        reply = bridge.handle(message)
        if reply is None:
            self._send(202)
        else:
            self._send(200, reply)


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass  # Clients routinely drop keep-alive connections; not worth a traceback.


class Bridge:
    def __init__(self):
        self.token = secrets.token_urlsafe(16)
        self._server = None
        self._thread = None
        self._specs = []
        self._handler = None  # callable(name, args) -> ToolResult
        self._lock = threading.Lock()

    # -- lifecycle ------------------------------------------------------------

    def start(self):
        if self._server is not None:
            return
        self._server = _Server(("127.0.0.1", 0), _Handler)
        self._server.bridge = self
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True, name="BlenderChatBridge")
        self._thread.start()

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    @property
    def url(self):
        return "http://127.0.0.1:{:d}/mcp/{:s}".format(self._server.server_address[1], self.token)

    def configure(self, specs, handler):
        """Set the tools to expose and the callable that executes them."""
        with self._lock:
            self._specs = list(specs)
            self._handler = handler

    # -- JSON-RPC -------------------------------------------------------------

    def handle(self, message):
        method = message.get("method")
        request_id = message.get("id")
        params = message.get("params") or {}
        if request_id is None:  # notification
            return None

        def ok(result):
            return {"jsonrpc": "2.0", "id": request_id, "result": result}

        def err(code, text):
            return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": text}}

        if method == "initialize":
            return ok({
                "protocolVersion": params.get("protocolVersion", "2025-03-26"),
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": _SERVER_NAME, "version": "0.1.0"},
            })
        if method == "ping":
            return ok({})
        if method == "tools/list":
            with self._lock:
                specs = list(self._specs)
            return ok({"tools": [
                {
                    "name": s.name,
                    "description": s.description,
                    "inputSchema": s.schema,
                    "annotations": {"readOnlyHint": bool(s.read_only)},
                }
                for s in specs
            ]})
        if method == "tools/call":
            with self._lock:
                handler = self._handler
            name = params.get("name", "")
            if handler is None:
                return err(-32000, "Blender Chat is not running a turn")
            try:
                result = handler(name, params.get("arguments") or {})
            except Exception as ex:  # pylint: disable=broad-exception-caught
                result = ToolResult("Tool failed: {!r}".format(ex), is_error=True)
            content = [{"type": "text", "text": result.text or "(empty)"}]
            if result.image_b64:
                content.append({"type": "image", "data": result.image_b64, "mimeType": "image/png"})
            return ok({"content": content, "isError": bool(result.is_error)})
        return err(-32601, "Method not found: {!s}".format(method))

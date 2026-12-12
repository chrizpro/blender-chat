"""Offline tests for the bpy-free parts of blender_chat using a stubbed bpy."""
import http.server
import json
import os
import sys
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --- stub bpy + load package without running its __init__ ---------------------
bpy = types.ModuleType("bpy")
bpy.app = types.SimpleNamespace(timers=types.SimpleNamespace(
    is_registered=lambda f: False, register=lambda *a, **k: None, unregister=lambda f: None))
sys.modules["bpy"] = bpy
pkg = types.ModuleType("blender_chat")
pkg.__path__ = [os.path.join(ROOT, "blender_chat")]
sys.modules["blender_chat"] = pkg

from blender_chat import chat_state, mainthread, providers, tools  # noqa: E402
from blender_chat.providers import anthropic_api, openai_api  # noqa: E402
from blender_chat.tools.base import ToolResult, ToolSpec  # noqa: E402
from blender_chat.tools.mcp_client import McpClient  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name, detail if not cond else "")
    if not cond:
        failures.append(name)


# --- 1. Anthropic SSE parsing against a local fake server ----------------------
SSE = "\n".join([
    'event: message_start', 'data: {"type":"message_start","message":{"usage":{"input_tokens":10,"cache_read_input_tokens":4}}}', '',
    'event: content_block_start', 'data: {"type":"content_block_start","index":0,"content_block":{"type":"thinking","thinking":""}}', '',
    'event: content_block_delta', 'data: {"type":"content_block_delta","index":0,"delta":{"type":"signature_delta","signature":"SIG"}}', '',
    'event: content_block_start', 'data: {"type":"content_block_start","index":1,"content_block":{"type":"text","text":""}}', '',
    'event: content_block_delta', 'data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"Hello "}}', '',
    'event: content_block_delta', 'data: {"type":"content_block_delta","index":1,"delta":{"type":"text_delta","text":"world"}}', '',
    'event: content_block_start', 'data: {"type":"content_block_start","index":2,"content_block":{"type":"tool_use","id":"tu_1","name":"get_objects_summary","input":{}}}', '',
    'event: content_block_delta', 'data: {"type":"content_block_delta","index":2,"delta":{"type":"input_json_delta","partial_json":"{\\"a\\":"}}', '',
    'event: content_block_delta', 'data: {"type":"content_block_delta","index":2,"delta":{"type":"input_json_delta","partial_json":"1}"}}', '',
    'event: message_delta', 'data: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":7}}', '',
    'event: message_stop', 'data: {"type":"message_stop"}', '', ''])

seen_requests = []


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        seen_requests.append((self.path, dict(self.headers), body))
        if self.path == "/v1/messages":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(SSE.encode())
        elif self.path == "/mcp":
            method = body.get("method")
            if method == "initialize":
                out = {"jsonrpc": "2.0", "id": body["id"], "result": {"protocolVersion": "2025-03-26"}}
            elif method == "tools/list":
                out = {"jsonrpc": "2.0", "id": body["id"], "result": {"tools": [
                    {"name": "search_api_docs", "description": "d", "inputSchema": {"type": "object", "properties": {}},
                     "annotations": {"readOnlyHint": True}},
                    {"name": "execute_blender_code", "description": "x", "inputSchema": {"type": "object"}},
                    {"name": "get_objects_summary", "description": "dup", "inputSchema": {"type": "object"}}]}}
            elif method == "tools/call":
                out = {"jsonrpc": "2.0", "id": body["id"], "result": {"content": [
                    {"type": "text", "text": "doc result"}, {"type": "image", "data": "QUJD", "mimeType": "image/png"}]}}
            else:
                self.send_response(202)
                self.end_headers()
                return
            payload = "event: message\ndata: " + json.dumps(out) + "\n\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(payload.encode())
        else:
            self.send_response(404)
            self.end_headers()


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
port = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()

anthropic_api._URL = "http://127.0.0.1:{:d}/v1/messages".format(port)
streamed = []
turn = anthropic_api.complete(
    {"anthropic_key": "k", "model": "claude-sonnet-5-5", "max_tokens": 1000, "effort": "medium"},
    "sys", [{"role": "user", "text": "hi"}],
    [{"name": "get_objects_summary", "description": "d", "schema": {"type": "object"}}],
    streamed.append, lambda: False)
check("anthropic text", turn.text == "Hello world", turn.text)
check("anthropic streamed deltas", streamed == ["Hello ", "world"], streamed)
check("anthropic tool call parsed", turn.tool_calls == [{"id": "tu_1", "name": "get_objects_summary", "args": {"a": 1}}], turn.tool_calls)
check("anthropic usage", turn.usage == {"input": 10, "cache_read": 4, "cache_write": 0, "output": 7}, turn.usage)
check("anthropic raw keeps thinking sig", turn.raw["content"][0] == {"type": "thinking", "thinking": "", "signature": "SIG"}, turn.raw)
req = seen_requests[0][2]
check("request has adaptive thinking + effort", req["thinking"] == {"type": "adaptive"} and req["output_config"] == {"effort": "medium"}, req)
check("request has no sampling/budget", "temperature" not in req and "budget_tokens" not in json.dumps(req))
check("request tools schema", req["tools"][0]["input_schema"] == {"type": "object"})

# replay: tool result message builds valid pairing
hist = [{"role": "user", "text": "hi"},
        {"role": "assistant", "text": turn.text, "tool_calls": turn.tool_calls, "raw": turn.raw},
        {"role": "tool", "results": [{"id": "tu_1", "name": "x", "text": "ok", "image_b64": "AAA", "is_error": False}]}]
msgs = anthropic_api.build_messages(hist)
check("replay roles", [m["role"] for m in msgs] == ["user", "assistant", "user"])
check("replay includes image on last tool msg", any(c.get("type") == "image" for c in msgs[2]["content"][0]["content"]))
hist2 = hist + [{"role": "assistant", "text": "done", "tool_calls": [], "raw": None}, {"role": "user", "text": "more"}]
msgs2 = anthropic_api.build_messages(hist2)
check("old image dropped", not any(c.get("type") == "image" for c in msgs2[2]["content"][0]["content"]))

# --- 2. MCP client ---------------------------------------------------------------
client = McpClient("http://127.0.0.1:{:d}/mcp".format(port))
tools_found = client.list_tools()
names = [t.name for t in tools_found]
check("mcp hides execute tools", names == ["search_api_docs", "get_objects_summary"], names)
check("mcp readOnly + category", tools_found[0].read_only and tools_found[0].category == "DOCS")
res = client.call_tool("search_api_docs", {"q": 1})
check("mcp call result", res.text == "doc result" and res.image_b64 == "QUJD", res)
status = tools.refresh_mcp("http://127.0.0.1:{:d}/mcp".format(port))
check("registry drops mcp duplicate of local tool", [t.name for t in tools.all_tools()].count("get_objects_summary") == 1, status)
check("unreachable mcp reports", "not reachable" in tools.refresh_mcp("http://127.0.0.1:1/"), tools.mcp_status())

# --- 3. Agent loop with scripted provider + fake main thread -----------------------
mainthread._running = True


def fake_call(fn, *args, timeout=0):
    return fn(*args)


chat_state.mainthread.call = fake_call
ran = []


def fake_tool(args, *a):
    ran.append(args)
    return ToolResult("ran ok")


specs = [ToolSpec(name="execute_script", description="d", schema={"type": "object"}, category="RUN",
                  read_only=False, run=fake_tool),
         ToolSpec(name="get_objects_summary", description="d", schema={"type": "object"}, category="SCENE",
                  read_only=True, run=fake_tool)]
script = [
    providers.AssistantTurn(text="", tool_calls=[{"id": "c1", "name": "get_objects_summary", "args": {}},
                                                 {"id": "c2", "name": "execute_script", "args": {"code": "x=1"}}],
                            raw=None, usage={"input": 5, "output": 2}),
    providers.AssistantTurn(text="All done", tool_calls=[], raw=None, usage={"input": 6, "output": 3}),
]
calls_seen = []


def fake_completer(settings, system, history, tools_, on_text, should_stop):
    calls_seen.append(list(history))
    t = script[len(calls_seen) - 1]
    on_text(t.text)
    return t


providers.get_completer = lambda p, t: fake_completer
S = chat_state.ChatState()
settings = {"provider": "CLAUDE", "transport": "API", "ask_before_run": True, "max_steps": 5, "history_turns": 20,
            "max_tool_chars": 1000, "send_images": True, "blender_version": "5.2"}
S.send("make a cube", settings, specs)
deadline = time.time() + 5
while time.time() < deadline and S.pending is None:
    time.sleep(0.05)
check("approval requested for write tool", S.pending is not None and S.pending["name"] == "execute_script")
S.resolve_pending(True)
while time.time() < deadline and S.busy:
    time.sleep(0.05)
check("loop finished", not S.busy)
roles = [e["role"] for e in S.entries]
check("entries sequence", roles == ["user", "assistant", "note", "note", "tool", "assistant"], roles)
check("both tools ran", len(ran) == 2)
check("second request has paired tool results", calls_seen[1][-1]["role"] == "tool" and len(calls_seen[1][-1]["results"]) == 2)
check("usage summed", S.usage["input"] == 11 and S.usage["output"] == 5, S.usage)

# reject path
script[:] = [
    providers.AssistantTurn(text="", tool_calls=[{"id": "c9", "name": "execute_script", "args": {"code": "y=2"}}], raw=None),
    providers.AssistantTurn(text="Ok, skipped", tool_calls=[], raw=None),
]
calls_seen.clear()
ran.clear()
S.send("again", settings, specs)
deadline = time.time() + 5
while time.time() < deadline and S.pending is None:
    time.sleep(0.05)
S.resolve_pending(False)
while time.time() < deadline and S.busy:
    time.sleep(0.05)
check("rejected script did not run", ran == [])
check("model told it was declined", "declined" in calls_seen[1][-1]["results"][0]["text"])

# stop path: provider raises Stopped mid-turn
def stopping(settings, system, history, tools_, on_text, should_stop):
    raise providers.Stopped()


providers.get_completer = lambda p, t: stopping
S.send("third", settings, specs)
while time.time() < deadline and S.busy:
    time.sleep(0.05)
check("stop recorded", S.entries[-1]["role"] == "note" and S.entries[-1]["text"] == "Stopped.")

# history trimming keeps tool pairing
entries = [{"role": "user", "text": "1"}, {"role": "assistant", "text": "a", "tool_calls": [{"id": "x"}]},
           {"role": "tool", "results": []}, {"role": "user", "text": "2"}, {"role": "assistant", "text": "b"}]
check("trim by turns", chat_state.trim_history(entries, 1)[0]["text"] == "2")


# --- 3b. Image attachments in provider messages ----------------------------------------
img = {"name": "ref.png", "media_type": "image/png", "b64": "QUJD", "path": "x.png", "width": 10, "height": 10}
hist_img = [{"role": "user", "text": "what is this?", "images": [img]},
            {"role": "assistant", "text": "a thing", "tool_calls": [], "raw": None},
            {"role": "user", "text": "and now?"}]
msgs_img = anthropic_api.build_messages(hist_img)
check("anthropic: old image replaced by placeholder",
      all(c["type"] == "text" for c in msgs_img[0]["content"]) and "not resent" in msgs_img[0]["content"][0]["text"])
msgs_cur = anthropic_api.build_messages(hist_img[:1])
check("anthropic: current-turn image sent before text",
      [c["type"] for c in msgs_cur[0]["content"]] == ["image", "text"]
      and msgs_cur[0]["content"][0]["source"]["data"] == "QUJD")
items_cur = openai_api.build_input(hist_img[:1])
check("openai: current-turn image is input_image",
      [c["type"] for c in items_cur[0]["content"]] == ["input_image", "input_text"]
      and items_cur[0]["content"][0]["image_url"].startswith("data:image/png;base64,"))
items_old = openai_api.build_input(hist_img)
check("openai: old image replaced by placeholder", all(c["type"] == "input_text" for c in items_old[0]["content"]))

# --- 4. Local MCP bridge used by the CLI transport ---------------------------------
import urllib.request
from blender_chat.tools.bridge import Bridge

bridge_calls = []
bridge = Bridge()
bridge.start()
bridge.configure([ToolSpec(name="execute_script", description="d", schema={"type": "object"}, read_only=False)],
                 lambda name, args: (bridge_calls.append((name, args)) or ToolResult("done", image_b64="QUJD")))


def rpc(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        body = r.read()
        return r.status, (json.loads(body) if body else None)


status, init = rpc(bridge.url, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
check("bridge initialize", status == 200 and init["result"]["serverInfo"]["name"] == "blender")
status, _ = rpc(bridge.url, {"jsonrpc": "2.0", "method": "notifications/initialized"})
check("bridge notification -> 202", status == 202)
_, listing = rpc(bridge.url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
check("bridge lists tools", [t["name"] for t in listing["result"]["tools"]] == ["execute_script"])
_, called = rpc(bridge.url, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                              "params": {"name": "execute_script", "arguments": {"code": "x"}}})
check("bridge call routes to handler", bridge_calls == [("execute_script", {"code": "x"})])
check("bridge returns text + image", [c["type"] for c in called["result"]["content"]] == ["text", "image"])
try:
    rpc(bridge.url.rsplit("/", 1)[0] + "/wrong", {"jsonrpc": "2.0", "id": 4, "method": "tools/list"})
    check("bridge rejects wrong token", False)
except urllib.error.HTTPError as ex:
    check("bridge rejects wrong token", ex.code == 404)
bridge.stop()

# --- 5. Sessions: storage, snapshot/restore, modes, recovery, notes, paging -------------
import tempfile
from blender_chat import sessions
from blender_chat.providers import cli as cli_mod
from blender_chat.providers.base import SessionLost

with tempfile.TemporaryDirectory() as tmpd:
    store = sessions.SessionStore(tmpd)
    sid = sessions.new_id()
    live = [
        {"role": "user", "text": "make a cube", "t0": 1.0, "usage": {"input": 5, "output": 2},
         "elapsed": 3.5, "images": [{"name": "ref.png", "width": 10, "height": 8, "tokens": 1, "b64": "XXXX", "path": "p"}]},
        {"role": "assistant", "text": "done", "tool_calls": [{"id": "1"}], "raw": {"big": "payload"}},
        {"role": "note", "kind": "tool", "name": "execute_script", "state": "running", "args": {"code": "x = 1"}},
        {"role": "tool", "results": []},
        {"role": "note", "kind": "error", "text": "boom"},
    ]
    data = {"entries": sessions.serialize_entries(live), "cli_sessions": {"CLAUDE": {"id": "abc"}}, "notes": ["use meters"]}
    check("serialize drops tool role and raw payloads", [e["role"] for e in data["entries"]] == ["user", "assistant", "note", "note"])
    check("serialize drops image pixels", "b64" not in json.dumps(data) and "payload" not in json.dumps(data))
    check("unfinished tool note stored as error", data["entries"][2]["state"] == "error")
    store.save(sid, dict(data, file="C:/x/a.blend"))
    loaded = store.load(sid)
    check("store round trip", loaded["notes"] == ["use meters"] and loaded["file"] == "C:/x/a.blend" and loaded["version"] == 1)
    check("store rejects bad ids", store.load("../etc") is None)
    back = sessions.deserialize_entries(loaded["entries"])
    check("deserialize rebuilds entries", back[0]["images"][0]["name"] == "ref.png" and back[1]["role"] == "assistant")
    check("digest recaps last turns", "make a cube" in sessions.digest(back) and "done" in sessions.digest(back))
    store.delete(sid)
    check("store delete", store.load(sid) is None)

S2 = chat_state.ChatState()
S2.entries = sessions.deserialize_entries(data["entries"])
S2.notes = ["use meters"]
snap = S2.snapshot()
S3 = chat_state.ChatState()
S3.restore(snap)
check("snapshot/restore keeps transcript and notes", len(S3.entries) == 4 and S3.notes == ["use meters"])
check("notes dedupe + cap", S3.add_note("use meters") == "Already noted." and S3.add_note("x" * 500).startswith("Noted: x"))
check("notes are trimmed to 200 chars", len(S3.notes[-1]) == 200)
S3.remove_note(0)
check("remove note", S3.notes[0].startswith("xxx"))
sys_prompt = chat_state.build_system_prompt({"blender_version": "5.2"}, {"execute_script", "remember"}, ["use meters"])
check("system prompt has notes, remember and long-output rules",
      "use meters" in sys_prompt and "`remember`" in sys_prompt and "Text datablock" in sys_prompt)

# FRESH mode forgets: API history keeps only the latest turn; CLI session ids are reset on send
S4 = chat_state.ChatState()
S4.entries = [{"role": "user", "text": "1"}, {"role": "assistant", "text": "a"}, {"role": "user", "text": "2"}]
check("fresh API history = 1 turn", len(S4._api_history({"session_mode": "FRESH"})) == 1)
check("remember API history keeps all", len(S4._api_history({"session_mode": "REMEMBER", "history_turns": 20})) == 3)

# Expired CLI session: retry once with a recap and a fresh session
calls_cli = []


def fake_runner(settings, system, prompt, bridge_url, session, on_delta, on_message, should_stop, images=(),
                on_status=None):
    calls_cli.append((session.get("id"), prompt))
    if session.get("id") == "old-session":
        raise SessionLost("gone")
    session["id"] = "new-session"
    on_message("fine")
    return {"usage": {"input": 1, "output": 1}, "limits": None, "context": {"tokens": 1234, "window": 1000000}}


cli_mod.run_claude = fake_runner
S5 = chat_state.ChatState()
S5.cli_sessions["CLAUDE"] = {"id": "old-session"}
S5.entries = [{"role": "user", "text": "make it red", "t0": 0, "usage": {}}, {"role": "assistant", "text": "ok red"}]
turns_done = []
S5.on_turn_end = lambda: turns_done.append(1)
S5.send("now bigger", {"provider": "CLAUDE", "transport": "CLI", "session_mode": "REMEMBER", "ask_before_run": True,
                       "max_steps": 3, "history_turns": 20, "max_tool_chars": 1000}, [])
dl = time.time() + 10
while time.time() < dl and S5.busy:
    time.sleep(0.05)
check("session recovery retried once", len(calls_cli) == 2 and calls_cli[1][0] is None)
check("recovery prompt includes a recap", "make it red" in calls_cli[1][1] and "now bigger" in calls_cli[1][1])
check("new session id stored", S5.cli_sessions["CLAUDE"]["id"] == "new-session")
check("context size recorded", S5.context == {"tokens": 1234, "window": 1000000})
check("turn-end callback fired and turn timed", turns_done == [1] and "elapsed" in S5.entries[2])
if S5._bridge is not None:
    S5._bridge.stop()

# Long-reply paging state
S6 = chat_state.ChatState()
S6.reveal("text:0", "MORE", 30)
check("reveal MORE pages", S6.revealed["text:0"] == 60)
S6.reveal("text:0", "ALL", 30)
check("reveal ALL", S6.revealed["text:0"] >= 10 ** 6)
S6.reveal("text:0", "LESS", 30)
check("reveal LESS collapses", "text:0" not in S6.revealed)

# Geometry Nodes: a "Show nodes" note is added after a turn, and survives save/restore
S7 = chat_state.ChatState()
chat_state.mainthread.call = lambda fn, *a, **k: [{"object": "Ring", "group": "Diamond Ring"}]
S7._reveal_gn()
check("gn reveal adds a note", S7.entries[-1] == {"role": "note", "kind": "gn", "object": "Ring", "group": "Diamond Ring"})
kept = sessions.deserialize_entries(sessions.serialize_entries(S7.entries))
check("gn note survives serialize/deserialize", kept[-1].get("kind") == "gn" and kept[-1]["object"] == "Ring")
chat_state.mainthread.call = lambda fn, *a, **k: (_ for _ in ()).throw(RuntimeError("pump not running"))
S7._reveal_gn()
check("gn reveal is silent when Blender is unavailable", len(S7.entries) == 1)
nodes_prompt = chat_state.build_system_prompt({"build_mode": "NODES", "blender_version": "5.2"}, {"execute_script"})
check("nodes mode prompt covers simple shapes and Show Nodes",
      "even simple ones like a ring" in nodes_prompt and "Show Nodes" in nodes_prompt)

# --- 6. Documentation tools --------------------------------------------------------------
from blender_chat import docs as docs_mod
from blender_chat.tools.doc_tools import doc_tools

with tempfile.TemporaryDirectory() as dd:
    def put(rel, body):
        full = os.path.join(dd, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        open(full, "w", encoding="utf-8").write(body)

    put("manual/render/cameras.rst", "Cameras\n*******\n\nThe :doc:`Camera object <camera>` defines the view.\n\n"
        ".. note::\n\n   Add one with :menuselection:`Add --> Camera` or :kbd:`Shift-A`.\n\n" + "Details line. " * 400)
    put("manual/editors/3dview/camera_view.rst", "Camera View\n***********\n\n:Menu: :menuselection:`View --> Cameras`\n\nSee the camera.\n")
    put("manual/grease_pencil/modifiers/array.rst", "Array Modifier\n==============\n\nGrease pencil copies.\n")
    put("manual/modeling/modifiers/array.rst", "Array Modifier\n==============\n\nMakes copies of an object.\n")
    put("api/bpy.types.Object.rst", "Object(ID)\n=========\n\n.. class:: Object\n\n   modifiers.new(name, type)\n")

    check("docs dir found via explicit path", docs_mod.find_docs_dir(dd) == dd)
    missing = docs_mod.find_docs_dir(os.path.join(dd, "nope"))
    check("missing docs folder is never returned (empty, or the auto-detected installed copy)",
          missing != os.path.join(dd, "nope") and (missing == "" or os.path.isdir(os.path.join(missing, "manual"))), missing)
    cleaned = docs_mod.clean_rst("Title\n*****\n\n.. note::\n\n   Use :menuselection:`Add --> Camera` or :kbd:`Shift-A` ``now``.\n")
    check("clean_rst keeps menu path and shortcut, drops markup",
          "Add --> Camera" in cleaned and "Shift-A" in cleaned and ":kbd:" not in cleaned and "**" not in cleaned and ".. note" not in cleaned,
          cleaned)

    settings = {"docs_path": dd, "max_tool_chars": 8000}
    tool = {t.name: t for t in doc_tools()}
    res = tools.run_tool(tool["search_manual"], {"query": "how do I add a camera"}, settings, None)
    check("search_manual finds Cameras first (stemming + title boost)", not res.is_error and res.text.splitlines()[0].startswith("1. Cameras"), res.text[:120])
    check("search result shows URL and menu path snippet", "docs.blender.org/manual/en/latest/render/cameras.html" in res.text and "Add --> Camera" in res.text)
    res = tools.run_tool(tool["search_manual"], {"query": "array modifier"}, settings, None)
    check("niche sections rank below general ones", "modeling/modifiers/array" in res.text.split("2.")[0], res.text[:200])
    res = tools.run_tool(tool["read_doc_page"], {"path": "render/cameras"}, settings, None)
    check("read_doc_page returns a chunk with a continuation hint", "[more: call read_doc_page again with offset=4000]" in res.text)
    res2 = tools.run_tool(tool["read_doc_page"], {"path": "render/cameras", "offset": 4000}, settings, None)
    check("read_doc_page offset continues to the end of the page",
          not res2.is_error and "[more:" not in res2.text and "Details line." in res2.text, res2.text[-80:])
    res = tools.run_tool(tool["read_doc_page"], {"path": "render/missing"}, settings, None)
    check("read_doc_page unknown page is an error", res.is_error)
    res = tools.run_tool(tool["search_api_docs"], {"query": "modifiers new"}, settings, None)
    check("search_api_docs reads the api tree", not res.is_error and "bpy.types.Object" in res.text, res.text[:120])
    res = tools.run_tool(tool["search_manual"], {"query": "camera"}, {"docs_path": os.path.join(dd, "nope"), "max_tool_chars": 8000}, None)
    check("missing docs folder gives a clear error or finds the installed copy", res.is_error or "page:" in res.text)

check("search_manual is a worker tool in the DOCS category",
      tool["search_manual"].source == "worker" and tool["search_manual"].category == "DOCS" and tool["search_manual"].read_only)
check("standard preset enables manual search but not API docs",
      tools.preset_enabled("STANDARD", tool["search_manual"]) and not tools.preset_enabled("STANDARD", tool["search_api_docs"]))
how_to = chat_state.build_system_prompt({"blender_version": "5.2"}, {"search_manual"})
check("how-to rule only when manual search is enabled",
      "menu path and keyboard shortcut" in how_to and "menu path" not in chat_state.build_system_prompt({"blender_version": "5.2"}, set()))
check("registry offers the docs tools", {"search_manual", "read_doc_page", "search_api_docs"} <= {t.name for t in tools.all_tools()})

# The remember tool goes through the hook
from blender_chat.tools import inprocess as _ip
_ip.NOTE_HOOK[0] = S6.add_note
res_note = [t for t in _ip.local_tools() if t.name == "remember"][0].run({"note": "keep names short"})
check("remember tool saves a note", "Noted" in res_note.text and "keep names short" in S6.notes)

# --- 7. Scene context: change tracking, brief, references ----------------------------------
from blender_chat import scene_context as sc

before = {"objects": {1: {"name": "Light", "type": "LIGHT", "loc": (0, 0, 5), "materials": ()},
                      2: {"name": "Old", "type": "MESH", "loc": (0, 0, 0), "materials": ("Mat",)}},
          "materials": {10: {"name": "Mat", "color": (0.8, 0.8, 0.8, 1.0)}}}
after = {"objects": {1: {"name": "Light", "type": "LIGHT", "loc": (1, 0, 5), "materials": ()},
                     2: {"name": "Renamed", "type": "MESH", "loc": (0, 0, 0), "materials": ("Mat",)},
                     3: {"name": "Cube", "type": "MESH", "loc": (0, 0, 0), "materials": ()}},
         "materials": {10: {"name": "Mat", "color": (1.0, 0.0, 0.0, 1.0)}}}
d = sc.diff(before, after)
check("diff finds created object", d.get("created") == ["Cube (mesh)"], d)
check("diff finds moved object", d["modified"].get("Light") == ["location"], d)
check("diff follows renames by pointer", d.get("renamed") == ["Old -> Renamed"] and "deleted" not in d, d)
check("material color change counts for objects using it", "material" in d["modified"].get("Renamed", []), d)
check("no change -> empty record", sc.diff(before, before) == {})
merged = sc.merge_changes({"created": ["Cube (mesh)"]}, {"modified": {"Cube": ["material"]}})
check("merge keeps both", merged == {"created": ["Cube (mesh)"], "modified": {"Cube": ["material"]}}, merged)
check("describe changes", sc.describe_changes(merged) == "created Cube (mesh); modified Cube (material)",
      sc.describe_changes(merged))
b = sc.brief({"active": "Cube", "selected": ["Cube"], "mode": "OBJECT"}, [(1, {"created": ["Cube (mesh)"]})], False, 3)
check("brief names active, selection and recent changes",
      "active object: Cube" in b and "message 1: created Cube (mesh)" in b and "most recently" in b, b)
b2 = sc.brief({"active": "Sphere", "selected": ["Sphere"], "mode": "OBJECT"}, [(1, {"created": ["Cube (mesh)"]})], True)
check("brief prefers selection after the user changed it", "changed the selection" in b2)

# "Add a cube" then "make it red": the second message carries the cube in its context (FRESH mode, CLI)
prompts = []
during_run = []


def recorder(settings, system, prompt, bridge_url, session, on_delta, on_message, should_stop, images=(),
             on_status=None):
    prompts.append((session.get("id"), prompt))
    while during_run:
        during_run.pop(0)()  # e.g. execute_script reporting scene changes mid-turn
    session["id"] = "s{:d}".format(len(prompts))
    on_message("Done.")
    return {"usage": {"input": 1, "output": 1}, "limits": None, "context": {"tokens": 100, "window": 1000}}


cli_mod.run_codex = recorder
chat_state.mainthread.call = lambda fn, *a, **k: fn(*a)
S8 = chat_state.ChatState()
cli_settings = {"provider": "CODEX", "transport": "CLI", "session_mode": "FRESH", "ask_before_run": False,
                "max_steps": 3, "history_turns": 20, "max_tool_chars": 1000, "scene_context": True}


def wait(state):
    dl2 = time.time() + 10
    while time.time() < dl2 and state.busy:
        time.sleep(0.02)


during_run.append(lambda: S8.record_changes({"created": ["Cube (mesh)"]}))  # what execute_script reports
S8.send("add a cube", cli_settings, [], sc.brief({"active": "", "selected": [], "mode": "OBJECT"}, [], False))
wait(S8)
check("turn records its scene changes", S8.entries[0].get("changes") == {"created": ["Cube (mesh)"]}, S8.entries[0])
recent = S8.recent_changes()
S8.send("make it red", cli_settings, [], sc.brief({"active": "Cube", "selected": ["Cube"], "mode": "OBJECT"}, recent, False))
wait(S8)
second = prompts[-1][1]
check("fresh mode starts a new model session", prompts[-1][0] is None)
check("follow-up prompt carries recap + cube context + the message",
      "add a cube" in second and "created Cube (mesh)" in second and "active object: Cube" in second
      and second.rstrip().endswith("make it red"), second)
check("scene context is not shown in the visible message", S8.entries[-2]["text"] == "make it red"
      if S8.entries[-2]["role"] == "user" else [e for e in S8.entries if e["role"] == "user"][-1]["text"] == "make it red")
check("changes survive save/restore",
      sessions.deserialize_entries(sessions.serialize_entries(S8.entries))[0].get("changes") == {"created": ["Cube (mesh)"]})

# Long chats: auto-summary when the context passes the limit (REMEMBER mode keeps the session otherwise)
prompts.clear()
S9 = chat_state.ChatState()
rem = dict(cli_settings, session_mode="REMEMBER", compact_tokens=500)
S9.send("first", rem, [])
wait(S9)
S9.send("second", rem, [])
wait(S9)
check("remember mode resumes the model session", prompts[-1][0] == "s1")
S9.context = {"tokens": 900, "window": 1000}
S9.send("third", rem, [])
wait(S9)
check("over the limit: fresh session with a recap", prompts[-1][0] is None and "second" in prompts[-1][1], prompts[-1])
check("user is told about the summary", any(e.get("kind") == "info" and "Long chat" in e.get("text", "") for e in S9.entries))
S9.compact_requested = True
S9.send("fourth", rem, [])
wait(S9)
check("manual summarize works too", prompts[-1][0] is None and not S9.compact_requested)

# Panel cap: old turns move to the archive
S10 = chat_state.ChatState()
archived_out = []
S10.on_archive = archived_out.extend
capped = dict(cli_settings, max_chat_turns=2)
for word in ("one", "two", "three"):
    S10.send(word, capped, [])
    wait(S10)
users_left = [e["text"] for e in S10.entries if e["role"] == "user"]
check("chat keeps the last N turns", users_left == ["two", "three"], users_left)
check("trimmed turns are archived", archived_out and archived_out[0]["text"] == "one" and S10.turn_offset() == 1)

# Login expired: auth error, then retry resends the same message
def expired(*a, **k):
    raise providers.AuthError("codex needs you to log in. 401 Unauthorized")


cli_mod.run_codex = expired
S11 = chat_state.ChatState()
S11.send("build a table", cli_settings, [])
wait(S11)
check("auth error recorded with provider", S11.last_turn_failed() == ("auth", "CODEX"), S11.entries)
check("login state marked as expired", S11.login.get("CODEX", {}).get("ok") is False)
cli_mod.run_codex = recorder
prompts.clear()
check("retry resends", S11.retry(cli_settings, []))
wait(S11)
check("retry replaced the failed turn", [e["text"] for e in S11.entries if e["role"] == "user"] == ["build a table"]
      and S11.last_turn_failed() == (None, None) and prompts and prompts[-1][1].endswith("build a table"))
check("successful turn marks login ok", S11.login["CODEX"]["ok"] is True)

# Codex fails fast on a 401 instead of retrying for a minute
from blender_chat.providers import auth as auth_mod
check("401 reconnect message is an auth error",
      auth_mod.looks_like_auth_error("Reconnecting... 1/5 (unexpected status 401 Unauthorized: Missing bearer"))

# Codex catalog: latest model, per-model effort levels
from blender_chat.providers import codex_models as cm
conv = cm._convert({"models": [
    {"slug": "old", "priority": 5, "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}]},
    {"slug": "new", "display_name": "New", "priority": 1, "context_window": 500000,
     "supported_reasoning_levels": [{"effort": e} for e in ("low", "medium", "high", "xhigh", "max", "ultra")]},
    {"slug": "hidden", "priority": 0, "visibility": "hide"}]})
check("catalog sorted newest first, hidden dropped", [m["id"] for m in conv] == ["new", "old"])
check("catalog keeps efforts and window", conv[0]["efforts"][-1] == "ultra" and conv[0]["context_window"] == 500000)
check("effort clamps down to a supported level", cm.clamp_effort("xhigh", ["low", "high"]) == "high")
check("effort passes when supported", cm.clamp_effort("ultra", conv[0]["efforts"]) == "ultra")
check("effort unknown list passes through", cm.clamp_effort("max", []) == "max")
saved_live = cm._memo["live"]
cm._memo["live"] = conv
check("latest resolves to the newest model", providers.resolve_model("CODEX", "latest") == "new")
check("catalog shows Latest with the model name first",
      providers.load_catalog()["CODEX"]["models"][0]["label"] == "Latest (New)")
check("context window from catalog", providers.context_window("CODEX", "latest") == 500000)
cm._memo["live"] = saved_live
check("codex is the first provider", list(providers.load_catalog())[0] == "CODEX")

# --- Multi-line message box (composer) ------------------------------------------------------------------------
from blender_chat import composer  # noqa: E402

E = composer.edit


def typed(t, c, chars, a=None):
    for ch in chars:
        t, c, a, _x = E(t, c, ch.upper(), ch, anchor=a)
    return t, c, a


t, c, a = typed("", 0, "Hello")
check("composer: typing inserts", (t, c) == ("Hello", 5), (t, c))
t, c, a, x = E(t, c, "RET", shift=True)
check("composer: Shift+Enter adds a line", (t, c, x) == ("Hello\n", 6, None), (t, c, x))
t, c, a = typed(t, c, "world")
check("composer: Enter sends without changing text", E(t, c, "RET")[0::3] == ("Hello\nworld", "send"))
t, c, a, x = E(t, c, "BACK_SPACE")
check("composer: backspace", (t, c) == ("Hello\nworl", 10), (t, c))
t, c, a, x = E(t, c, "BACK_SPACE", ctrl=True)
check("composer: ctrl+backspace deletes a word", (t, c) == ("Hello\n", 6), (t, c))
check("composer: ctrl+left jumps a word", E("abc def", 7, "LEFT_ARROW", ctrl=True)[1] == 4)
check("composer: up keeps the column", E("ab\ncdef", 6, "UP_ARROW")[1] == 2)
check("composer: down clamps to the shorter line", E("abcd\nef", 3, "DOWN_ARROW")[1] == 7)
check("composer: home goes to line start", E("one\ntwo", 5, "HOME")[1] == 4)
t, c, a, x = E("x", 1, "V", ctrl=True, paste="line1\r\nline2")
check("composer: paste text, line breaks kept", (t, c) == ("xline1\nline2", 12), (t, c))
check("composer: ctrl+v without text asks for an image", E("x", 1, "V", ctrl=True)[3] == "paste_image")
check("composer: esc stops", E("x", 1, "ESC")[3] == "stop")
check("composer: shortcut keys are swallowed", E("x", 1, "Z", ctrl=True)[3] == "ignored")
check("composer: AltGr character typed", E("", 0, "Q", "@")[0] == "@")

# Selection
msg = "Make a lamp\nwith a shade"
t, c, a, x = E(msg, 3, "A", ctrl=True)
check("select all: whole text selected", composer.selection(c, a) == (0, len(msg)), (c, a))
t2, c2, a2, x = E(t, c, "BACK_SPACE", anchor=a)
check("select all + backspace deletes everything", (t2, c2, a2) == ("", 0, None), (t2, c2, a2))
t2, c2, a2, x = E(t, c, "DEL", anchor=a)
check("select all + delete deletes everything", t2 == "", t2)
t2, c2, a2 = typed(t, c, "New", a)
check("select all + typing replaces", (t2, c2) == ("New", 3), (t2, c2))
t2, c2, a2, x = E(t, c, "V", ctrl=True, paste="pasted", anchor=a)
check("select all + paste replaces", t2 == "pasted", t2)
t2, c2, a2, x = E(t, c, "LEFT_ARROW", anchor=a)
check("left arrow collapses selection to its start", (c2, a2) == (0, None), (c2, a2))
t2, c2, a2, x = E("hello world", 5, "RIGHT_ARROW", shift=True)
t2, c2, a2, x = E(t2, c2, "RIGHT_ARROW", shift=True, anchor=a2)
check("shift+right extends a selection", composer.selection(c2, a2) == (5, 7), (c2, a2))
t2, c2, a2, x = E("hello world", 0, "END", shift=True)
check("shift+end selects to line end", composer.selection(c2, a2) == (0, 11))
t2, c2, a2, x = E("hello world", 11, "X", ctrl=True, anchor=6)
check("ctrl+x cuts the selection", (t2, x) == ("hello ", "cut"), (t2, x))
check("ctrl+x with nothing selected does nothing", E("abc", 1, "X", ctrl=True)[0] == "abc")
check("ctrl+c reports copy and keeps text", E("abc", 1, "C", ctrl=True, anchor=0)[0::3] == ("abc", "copy"))

# Layout
rows, caret, sel = composer.layout_lines("word " * 30 + "\nlast line", 20, cursor=3)
check("composer: wraps to width", all(len(r) <= 21 for r in rows) and len(rows) >= 8, rows)
check("composer: keeps the user's line breaks", rows[-1].startswith("last"), rows[-1])
check("composer: caret shown on its row", composer.CARET in rows[caret] and caret == 0, (caret, rows[:2]))
check("composer: wrapped rows keep every character", "".join(composer.layout_lines("ab cd ef gh ij", 8)[0])
      == "ab cd ef gh ij")
long_msg = "word " * 30 + "\n\nlast line"
rows, caret, sel = composer.layout_lines(long_msg, 20, cursor=len(long_msg), anchor=0)
check("select all highlights every row", sel == set(range(len(rows))), (sel, len(rows)))
check("caret at the very end is on the last row", caret == len(rows) - 1 and rows[-1].endswith(composer.CARET))
rows, caret, sel = composer.layout_lines("aaaa bbbb cccc", 8, cursor=8, anchor=5)
check("partial selection highlights only its rows", sel == {1}, (rows, sel))

server.shutdown()
print("\nFAILURES:", failures if failures else "none")
sys.exit(1 if failures else 0)

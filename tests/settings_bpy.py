"""Every setting in the Chat panel, checked for its effect in real Blender (bpy wheel), without spending model usage.

The CLI runners and API completers are replaced by fakes that record what they were given, so each test checks
what a setting changes in the data that would be sent to Codex / Claude, plus what the panel draws.

    python -I tests/settings_bpy.py "<project folder>"
"""
import os
import shutil
import sys
import tempfile
import time
import types

SRC = sys.argv[1]

import bpy  # noqa: E402
import addon_utils  # noqa: E402

tmp = tempfile.mkdtemp(prefix="bc_settings_")
shutil.copytree(os.path.join(SRC, "blender_chat"), os.path.join(tmp, "blender_chat"))
sys.path.insert(0, tmp)
addon_utils.enable("blender_chat", default_set=True, handle_error=None)

import blender_chat  # noqa: E402
from blender_chat import attachments, chat_state, mainthread, prefs as prefs_mod, providers, tools, ui  # noqa: E402
from blender_chat.providers import cli, anthropic_api, openai_api  # noqa: E402
from blender_chat.tools import ToolResult  # noqa: E402

fails = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name, "" if cond else detail)
    if not cond:
        fails.append(name)


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        mainthread._pump()
        time.sleep(0.02)


def wait_idle(limit=30):
    end = time.time() + limit
    while time.time() < end and S.busy:
        mainthread._pump()
        time.sleep(0.02)
    pump(0.1)


def on_worker(fn, *args):
    """Run *fn* on a worker thread while pumping the main-thread queue (as the agent loop does)."""
    import threading
    box = {}
    t = threading.Thread(target=lambda: box.update(r=fn(*args)), daemon=True)
    t.start()
    while t.is_alive():
        mainthread._pump()
        time.sleep(0.02)
    return box.get("r")


pump(0.5)
blender_chat._late_init()
time.sleep(1)
pump(0.3)
P = prefs_mod.get_prefs()
S = chat_state.STATE


def png(color=(0.0, 1.0, 0.0), size=64):
    img = bpy.data.images.new("swatch", size, size)
    img.pixels = [*color, 1.0] * (size * size)
    path = os.path.join(tempfile.mkdtemp(), "swatch.png")
    img.filepath_raw = path
    img.file_format = 'PNG'
    img.save()
    return path


# -----------------------------------------------------------------------------
# Fake CLI runner: records each call; can call Blender tools through the handler like the real CLI would.

calls = []
script = {"tool_calls": []}  # tool calls the fake "model" makes per turn: [(name, args), ...]


def fake_runner(settings, system, prompt, bridge_url, session, on_delta, on_message, should_stop, images=(),
                on_status=None):
    resumed = session.get("id")
    calls.append({"settings": dict(settings), "system": system, "prompt": prompt, "resumed": resumed,
                  "images": list(images)})
    results = []
    handler = S._bridge._handler
    for name, args in script["tool_calls"]:
        results.append(handler(name, args))
    calls[-1]["results"] = results
    if not resumed:
        session["id"] = "sess-{:d}".format(len(calls))
    on_message("Done ({:d}).".format(len(calls)))
    return {"usage": {"input": 100, "output": 10}, "limits": None, "context": {"tokens": 1000, "window": 0}}


cli.run_codex = fake_runner
cli.run_claude = fake_runner


def send(text, **overrides):
    for key, value in overrides.items():
        setattr(P, key, value)
    settings = prefs_mod.snapshot_settings(P)
    specs = prefs_mod.enabled_specs(P)
    ok = S.send(text, settings, specs, "[Scene context] active object: Cube")
    wait_idle()
    return ok


def reset():
    S.clear()
    calls.clear()
    script["tool_calls"] = []
    P.transport = 'CLI'
    P.provider = 'CODEX'
    P.session_mode = 'REMEMBER'
    P.ask_before_run = False
    P.send_images = True
    P.history_turns = 20
    P.max_chat_turns = 100
    P.max_steps = 12
    P.scene_context = True
    P.auto_compact = True
    P.build_mode = 'SCRIPT'


def users():
    return [e for e in S.entries if e["role"] == "user"]


def notes(kind=None):
    return [e.get("text", "") for e in S.entries if e["role"] == "note" and (kind is None or e.get("kind") == kind)]


prefs_mod.apply_preset(P, "STANDARD")

# --- Send Images to Model ------------------------------------------------------------------------------------
reset()
P.send_images = True
fake_op = types.SimpleNamespace(report=lambda *a: None)
ctx = bpy.context
check("images on: attaching works", ui._add_attachment(fake_op, ctx, lambda dim: attachments.from_file(png(), dim)))
send("match this colour")
check("images on: image reaches the model", len(calls[-1]["images"]) == 1, calls[-1]["images"])

reset()
P.send_images = True
ui._add_attachment(fake_op, ctx, lambda dim: attachments.from_file(png(), dim))  # attached while on...
P.send_images = False  # ...then switched off before sending (the reported bug)
send("match this colour")
check("images off: queued image is NOT sent", calls[-1]["images"] == [], calls[-1]["images"])
check("images off: user is told", any("not sent" in n for n in notes("warn")), notes())
check("images off: queue emptied", S.attachments == [])
check("images off: attaching refused",
      not ui._add_attachment(fake_op, ctx, lambda dim: attachments.from_file(png(), dim)))
check("images off: image-only message not sent", S.send("", prefs_mod.snapshot_settings(P), []) is False)

reset()
P.send_images = False
spec = types.SimpleNamespace(name="get_screenshot_of_window", read_only=True, source="local")
orig_run_tool = tools.run_tool
tools.run_tool = lambda *a, **k: ToolResult("shot", "iVBORw0KGgo=", False)
res = S._execute({"id": "1", "name": spec.name, "args": {}}, {spec.name: spec}, prefs_mod.snapshot_settings(P))
check("images off: tool screenshot withheld", res["image_b64"] is None and "not sent" in res["text"], res)
P.send_images = True
res = S._execute({"id": "2", "name": spec.name, "args": {}}, {spec.name: spec}, prefs_mod.snapshot_settings(P))
check("images on: tool screenshot passed", res["image_b64"] == "iVBORw0KGgo=")
tools.run_tool = orig_run_tool

# --- Image Max Size / Max Images per Message -------------------------------------------------------------------
reset()
P.image_max_dim = 256
ui._add_attachment(fake_op, ctx, lambda dim: attachments.from_file(png(size=1000), dim))
att = S.attachments[-1]
check("image max size: shrunk to 256", max(att["width"], att["height"]) <= 256, (att["width"], att["height"]))
P.max_images = 2
ui._add_attachment(fake_op, ctx, lambda dim: attachments.from_file(png(), dim))
check("max images: third refused", not ui._add_attachment(fake_op, ctx, lambda dim: attachments.from_file(png(), dim)))
check("max images: two queued", len(S.attachments) == 2, len(S.attachments))
P.image_max_dim = 1568
P.max_images = 4

# --- History Turns Sent (CLI) --------------------------------------------------------------------------------
reset()
P.history_turns = 3
for i in range(1, 6):
    send("message {:d}".format(i))
resumed = [bool(c["resumed"]) for c in calls]
check("history 3 (CLI): turns 1-3 share a session, 4th starts fresh, 5th resumes",
      resumed == [False, True, True, False, True], resumed)
check("history 3 (CLI): fresh session carries a recap of the last 3",
      "[Earlier in this conversation]" in calls[3]["prompt"] and "message 1" in calls[3]["prompt"]
      and "message 3" in calls[3]["prompt"], calls[3]["prompt"][:400])
check("history 3 (CLI): note in the chat", any("History Turns Sent is 3" in n for n in notes()), notes())

# --- History Turns Sent (API) ---------------------------------------------------------------------------------
api_hist = []


def fake_complete(settings, system, history, tool_defs, on_text, should_stop):
    api_hist.append(history)
    n = len(api_hist)
    if script["tool_calls"] and script.get("api_loop"):
        return types.SimpleNamespace(text="", tool_calls=[{"id": str(n), "name": "get_objects_summary", "args": {}}],
                                     raw=None, usage={})
    return types.SimpleNamespace(text="ok", tool_calls=[], raw=None, usage={"input": 5, "output": 1})


orig_get_completer = providers.get_completer
providers.get_completer = lambda provider, transport: fake_complete
reset()
P.transport = 'API'
P.history_turns = 2
for i in range(1, 5):
    send("api message {:d}".format(i))
sent_users = [e["text"] for e in api_hist[-1] if e["role"] == "user"]
check("history 2 (API): only 2 user turns in the request", len(sent_users) == 2, sent_users)

# --- Max Tool Steps per Message (API and CLI) ---------------------------------------------------------------------
reset()
P.transport = 'API'
P.max_steps = 2
script["tool_calls"] = [("get_objects_summary", {})]
script["api_loop"] = True
api_hist.clear()
send("loop forever")
check("max steps 2 (API): two model requests", len(api_hist) == 2, len(api_hist))
check("max steps 2 (API): note", any("Stopped after 2" in n for n in notes()), notes())
script["api_loop"] = False
providers.get_completer = orig_get_completer

reset()
P.max_steps = 2
script["tool_calls"] = [("get_objects_summary", {})] * 4
send("loop forever")
errs = [r.is_error for r in calls[-1]["results"]]
check("max steps 2 (CLI): calls 3 and 4 refused", errs == [False, False, True, True], errs)
check("max steps 2 (CLI): one note", sum("Stopped after 2" in n for n in notes()) == 1, notes())

# --- Ask Before Running --------------------------------------------------------------------------------------
reset()
P.ask_before_run = True
script["tool_calls"] = [("execute_script", {"code": "result = {'x': 1}"})]
settings = prefs_mod.snapshot_settings(P)
S.send("run something", settings, prefs_mod.enabled_specs(P), "")
end = time.time() + 10
while S.pending is None and time.time() < end:
    pump(0.05)
check("ask before run on: approval card shown", S.pending is not None and S.pending["name"] == "execute_script")
S.resolve_pending(False)
wait_idle()
check("ask before run on: rejected script not run", "declined" in calls[-1]["results"][0].text, calls[-1]["results"])
reset()
P.ask_before_run = False
script["tool_calls"] = [("execute_script", {"code": "result = {'x': 1}"})]
send("run something")
check("ask before run off: runs without a card", not calls[-1]["results"][0].is_error
      and "declined" not in calls[-1]["results"][0].text, calls[-1]["results"][0].text)

# --- Send Scene Context ------------------------------------------------------------------------------------------
reset()
send("make it red", scene_context=True)
check("scene context on: block in prompt", "[Scene context]" in calls[-1]["prompt"])
send("make it blue", scene_context=False)
check("scene context off: no block", "[Scene context]" not in calls[-1]["prompt"], calls[-1]["prompt"])

# --- Session Memory -------------------------------------------------------------------------------------------
for mode, expect in (("FRESH", [False, False, False]), ("RUN", [False, True, True]), ("REMEMBER", [False, True, True])):
    reset()
    P.session_mode = mode
    for i in range(3):
        send("turn {:d}".format(i))
    got = [bool(c["resumed"]) for c in calls]
    check("session memory {:s}: resume pattern {}".format(mode, expect), got == expect, got)
    if mode == "FRESH":
        check("session memory FRESH: recap included", "[Earlier in this conversation]" in calls[-1]["prompt"])

# --- Auto-Summarize Long Chats / Long Chat Limit --------------------------------------------------------------------
for auto in (True, False):
    reset()
    P.auto_compact = auto
    P.context_warn_tokens = 10000
    send("first")
    S.context = {"tokens": 50000}
    send("second")
    fresh = not calls[-1]["resumed"]
    check("auto-summarize {:s}: {:s}".format("on" if auto else "off", "fresh session" if auto else "keeps session"),
          fresh == auto, calls[-1]["resumed"])
P.context_warn_tokens = 150000

# --- Turns Kept in Panel ------------------------------------------------------------------------------------------
reset()
P.max_chat_turns = 3
for i in range(5):
    send("panel {:d}".format(i))
check("turns kept in panel 3: panel holds 3", len(users()) == 3, len(users()))
check("turns kept in panel 3: older ones archived", sum(1 for e in S.archived if e.get("role") == "user") == 2)
P.max_chat_turns = 100

# --- Build mode -----------------------------------------------------------------------------------------------
reset()
send("ring", build_mode='NODES')
check("build NODES: Geometry Nodes instructions", "Geometry Nodes first" in calls[-1]["system"])
reset()
send("ring", build_mode='SCRIPT')
check("build SCRIPT: no nodes instructions", "Geometry Nodes first" not in calls[-1]["system"])

# --- Max Tool Output Characters -----------------------------------------------------------------------------------
P.max_tool_chars = 500
spec = [s for s in tools.all_tools() if s.name == "execute_script"][0]
res = on_worker(tools.run_tool, spec, {"code": "result = {'big': 'x' * 5000}"}, prefs_mod.snapshot_settings(P),
                mainthread.call)
check("max tool chars 500: output cut to ~500", len(res.text) <= 520, len(res.text))
P.max_tool_chars = 8000

# --- Run Scripts With: MCP server / Use MCP ----------------------------------------------------------------------
seen = {}


class FakeMcp:
    def __init__(self, url):
        seen["url"] = url

    def call_tool(self, name, args):
        seen["tool"] = name
        return ToolResult("ran remotely")


orig_mcp = tools.McpClient
tools.McpClient = FakeMcp
P.use_mcp = True
P.script_backend = 'MCP'
res = tools.run_tool(spec, {"code": "x=1"}, prefs_mod.snapshot_settings(P), mainthread.call)
check("script backend MCP: sent to execute_blender_code", seen.get("tool") == "execute_blender_code", seen)
P.script_backend = 'LOCAL'
tools.McpClient = orig_mcp
P.use_mcp = False
check("use MCP off: no MCP URL", prefs_mod.snapshot_settings(P)["mcp_url"] == "")
P.use_mcp = True

# --- Docs folder ----------------------------------------------------------------------------------------------
from blender_chat import docs  # noqa: E402
bogus = tempfile.mkdtemp()
os.makedirs(os.path.join(bogus, "manual"))
check("docs folder: custom folder used", docs.find_docs_dir(bogus) in (bogus, os.path.normpath(bogus)),
      docs.find_docs_dir(bogus))

# --- Provider / Transport / Model / Effort / Max tokens: the command lines actually built ------------------------


class Spawned(Exception):
    pass


captured = {}


def fake_spawn(cmd, stdin_text, env=None):
    captured.update(cmd=cmd, stdin=stdin_text, env=env)
    raise Spawned()


import importlib  # noqa: E402
real_cli = importlib.reload(cli)  # real run_codex / run_claude (the fakes above replaced attributes only)
real_cli._spawn = fake_spawn


def build_cmd(provider, **kw):
    for key, value in kw.items():
        setattr(P, key, value)
    P.provider = provider
    settings = prefs_mod.snapshot_settings(P)
    runner = real_cli.run_codex if provider == "CODEX" else real_cli.run_claude
    try:
        runner(settings, "SYS", "hello", "http://127.0.0.1:1/mcp/x", {"id": None}, print, print, lambda: False)
    except Spawned:
        pass
    return captured["cmd"], captured["env"]


P.transport = 'CLI'
cmd, _ = build_cmd("CODEX", codex_lean=True, effort='high')
check("codex: lean flags", "--disable" in cmd, cmd)
check("codex: effort passed", 'model_reasoning_effort="high"' in " ".join(cmd), cmd)
check("codex: model passed", "-m" in cmd and cmd[cmd.index("-m") + 1] == prefs_mod.resolved_model(P), cmd)
cmd, _ = build_cmd("CODEX", codex_lean=False)
check("codex: lean off -> no --disable", "--disable" not in cmd, cmd)
P.provider = 'CODEX'
P.model_id = 'CUSTOM'
P.custom_model = "my-model-x"
cmd, _ = build_cmd("CODEX")
check("custom model id used", cmd[cmd.index("-m") + 1] == "my-model-x", cmd)
P.model_id = 'latest'
try:
    cmd, env = build_cmd("CLAUDE", max_tokens=5000, effort='low')
    check("claude CLI: max tokens via env", env and env.get("CLAUDE_CODE_MAX_OUTPUT_TOKENS") == "5000", env)
    check("claude CLI: effort passed", "--effort" in cmd and cmd[cmd.index("--effort") + 1] == "low", cmd)
except Exception as ex:  # noqa: BLE001 - no claude CLI installed
    print("SKIP claude CLI command:", ex)
P.provider = 'CODEX'

# API request bodies
P.transport = 'API'
P.provider = 'CLAUDE'
P.max_tokens = 3000
bodies = []


class Stop(Exception):
    pass


def grab(*a, **k):
    bodies.extend(x for x in a if isinstance(x, dict) and ("model" in x))
    raise Stop()


for mod in (anthropic_api, openai_api):
    for name in dir(mod):
        if name.startswith("_post") or name in ("_request", "_stream", "post_json", "_open"):
            setattr(mod, name, grab)


def body_for(provider, **kw):
    for key, value in kw.items():
        setattr(P, key, value)
    P.provider = provider
    P.transport = 'API'
    settings = prefs_mod.snapshot_settings(P)
    settings["anthropic_key"] = settings["openai_key"] = "test"
    bodies.clear()
    import urllib.request
    orig = urllib.request.urlopen

    def fake_urlopen(req, *a, **k):
        import json
        bodies.append(json.loads(req.data.decode("utf-8")))
        raise Stop()
    urllib.request.urlopen = fake_urlopen
    try:
        (anthropic_api if provider == "CLAUDE" else openai_api).complete(
            settings, "SYS", [{"role": "user", "text": "hi"}], [], print, lambda: False)
    except Exception:  # noqa: BLE001
        pass
    finally:
        urllib.request.urlopen = orig
    return next((b for b in bodies if isinstance(b, dict)), {})


b = body_for("CLAUDE", adaptive_thinking=True, prompt_caching=True, max_tokens=3000)
check("claude API: max_tokens", b.get("max_tokens") == 3000, b.keys())
check("claude API: adaptive thinking on", b.get("thinking") == {"type": "adaptive"}, b.get("thinking"))
check("claude API: caching on", "cache_control" in b, list(b))
b = body_for("CLAUDE", adaptive_thinking=False, prompt_caching=False)
check("claude API: adaptive thinking off", "thinking" not in b, b.get("thinking"))
check("claude API: caching off", "cache_control" not in b, list(b))
b = body_for("CODEX", max_tokens=2500)
check("openai API: max_output_tokens", b.get("max_output_tokens") == 2500, list(b))
P.provider = 'CODEX'
P.transport = 'CLI'
P.max_tokens = 16000

# --- Resend After Login ----------------------------------------------------------------------------------------
from blender_chat.providers import auth as auth_mod  # noqa: E402
for resend in (True, False):
    reset()
    S.entries = [{"role": "user", "text": "hi"}, {"role": "note", "kind": "auth", "text": "x", "provider": "CODEX"}]
    S.retry_requested = False
    orig_check = auth_mod.check_status
    auth_mod.check_status = lambda name, exe: (True, "ok")
    ui._watch_login("CODEX", "codex", resend)
    end = time.time() + 15
    while "CODEX" in ui._login_watch and time.time() < end:
        time.sleep(0.1)
    auth_mod.check_status = orig_check
    check("resend after login {:s}".format("on" if resend else "off"), S.retry_requested == resend, S.retry_requested)
    S.retry_requested = False
S.entries = []

# -----------------------------------------------------------------------------
# Panel drawing: code block cap, contrast, input box, steps collapsed, max lines, hidden options

events = []


class L:
    """Fake UILayout that records labels, operators and attribute changes per container."""
    def __init__(self, parent=None):
        self.attrs = {}
        self.parent = parent

    def chain_inactive(self):
        node = self
        while node is not None:
            if node.attrs.get("active") is False:
                return True
            node = node.parent
        return False

    def __getattr__(self, name):
        if name in ("row", "column", "box", "split", "grid_flow", "column_flow"):
            return lambda *a, **k: L(self)
        if name == "prop":
            def prop(data, attr, **k):
                events.append(("prop", attr, self))
            return prop
        if name == "label":
            return lambda **k: events.append(("label", k.get("text", ""), self))
        if name in ("operator", "menu"):
            def op(idname, **k):
                events.append((name, k.get("text"), self, idname))
                return types.SimpleNamespace()
            return op
        return lambda *a, **k: L(self)

    def __setattr__(self, name, value):
        if name in ("attrs", "parent"):
            object.__setattr__(self, name, value)
        else:
            self.attrs[name] = value


dctx = types.SimpleNamespace(
    region=types.SimpleNamespace(width=320, type='UI'), area=types.SimpleNamespace(type='VIEW_3D'),
    preferences=types.SimpleNamespace(system=types.SimpleNamespace(ui_scale=1.0),
                                      addons=bpy.context.preferences.addons),
    window_manager=bpy.context.window_manager, scene=bpy.context.scene)


def draw(mixin=ui._MainMixin):
    events.clear()
    mixin.draw(types.SimpleNamespace(layout=L()), dctx)
    return list(events)


reset()
long_script = "\n".join("obj{:d} = bpy.data.objects.new('O{:d}', None)".format(i, i) for i in range(60))
S.entries = [
    {"role": "user", "text": "write a script", "usage": {}},
    {"role": "assistant", "text": "Here it is:\n```python\n" + long_script + "\n```\nRun it.", "tool_calls": [],
     "raw": None},
]
P.max_code_lines = 8
P.max_text_lines = 500
ev = draw()
code_rows = [e for e in ev if e[0] == "label" and e[1].startswith("obj")]
check("code cap 8: only 8 script lines in the chat", len(code_rows) == 8, len(code_rows))
check("code cap: '+52 more lines' shown", any(e[0] == "label" and e[1] == "+52 more lines" for e in ev),
      [e[1] for e in ev if e[0] == "label"][-6:])
check("code cap: Open in Text Editor button", any(e[0] == "operator" and e[1] == "Open in Text Editor" for e in ev))
P.max_code_lines = 20
check("code cap 20: 20 lines", len([e for e in draw() if e[0] == "label" and e[1].startswith("obj")]) == 20)
P.max_code_lines = 8

S.busy = True  # an intermediate assistant message while the turn is running (the low-contrast report)
S.entries = [
    {"role": "user", "text": "make a character", "usage": {}},
    {"role": "note", "kind": "tool", "name": "get_objects_summary", "state": "done", "args": {}},
    {"role": "assistant", "text": "I can create an original character for the coastal scene.", "tool_calls": [],
     "raw": None},
]
ev = draw()
step = [e for e in ev if e[0] == "label" and e[1].startswith("I can create")]
check("contrast: running step text drawn", bool(step))
check("contrast: step text is not dimmed", step and not step[0][2].chain_inactive())
S.entries[-1]["text"] = "Plan:\n```python\n" + long_script + "\n```"
ev = draw()
check("code cap applies to running steps too",
      len([e for e in ev if e[0] == "label" and e[1].startswith("obj")]) == 8)
S.busy = False

# Approval card
S.pending = {"name": "execute_script", "text": long_script, "id": "x", "event": None, "approved": None}
ev = draw()
card = [e[1] for e in ev if e[0] == "label"]
card = card[card.index("Run execute_script?"):]
check("approval card: capped at 8 lines", len([x for x in card if x.startswith("obj")]) == 8, card)
check("approval card: open button", any(e[0] == "operator" and e[1] == "Open in Text Editor" for e in ev))
S.pending = None

# Message box: 6+ rows, wraps, typing through the modal operator
ev = draw()
rows = [e for e in ev if e[0] == "operator" and e[3] == "blender_chat.compose"]
check("message box shows at least 6 rows", len(rows) >= 6, len(rows))
check("empty box shows a placeholder", "click here to type" in (rows[0][1] or ""), rows[0][1])
wm = bpy.context.window_manager
wm.blender_chat_input = ("Please model a fennec courier with tall ears, a teal vest and a windblown scarf, stepping "
                         "forward on the dock.\nAlso add a small satchel.")
ev = draw()
rows = [(e[1] or "").strip() for e in ev if e[0] == "operator" and e[3] == "blender_chat.compose"]
check("long message wraps over several rows", sum(1 for r in rows if r) >= 3, rows)
check("user's own line break kept", any(r.startswith("Also add") for r in rows), rows)
check("no single-line text field any more", not any(e[0] == "prop" and e[1] == "blender_chat_input" for e in ev))

op = ui.CHAT_OT_compose
fake_self = types.SimpleNamespace(report=lambda *a: None)
wm.blender_chat_input = ""
ui.COMPOSE.update(active=True, cursor=0)
sent_texts = []
orig_do_send = ui.do_send
ui.do_send = lambda ctx: (sent_texts.append(wm.blender_chat_input), True)[1]


def key(kind, uni="", shift=False, ctrl=False, value='PRESS'):
    ev = types.SimpleNamespace(type=kind, unicode=uni, shift=shift, ctrl=ctrl, alt=False, value=value)
    return op.modal(fake_self, bpy.context, ev)


for ch in "Make a lamp":
    key(ch.upper() if ch != " " else "SPACE", ch)
key("RET", shift=True)
for ch in "with a shade":
    key(ch.upper() if ch != " " else "SPACE", ch)
check("typing: text and new line captured", wm.blender_chat_input == "Make a lamp\nwith a shade", wm.blender_chat_input)
r = key("Z", ctrl=True)
check("typing: Ctrl+Z swallowed (no scene undo)", r == {'RUNNING_MODAL'} and wm.blender_chat_input.endswith("shade"))
r = key("G", "g")
check("typing: letters never reach Blender shortcuts", r == {'RUNNING_MODAL'})
r = key("MOUSEMOVE", value='NOTHING')
check("typing: mouse moves pass through", r == {'PASS_THROUGH'})
ev = draw()
rows = [(e[1] or "") for e in ev if e[0] == "operator" and e[3] == "blender_chat.compose"]
check("typing: caret drawn", any(ui.composer.CARET in x for x in rows), rows)
saved_text = wm.blender_chat_input
key("A", ctrl=True)
ev = draw()
pressed = [e for e in ev if e[0] == "operator" and e[3] == "blender_chat.compose"]
check("Ctrl+A: hint says how much is selected", any(e[0] == "label" and "characters selected" in e[1] for e in ev))
key("BACK_SPACE")
check("Ctrl+A then Backspace clears the box", wm.blender_chat_input == "" and ui.COMPOSE["anchor"] is None,
      repr(wm.blender_chat_input))
wm.blender_chat_input = saved_text
ui.COMPOSE.update(cursor=len(saved_text), anchor=None)
copied = []
ui._set_clipboard = lambda ctx, text: copied.append(text)  # background Blender has no clipboard
key("A", ctrl=True)
key("C", ctrl=True)
check("Ctrl+A, Ctrl+C copies the message", copied == [saved_text], copied)
key("END")  # collapse
r = key("RET")
check("Enter sends the whole multi-line message", sent_texts == ["Make a lamp\nwith a shadeg"] and not ui.COMPOSE["active"],
      (sent_texts, ui.COMPOSE))
ui.COMPOSE.update(active=True, cursor=0)
r = key("LEFTMOUSE")
check("click elsewhere stops typing and still clicks", r == {'FINISHED', 'PASS_THROUGH'} and not ui.COMPOSE["active"])
ui.do_send = orig_do_send
wm.blender_chat_input = ""
P.send_images = False
ev = draw()
attach = [e for e in ev if e[0] == "menu" and e[3] == "BLENDER_CHAT_MT_attach"][0][2]
check("images off: attach button disabled", attach.attrs.get("enabled") is False, attach.attrs)
P.send_images = True

# Collapse Steps / Max Lines per Message
S.entries = [
    {"role": "user", "text": "q", "usage": {}},
    {"role": "note", "kind": "tool", "name": "get_objects_summary", "state": "done", "args": {}},
    {"role": "assistant", "text": " ".join("word{:d}".format(i) for i in range(600)), "tool_calls": [], "raw": None},
]
P.steps_collapsed = True
ev = draw()
check("collapse steps on: tool row hidden", not any(e[0] == "label" and "get_objects_summary" in e[1] for e in ev))
P.steps_collapsed = False
ev = draw()
check("collapse steps off: tool row shown", any(e[0] == "label" and "get_objects_summary" in e[1] for e in ev))
P.max_text_lines = 5
ev = draw()
check("max lines 5: reply paged with More", any(e[0] == "operator" and (e[1] or "").startswith("More") for e in ev))
P.max_text_lines = 30
P.steps_collapsed = True

# Advanced panel: only the settings people change; the rest are hidden but still honoured
ev = draw(ui._SettingsMixin)
shown = [e[1] for e in ev if e[0] == "prop"]
check("advanced: exactly the short list", shown == ["build_mode", "provider", "transport", "ask_before_run",
                                                    "send_images"], shown)
check("advanced: Geometry Nodes choice is findable", P.bl_rna.properties["build_mode"].name == "Build With"
      and "Geometry Nodes" in [i.name for i in P.bl_rna.properties["build_mode"].enum_items])
check("advanced: login buttons on the CLI", any(e[0] == "operator" and e[1] == "Log in..." for e in ev))
P.transport = 'API'
ev = draw(ui._SettingsMixin)
check("advanced: API Keys button on the API connection", any(e[0] == "operator" and e[1] == "API Keys..." for e in ev))
P.transport = 'CLI'
for name in prefs_mod.HIDDEN_SETTINGS:
    check("hidden setting {:s} carries the HIDDEN flag".format(name), P.bl_rna.properties[name].is_hidden)
ev = draw(ui._SessionMixin)
check("session: auto-summarize switch gone, Summarize Now kept",
      not any(e[0] == "prop" and e[1] == "auto_compact" for e in ev)
      and any(e[0] == "operator" and e[1] == "Summarize Now" for e in ev))
P.model_id = 'CUSTOM'
check("custom model field under the picker", any(e[0] == "prop" and e[1] == "custom_model" for e in draw()))
P.model_id = 'latest'

# Upgrade: hidden settings with old non-default values are reset once; visible choices are kept
P.provider = 'CLAUDE'
P.history_turns = 3
P.max_steps = 2
P.send_images = False
P.defaults_version = 2
prefs_mod.apply_new_defaults(P)
check("upgrade: hidden settings back to defaults", (P.history_turns, P.max_steps) == (20, 12),
      (P.history_turns, P.max_steps))
check("upgrade: visible choices kept", P.provider == 'CLAUDE' and P.send_images is False, (P.provider, P.send_images))
check("upgrade: runs only once", prefs_mod.apply_new_defaults(P) is False)
P.provider = 'CODEX'
P.send_images = True
check("history label explains itself", P.bl_rna.properties["history_turns"].name == "History Turns Sent")

S.clear()
mainthread.stop()
print("\nFAILS:", fails or "none")

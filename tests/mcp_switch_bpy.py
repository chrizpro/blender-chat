"""Use MCP Server on/off against a running MCP server (start it with start-blender-mcp.cmd first).
    python -I tests/mcp_switch_bpy.py "<project folder>" """
import os, shutil, sys, tempfile, time, types
SRC = sys.argv[1]
import bpy, addon_utils
tmp = tempfile.mkdtemp(prefix="bc_mcp_")
shutil.copytree(os.path.join(SRC, "blender_chat"), os.path.join(tmp, "blender_chat"))
sys.path.insert(0, tmp)
addon_utils.enable("blender_chat", default_set=True, handle_error=None)
import blender_chat
from blender_chat import mainthread, prefs, tools, ui
fails = []
def check(n, c, d=""):
    print(("PASS " if c else "FAIL ") + n, "" if c else d)
    if not c: fails.append(n)
def pump(s):
    end = time.time() + s
    while time.time() < end: mainthread._pump(); time.sleep(0.03)
def settle():
    end = time.time() + 20
    pump(0.2)
    while (ui._mcp_refreshing or ui._mcp_again) and time.time() < end: pump(0.1)
    pump(0.2)
bpy.context.preferences.system.use_online_access = True
P = prefs.get_prefs()
P.use_mcp = False
blender_chat._late_init(); settle()
mcp_names = lambda: [s.name for s in tools.all_tools() if s.source == "mcp"]
P.use_mcp = True; settle()
print("status on:", tools.mcp_status())
if not mcp_names():
    print("SKIP: MCP server not reachable at", P.mcp_url); sys.exit(0)
check("on: server tools listed", len(mcp_names()) > 5, mcp_names())
for t in P.tool_toggles:
    if t.name == "render_viewport_to_path": t.enabled = True
check("on: enabled server tool offered to the model", "render_viewport_to_path" in [s.name for s in prefs.enabled_specs(P)])
P.use_mcp = False
check("off: not offered to the model immediately", not [s for s in prefs.enabled_specs(P) if s.source == "mcp"])
settle()
check("off: server tools gone from the list", mcp_names() == [], mcp_names())
check("off: status says disabled", tools.mcp_status() == "MCP disabled", tools.mcp_status())
events = []
class L:
    def __getattr__(self, n):
        if n == "label": return lambda **k: events.append(k.get("text", ""))
        if n == "prop": return lambda data, attr, **k: events.append(getattr(data, "name", attr) if attr == "enabled" else attr)
        return lambda *a, **k: L()
    def __setattr__(self, n, v): pass
ctx = types.SimpleNamespace(region=types.SimpleNamespace(width=320), preferences=bpy.context.preferences,
                            window_manager=bpy.context.window_manager, scene=bpy.context.scene)
ui._ToolsMixin.draw(types.SimpleNamespace(layout=L()), ctx)
check("off: Tools panel shows no server tools", not any(x in events for x in ("render_viewport_to_path", "jump_to_tab_by_name")),
      [e for e in events if "jump" in e or "render" in e])
P.use_mcp = True; P.use_mcp = False; P.use_mcp = True  # rapid flips while a refresh is running
settle()
check("rapid flips end on: tools back", len(mcp_names()) > 5, tools.mcp_status())
check("toggle remembered across off/on", "render_viewport_to_path" in [s.name for s in prefs.enabled_specs(P)])
# Run Scripts With: MCP server, while Use MCP Server is off -> scripts still run (here), no crash.
import threading
def on_worker(fn, *a):
    box = {}; t = threading.Thread(target=lambda: box.update(r=fn(*a)), daemon=True); t.start()
    while t.is_alive(): mainthread._pump(); time.sleep(0.02)
    return box["r"]
spec = [s for s in tools.all_tools() if s.name == "execute_script"][0]
P.script_backend = 'MCP'
P.use_mcp = False; settle()
r = on_worker(tools.run_tool, spec, {"code": "result = {'ran': 'here'}"}, prefs.snapshot_settings(P), mainthread.call)
check("MCP off + backend MCP: script runs locally", not r.is_error and "here" in r.text, r.text)
events.clear()
ui._ToolsMixin.draw(types.SimpleNamespace(layout=L()), ctx)
check("MCP off + backend MCP: hint shown", "MCP is off: scripts run in this add-on" in events)
P.use_mcp = True; settle()
r = on_worker(tools.run_tool, spec, {"code": "result = {'ran': 'remote'}"}, prefs.snapshot_settings(P), mainthread.call)
print("MCP on + backend MCP ->", r.is_error, r.text[:160].replace(chr(10), " | "))
check("MCP on + backend MCP: script goes to the server (no local crash)", "crashed" not in r.text, r.text)
P.script_backend = 'LOCAL'
mainthread.stop()
print("\nFAILS:", fails or "none")

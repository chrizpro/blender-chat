"""Real-bpy smoke test. Run with a Python that has the bpy wheel (pip install bpy==5.2.*):
    python -I tests/smoke_bpy.py "<project folder>"            # offline checks
    python -I tests/smoke_bpy.py "<project folder>" --live     # + live Codex turns: add a cube, "make it red" (Fresh)
    python -I tests/smoke_bpy.py "<project folder>" --live --remember   # Remember mode + image attachment
Live runs use your Codex login and a little of its usage."""
import os
import shutil
import sys
import tempfile
import time

SRC = sys.argv[1]
LIVE = "--live" in sys.argv

import bpy  # noqa: E402
import addon_utils  # noqa: E402

tmp = tempfile.mkdtemp(prefix="bc_addons_")
shutil.copytree(os.path.join(SRC, "blender_chat"), os.path.join(tmp, "blender_chat"))
sys.path.insert(0, tmp)
mod = addon_utils.enable("blender_chat", default_set=True, handle_error=None)
print("enabled:", mod is not None)

import blender_chat  # noqa: E402
from blender_chat import chat_state, mainthread, prefs, scene_context, session_glue, ui  # noqa: E402
from blender_chat.tools import inprocess  # noqa: E402

fails = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name, "" if cond else detail)
    if not cond:
        fails.append(name)


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        mainthread._pump()
        time.sleep(0.05)


def pump_until_idle(limit=400):
    end = time.time() + limit
    while time.time() < end and chat_state.STATE.busy:
        mainthread._pump()
        time.sleep(0.05)
    pump(0.3)


pump(1.0)
blender_chat._late_init()
p = prefs.get_prefs()
check("prefs exist", p is not None)
check("migrated to Codex + latest + remember", (p.provider, p.model_id, p.session_mode) == ("CODEX", "latest", "REMEMBER"),
      (p.provider, p.model_id, p.session_mode))
time.sleep(8)  # background model refresh + login check
pump(0.5)
print("resolved model:", prefs.resolved_model(p), " login:", chat_state.STATE.login)
check("latest resolves to a real model id", prefs.resolved_model(p) not in ("latest", "", "default"))
check("enum shows Latest", p.model_choice == "latest", p.model_choice)
p.effort = 'ultra'
print("effort ultra ->", prefs.effective_effort(p))
p.effort = 'xhigh'
check("xhigh kept for codex", prefs.effective_effort(p)[0] == "xhigh", prefs.effective_effort(p))
p.provider = 'CLAUDE'
check("provider switch picks claude default", p.model_id == "claude-sonnet-5-5", p.model_id)
p.effort = 'ultra'
check("claude ultra -> max", prefs.effective_effort(p)[0] == "max")
p.provider = 'CODEX'
p.effort = 'low'
items = prefs._model_items(p, None)
p.model_choice = items[2][0]
check("model pick stored as id", p.model_id == items[2][0], (p.model_id, items[2]))
p.model_id = "latest"
s = prefs.snapshot_settings(p)
check("snapshot has compact limit and scene flag", s["compact_tokens"] > 0 and s["scene_context"] is True, s)

# Real execute_script with change tracking
for o in list(bpy.data.objects):
    bpy.data.objects.remove(o)
seen = []
inprocess.CHANGE_HOOK[0] = seen.append
r = inprocess.execute_script({"code": "import bpy\nbpy.ops.mesh.primitive_cube_add()\n"})
check("script reports created cube", "scene changes: created Cube (mesh)" in r.text, r.text)
code = ("import bpy\nm=bpy.data.materials.new('Red')\nm.use_nodes=True\n"
        "m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value=(1,0,0,1)\n"
        "bpy.data.objects['Cube'].data.materials.append(m)\n")
r = inprocess.execute_script({"code": code})
check("script reports material change", "modified Cube (material)" in r.text, r.text)
r = inprocess.execute_script({"code": "import bpy\nbpy.data.materials['Red'].node_tree.nodes['Principled BSDF']"
                                       ".inputs['Base Color'].default_value=(0,0,1,1)\n"})
check("recolor of shared material detected", "modified Cube (material)" in r.text, r.text)
r = inprocess.execute_script({"code": "import bpy\nbpy.data.objects['Cube'].name='Box'\n"})
check("rename detected", "renamed Cube -> Box" in r.text, r.text)
r = inprocess.execute_script({"code": "x = 1"})
check("no-op script reports no changes", "scene changes" not in r.text, r.text)
inprocess.CHANGE_HOOK[0] = chat_state.STATE.record_changes
check("brief computed", "active object:" in session_glue.scene_brief(), session_glue.scene_brief())

# Transcript archive round trip (session store in a temp folder)
from blender_chat import sessions  # noqa: E402
st = sessions.SessionStore(tempfile.mkdtemp())
sid = sessions.new_id()
st.append_archive(sid, [{"role": "user", "text": "old"}])
check("archive append/load", st.load_archive(sid) == [{"role": "user", "text": "old"}])
st.delete_archive(sid)
check("archive delete", st.load_archive(sid) == [])

if LIVE:
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    p.session_mode = 'REMEMBER' if '--remember' in sys.argv else 'FRESH'
    p.ask_before_run = False
    p.effort = 'low'
    S = chat_state.STATE
    S.clear()

    def send(text):
        settings = prefs.snapshot_settings(p)
        specs = prefs.enabled_specs(p)
        brief = session_glue.scene_brief()
        print("\n--- brief sent ---\n" + brief)
        t0 = time.time()
        ok = S.send(text, settings, specs, brief)
        pump_until_idle()
        print("--- turn took {:.1f}s".format(time.time() - t0))
        return ok

    send("Add a cube at the origin.")
    for e in S.entries:
        print(" ", e.get("role"), e.get("kind", ""), (e.get("text") or e.get("name") or "")[:200], e.get("changes", ""))
    cubes = [o for o in bpy.data.objects if o.type == 'MESH']
    check("live: a mesh was created", len(cubes) == 1, [o.name for o in bpy.data.objects])
    send("Make it red.")
    for e in S.entries[-6:]:
        print(" ", e.get("role"), e.get("kind", ""), (e.get("text") or e.get("name") or "")[:200], e.get("changes", ""))
    if cubes:
        cube = bpy.data.objects.get(cubes[0].name) or cubes[0]
        mats = [s.material for s in cube.material_slots if s.material]
        color = None
        if mats:
            m = mats[0]
            node = m.node_tree.nodes.get("Principled BSDF") if m.use_nodes and m.node_tree else None
            color = tuple(node.inputs["Base Color"].default_value) if node else tuple(m.diffuse_color)
        print("cube material color:", color)
        check("live: 'it' resolved to the cube and it is red",
              color is not None and color[0] > 0.5 and color[1] < 0.3 and color[2] < 0.3, color)
    if '--remember' in sys.argv:
        from blender_chat import attachments
        img = bpy.data.images.new("swatch", 64, 64)
        img.pixels = [0.0, 1.0, 0.0, 1.0] * (64 * 64)
        png = os.path.join(tempfile.mkdtemp(), "swatch.png")
        img.filepath_raw = png
        img.file_format = 'PNG'
        img.save()
        S.add_attachment(attachments.from_file(png, 512), 4)
        print("cli session before image turn:", S.cli_sessions["CODEX"])
        send("Change the cube's color to match the color in this image.")
        for e in S.entries[-4:]:
            print(" ", e.get("role"), e.get("kind", ""), (e.get("text") or e.get("name") or "")[:200], e.get("changes", ""))
        m = [s.material for s in cube.material_slots if s.material][0]
        node = m.node_tree.nodes.get("Principled BSDF")
        col = tuple(node.inputs["Base Color"].default_value)
        print("color after image turn:", col)
        check("live: image understood (cube is green)", col[1] > 0.5 and col[0] < 0.3 and col[2] < 0.3, col)
    print("usage:", S.usage, "context:", S.context)

mainthread.stop()
print("\nFAILS:", fails or "none")

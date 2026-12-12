"""Draws every panel against a fake layout in many chat states (catches bad property/operator names and crashes).
Run with a Python that has the bpy wheel:  python -I tests/draw_check.py "<project folder>" """
import os
import shutil
import sys
import tempfile
import types

SRC = sys.argv[1]
import bpy  # noqa: E402
import addon_utils  # noqa: E402

tmp = tempfile.mkdtemp(prefix="bc_draw_")
shutil.copytree(os.path.join(SRC, "blender_chat"), os.path.join(tmp, "blender_chat"))
sys.path.insert(0, tmp)
addon_utils.enable("blender_chat", default_set=True, handle_error=None)
from blender_chat import chat_state, prefs as prefs_mod, ui  # noqa: E402

errors = []
labels = []
ops = []


class L:
    """Fake UILayout: every container call returns another L; prop() checks the property exists."""
    def __getattr__(self, name):
        if name in ("row", "column", "box", "split", "grid_flow", "column_flow"):
            return lambda *a, **k: L()
        if name == "prop":
            def prop(data, attr, **k):
                if not hasattr(data, attr):
                    errors.append("missing property {!r} on {!r}".format(attr, data))
            return prop
        if name == "label":
            return lambda **k: labels.append(k.get("text", ""))
        if name == "operator":
            def op(idname, **k):
                mod, _, fn = idname.partition(".")
                if not hasattr(getattr(bpy.ops, mod), fn):
                    errors.append("unknown operator " + idname)
                ops.append((idname, k.get("text")))
                return types.SimpleNamespace()
            return op
        return lambda *a, **k: L()

    def __setattr__(self, name, value):
        pass


ctx = types.SimpleNamespace(
    region=types.SimpleNamespace(width=320, type='UI'), area=types.SimpleNamespace(type='VIEW_3D'),
    preferences=types.SimpleNamespace(system=types.SimpleNamespace(ui_scale=1.0),
                                      addons=bpy.context.preferences.addons), window_manager=bpy.context.window_manager, scene=bpy.context.scene,
)
prefs = prefs_mod.get_prefs()
S = chat_state.STATE


def render(tag):
    for mixin in (ui._MainMixin, ui._UsageMixin, ui._SessionMixin, ui._SettingsMixin, ui._ToolsMixin):
        panel = types.SimpleNamespace(layout=L())
        try:
            mixin.draw(panel, ctx)
            if hasattr(mixin, "draw_header"):
                mixin.draw_header(panel, ctx)
        except Exception as ex:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            errors.append("{:s}/{:s}: {!r}".format(tag, mixin.__name__, ex))


from blender_chat.providers import codex_models  # noqa: E402
codex_models.set_cache_dir(os.path.join(bpy.utils.user_resource('CONFIG'), "blender_chat"))
render("empty")
S.entries = [
    {"role": "user", "text": "add a cube", "usage": {"input": 10, "output": 5}, "elapsed": 3.0,
     "changes": {"created": ["Cube (mesh)"], "modified": {"Light": ["location"]}}},
    {"role": "note", "kind": "tool", "name": "execute_script", "state": "done", "args": {"code": "x=1"}},
    {"role": "assistant", "text": "Added a cube.", "tool_calls": [], "raw": None},
    {"role": "user", "text": "make it red", "usage": {}},
    {"role": "note", "kind": "auth", "text": "Your Codex login has expired or is missing.", "provider": "CODEX"},
]
render("auth")
print("auth turn ops:", [o for o in ops if o[0] in ("blender_chat.cli_login", "blender_chat.retry")][-2:])
S.entries[-1] = {"role": "note", "kind": "error", "text": "network down"}
render("error")
S.entries.pop()
S.login["CODEX"] = {"ok": False, "detail": "Not logged in"}
ops.clear()
render("banner")
print("banner shows Log in:", any(o[0] == "blender_chat.cli_login" for o in ops))
S.login["CODEX"] = {"ok": False, "detail": "", "waiting": True}
render("waiting")
S.login["CODEX"] = {"ok": False, "detail": "", "missing": True}
render("missing")
S.login["CODEX"] = {"ok": True}
S.context = {"tokens": 400000, "window": 475000}
prefs.effort = 'ultra'
prefs.model_id = 'gpt-6-luna'  # supports up to max
labels.clear()
render("long")
print("effort note:", [x for x in labels if "not supported" in x])
print("long chat hint:", [x for x in labels if "Long chat" in x or "Context is large" in x])
S.view_turn = 0
labels.clear()
render("view-first")
print("changes line:", [x for x in labels if x.startswith("Changed:")])
prefs.auto_compact = False
render("long-noauto")
prefs.session_mode = 'FRESH'
render("fresh")
prefs.provider = 'CLAUDE'
render("claude")
prefs.model_id = 'CUSTOM'
render("custom")
print("\nERRORS:", errors or "none")

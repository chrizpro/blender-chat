"""Live Codex check of the settings most likely to surprise: Send Images off, and History Turns Sent on the CLI.
Uses your Codex login and a little usage (4 short low-effort turns).
    python -I tests/live_settings_bpy.py "<project folder>" """
import os
import shutil
import sys
import tempfile
import time

SRC = sys.argv[1]
import bpy  # noqa: E402
import addon_utils  # noqa: E402

tmp = tempfile.mkdtemp(prefix="bc_live_")
shutil.copytree(os.path.join(SRC, "blender_chat"), os.path.join(tmp, "blender_chat"))
sys.path.insert(0, tmp)
addon_utils.enable("blender_chat", default_set=True, handle_error=None)
import blender_chat  # noqa: E402
from blender_chat import attachments, chat_state, mainthread, prefs, session_glue  # noqa: E402
from blender_chat.providers import cli  # noqa: E402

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


pump(1.0)
blender_chat._late_init()
time.sleep(6)
pump(0.5)
P = prefs.get_prefs()
S = chat_state.STATE
P.ask_before_run = False
P.effort = 'low'
P.session_mode = 'REMEMBER'

sent = []
real_codex = cli.run_codex


def spy(settings, system, prompt, bridge_url, session, *a, **k):
    images = a[3] if len(a) > 3 else k.get("images", ())
    sent.append({"resumed": session.get("id"), "images": len(images), "prompt": prompt})
    return real_codex(settings, system, prompt, bridge_url, session, *a, **k)


cli.run_codex = spy


def send(text):
    t0 = time.time()
    S.send(text, prefs.snapshot_settings(P), prefs.enabled_specs(P), session_glue.scene_brief())
    end = time.time() + 300
    while S.busy and time.time() < end:
        mainthread._pump()
        time.sleep(0.05)
    pump(0.3)
    answer = [e.get("text", "") for e in S.entries if e["role"] == "assistant"]
    print("  [{:.0f}s] {:s} -> {:s}".format(time.time() - t0, text[:50], (answer[-1] if answer else "")[:160]))
    return answer[-1] if answer else ""


# 1) Images off: attach a solid green image, ask its colour. The model must not see it.
img = bpy.data.images.new("swatch", 64, 64)
img.pixels = [0.0, 1.0, 0.0, 1.0] * (64 * 64)
png = os.path.join(tempfile.mkdtemp(), "swatch.png")
img.filepath_raw, img.file_format = png, 'PNG'
img.save()
S.clear()
S.add_attachment(attachments.from_file(png, 512), 4)
P.send_images = False
reply = send("What single colour fills the attached image? If you cannot see any image, reply exactly NO IMAGE.")
check("live images off: nothing passed to Codex", sent[-1]["images"] == 0, sent[-1])
check("live images off: model saw no image", "green" not in reply.lower(), reply)
P.send_images = True

# 2) History Turns Sent = 2 on the CLI: the 3rd message must start a fresh Codex session with a recap.
S.clear()
sent.clear()
P.history_turns = 2
send("Remember the code word PELICAN. Reply OK.")
send("Reply OK again.")
reply = send("What was the code word? One word.")
check("live history 2: third turn started a fresh session", [bool(s["resumed"]) for s in sent] == [False, True, False],
      [bool(s["resumed"]) for s in sent])
check("live history 2: recap kept the code word", "pelican" in reply.lower(), reply)
P.history_turns = 20

mainthread.stop()
print("\nFAILS:", fails or "none")

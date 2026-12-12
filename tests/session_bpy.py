"""Everything about sessions, in real Blender (bpy wheel) with live Codex turns, across a real restart.

    python -I tests/session_bpy.py "<project folder>"

Runs phase A and phase B as two separate processes (B = Blender restarted) sharing a throwaway config folder,
so your real chats are untouched. Uses ~25 short low-effort Codex turns.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

SRC = sys.argv[1]
PHASE = sys.argv[sys.argv.index("--phase") + 1] if "--phase" in sys.argv else None
WORK = sys.argv[sys.argv.index("--work") + 1] if "--work" in sys.argv else None

if PHASE is None:  # driver: run A, then B in a new process (a Blender restart)
    work = tempfile.mkdtemp(prefix="bc_session_")
    env = dict(os.environ, BLENDER_USER_CONFIG=os.path.join(work, "config"))
    fails = 0
    for phase in ("A", "B"):
        print("\n######## phase {:s} ({:s})".format(phase, "first Blender run" if phase == "A" else "after restart"),
              flush=True)
        out = subprocess.run([sys.executable, "-u", "-I", __file__, SRC, "--phase", phase, "--work", work], env=env)
        fails += out.returncode
    print("\nALL PHASES:", "FAILS" if fails else "no failures")
    sys.exit(1 if fails else 0)

import bpy  # noqa: E402
import addon_utils  # noqa: E402

addons = os.path.join(WORK, "addons")
if not os.path.isdir(addons):
    shutil.copytree(os.path.join(SRC, "blender_chat"), os.path.join(addons, "blender_chat"))
sys.path.insert(0, addons)
addon_utils.enable("blender_chat", default_set=True, handle_error=None)
import blender_chat  # noqa: E402
from blender_chat import chat_state, mainthread, prefs, session_glue, ui  # noqa: E402
from blender_chat.providers import cli  # noqa: E402

fails = []
FILE1 = os.path.join(WORK, "lamp.blend")
FILE2 = os.path.join(WORK, "lamp_copy_saveas.blend")
FILE3 = os.path.join(WORK, "lamp_copy_explorer.blend")
STATEFILE = os.path.join(WORK, "phaseA.json")


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name, "" if cond else str(detail)[:400], flush=True)
    if not cond:
        fails.append(name)


def pump(seconds):
    end = time.time() + seconds
    while time.time() < end:
        mainthread._pump()
        time.sleep(0.03)


pump(0.5)
blender_chat._late_init()
time.sleep(5)
pump(0.5)
P = prefs.get_prefs()
S = chat_state.STATE
P.ask_before_run = False
P.effort = 'low'
P.auto_compact = True
print("config dir:", bpy.utils.user_resource('CONFIG'))

sent = []
real_codex = cli.run_codex


def spy(settings, system, prompt, url, session, *a, **k):
    sent.append({"resumed": session.get("id"), "prompt": prompt, "system": system})
    out = real_codex(settings, system, prompt, url, session, *a, **k)
    sent[-1]["thread"] = session.get("id")
    return out


cli.run_codex = spy


def say(text):
    session_glue.ensure_id()
    S.send(text, prefs.snapshot_settings(P), prefs.enabled_specs(P), session_glue.scene_brief())
    end = time.time() + 300
    while S.busy and time.time() < end:
        mainthread._pump()
        time.sleep(0.05)
    pump(0.3)
    answers = [e.get("text", "") for e in S.entries if e["role"] == "assistant"]
    reply = answers[-1] if answers else ""
    print("   > {:s}\n   < {:s}".format(text[:70], " ".join(reply.split())[:140]), flush=True)
    return reply


def knows(reply, word):
    return word.lower() in reply.lower()


def users():
    return [e["text"] for e in S.entries if e["role"] == "user"]


def notes_of(kind=None):
    return [e.get("text", "") for e in S.entries if e["role"] == "note" and (kind is None or e.get("kind") == kind)]


def session_files():
    base = os.path.join(bpy.utils.user_resource('CONFIG'), "blender_chat", "sessions")
    return sorted(f for f in os.listdir(base) if f.endswith(".json")) if os.path.isdir(base) else []


ASK = "What was the code word I told you earlier? Reply with just the word, or NONE if you were not told one."

if PHASE == "A":
    bpy.ops.wm.read_homefile(use_empty=False)
    pump(0.3)

    # --- No memory ------------------------------------------------------------------------------------------
    P.session_mode = 'NONE'
    S.clear()
    sent.clear()
    say("The code word is PELICAN. Reply OK.")
    reply = say(ASK)
    check("no memory: model does not know the earlier code word", not knows(reply, "pelican"), reply)
    check("no memory: nothing from earlier messages in what was sent",
          "PELICAN" not in sent[-1]["prompt"] and "[Earlier" not in sent[-1]["prompt"], sent[-1]["prompt"])
    check("no memory: a new model session every message", [s["resumed"] for s in sent] == [None, None])
    check("no memory: no 'recent changes' hints", "recent changes" not in sent[-1]["prompt"])

    # --- Recap of last 2 messages -----------------------------------------------------------------------------
    P.session_mode = 'FRESH'
    S.clear()
    sent.clear()
    say("The code word is FALCON. Reply OK.")
    reply = say(ASK)
    check("recap: recalls a word from 1 message ago", knows(reply, "falcon"), reply)
    say("Reply OK.")
    say("Reply OK.")
    reply = say(ASK)
    check("recap: forgets a word from 4 messages ago", not knows(reply, "falcon"), reply)
    check("recap: a new model session every message", all(s["resumed"] is None for s in sent))

    # --- Switching mode mid-chat takes effect on the next message (no restart) --------------------------------
    P.session_mode = 'RUN'
    S.clear()
    sent.clear()
    say("The code word is HERON. Reply OK.")
    reply = say(ASK)
    check("remember while open: recalls the word", knows(reply, "heron"), reply)
    check("remember while open: second message resumes the model session",
          sent[1]["resumed"] is not None and sent[1]["resumed"] == sent[0]["thread"], sent)
    P.session_mode = 'NONE'
    reply = say(ASK)
    check("switch to no memory mid-chat: forgets immediately (no restart)", not knows(reply, "heron"), reply)
    check("switch to no memory mid-chat: new model session", sent[-1]["resumed"] is None)
    P.session_mode = 'RUN'
    say(ASK)
    check("switch back to remember: new model session seeded with the transcript",
          sent[-1]["resumed"] is None and "HERON" in sent[-1]["prompt"], sent[-1])
    run_files_before = session_files()

    # --- Remember per .blend: unsaved -> saved, notes, copy, file switching ----------------------------------
    P.session_mode = 'REMEMBER'
    bpy.ops.wm.read_homefile(use_empty=False)
    pump(0.3)
    check("new file: empty chat", S.entries == [], users())
    check("remember while open: nothing written to disk", run_files_before == [] or all(
        "HERON" not in open(os.path.join(bpy.utils.user_resource('CONFIG'), "blender_chat", "sessions", f),
                            encoding="utf-8").read() for f in run_files_before))
    sent.clear()
    say("The code word is OTTER. Reply OK.")
    check("unsaved file: chat not written to disk yet", not any(
        "OTTER" in open(os.path.join(bpy.utils.user_resource('CONFIG'), "blender_chat", "sessions", f),
                        encoding="utf-8").read() for f in session_files()))
    S.add_note("Units are centimetres")
    bpy.context.preferences.filepaths.use_file_compression = False  # so the bytes can be searched below
    bpy.ops.wm.save_as_mainfile(filepath=FILE1)
    pump(0.3)
    sid1 = session_glue.read_scene_id()
    check("saved: session id stored in the .blend", bool(sid1), sid1)
    check("saved: session file written", (sid1 + ".json") in session_files(), session_files())
    reply = say("Reply OK.")
    stored = session_glue.store().load(sid1)
    check("saved: transcript and note on disk", "OTTER" in json.dumps(stored) and "centimetres" in json.dumps(stored))
    with open(FILE1, "rb") as fh:
        raw = fh.read()
    check("the .blend holds no chat text (only the id)", b"OTTER" not in raw and sid1.encode() in raw)
    thread1 = S.cli_sessions["CODEX"].get("id")

    # Save As a new name: forks
    bpy.ops.wm.save_as_mainfile(filepath=FILE2)
    pump(0.3)
    sid2 = session_glue.read_scene_id()
    check("save as: new session id", sid2 and sid2 != sid1, (sid1, sid2))
    check("save as: user told, model memory reset", any("copy" in n for n in notes_of())
          and not S.cli_sessions["CODEX"].get("id"))
    check("save as: transcript kept", any("OTTER" in u for u in users()))

    # Switch back to the first file: its own chat and model session come back
    bpy.ops.wm.open_mainfile(filepath=FILE1)
    pump(0.3)
    check("reopen first file: its session id", session_glue.read_scene_id() == sid1)
    check("reopen first file: its transcript", any("OTTER" in u for u in users()), users())
    check("reopen first file: its model session", S.cli_sessions["CODEX"].get("id") == thread1,
          (S.cli_sessions, thread1))
    check("reopen first file: no fork note", not any("copy" in n for n in notes_of()))

    FILE4 = os.path.join(WORK, "lamp_savecopy.blend")
    bpy.ops.wm.save_as_mainfile(filepath=FILE4, copy=True)
    pump(0.3)
    check("save copy: open file keeps its session id", session_glue.read_scene_id() == sid1
          and S.session.get("id") == sid1, (session_glue.read_scene_id(), S.session))
    check("save copy: open file keeps its model session", S.cli_sessions["CODEX"].get("id") == thread1)

    # The user's report: chat in "Recap" mode on an unsaved file, switch to Remember, Save As, reopen -> chat lost.
    # (Recap messages carry no session id, and the save checked the mode of the last message, not the current one.)
    FILE5 = os.path.join(WORK, "recap_then_remember.blend")
    bpy.ops.wm.read_homefile(use_empty=False)
    pump(0.3)
    P.session_mode = 'FRESH'
    say("I am 38 years old. Reply OK.")
    P.session_mode = 'REMEMBER'
    bpy.ops.wm.save_as_mainfile(filepath=FILE5)
    pump(0.3)
    sid5 = session_glue.read_scene_id()
    check("recap chat, then Remember + Save As: session id stored", bool(sid5), sid5)
    check("recap chat, then Remember + Save As: transcript on disk",
          bool(sid5) and "38 years" in json.dumps(session_glue.store().load(sid5) or {}))
    bpy.ops.wm.read_homefile(use_empty=False)
    pump(0.3)
    bpy.ops.wm.open_mainfile(filepath=FILE5)
    pump(0.3)
    check("recap chat, then Remember + Save As: reopening shows the chat", any("38 years" in u for u in users()),
          users())
    reply = say("How old did I say I am? Reply with just the number.")
    check("recap chat, then Remember + Save As: the model is told the earlier chat", "38" in reply, reply)
    bpy.ops.wm.open_mainfile(filepath=FILE1)
    pump(0.3)

    shutil.copyfile(FILE1, FILE3)  # copied in Explorer while Blender is closed
    with open(STATEFILE, "w") as fh:
        json.dump({"sid1": sid1, "sid2": sid2, "thread1": thread1}, fh)

if PHASE == "B":
    with open(STATEFILE) as fh:
        a = json.load(fh)
    # Remember while open: gone after restart
    P.session_mode = 'RUN'
    bpy.ops.wm.read_homefile(use_empty=False)
    pump(0.3)
    check("after restart, remember-while-open chat is gone", not any("HERON" in u for u in users()), users())

    P.session_mode = 'REMEMBER'
    bpy.ops.wm.open_mainfile(filepath=FILE1)
    pump(0.3)
    check("after restart: transcript restored", any("OTTER" in u for u in users()), users())
    check("after restart: project note restored", "Units are centimetres" in S.notes, S.notes)
    check("after restart: same model session id", S.cli_sessions["CODEX"].get("id") == a["thread1"],
          (S.cli_sessions, a["thread1"]))
    sent.clear()
    reply = say(ASK)
    check("after restart: model remembers (resumed session)", knows(reply, "otter"), reply)
    check("after restart: the stored model session was resumed", sent[-1]["resumed"] == a["thread1"], sent[-1])

    # Copied outside Blender: forks on open
    bpy.ops.wm.open_mainfile(filepath=FILE3)
    pump(0.3)
    sid3 = session_glue.read_scene_id()
    check("copy made in Explorer: forks on open", sid3 not in (a["sid1"], None), sid3)
    check("copy made in Explorer: user told", any("copy" in n for n in notes_of()), notes_of())
    check("copy made in Explorer: transcript kept", any("OTTER" in u for u in users()))

    # The Save As copy still has its own session
    bpy.ops.wm.open_mainfile(filepath=FILE2)
    pump(0.3)
    check("save-as copy keeps its own session after restart", session_glue.read_scene_id() == a["sid2"],
          (session_glue.read_scene_id(), a["sid2"]))
    check("save-as copy: no second fork on reopen", not any("looks like a copy" in n for n in notes_of()), notes_of())
    check("save-as copy: transcript there", any("OTTER" in u for u in users()))

    # The Save Copy file has its own session with the transcript, and no model memory of its own yet
    bpy.ops.wm.open_mainfile(filepath=os.path.join(WORK, "lamp_savecopy.blend"))
    pump(0.3)
    sid4 = session_glue.read_scene_id()
    check("save copy file: own session id", sid4 not in (a["sid1"], a["sid2"], None), sid4)
    check("save copy file: transcript there, no fork note", any("OTTER" in u for u in users())
          and not any("copy" in n for n in notes_of()), (users(), notes_of()))
    check("save copy file: fresh model memory", not S.cli_sessions["CODEX"].get("id"))

    # Expired model session: recovers with a recap
    bpy.ops.wm.open_mainfile(filepath=FILE1)
    pump(0.3)
    S.cli_sessions["CODEX"] = {"id": "019b0000-0000-7000-8000-000000000000", "turns": 1}
    reply = say(ASK)
    check("expired model session: user told", any("expired" in n for n in notes_of()), notes_of())
    check("expired model session: recovered from recap", knows(reply, "otter"), reply)

    # Summarize Now
    sent.clear()
    S.compact_requested = True
    reply = say(ASK)
    check("summarize now: next message starts a new model session", sent[-1]["resumed"] is None, sent[-1])
    check("summarize now: summary carries the facts", knows(reply, "otter"), reply)
    check("summarize now: user told", any("summary" in n for n in notes_of()))

    # Transcript
    text = session_glue.transcript_text()
    check("transcript has the whole conversation", "OTTER" in text and "=== Assistant ===" in text)

    # Notes: remove, persists
    S.add_note("Temporary note")
    S.remove_note(S.notes.index("Temporary note"))
    session_glue.persist_now()
    check("removed note stays removed on disk", "Temporary note" not in json.dumps(session_glue.store().load(a["sid1"])))

    # New Session: clears chat + model memory, keeps notes, persists
    session_glue.new_session()
    check("new session: chat cleared", S.entries == [])
    check("new session: model memory cleared", not S.cli_sessions["CODEX"].get("id"))
    check("new session: notes kept", "Units are centimetres" in S.notes)
    data = session_glue.store().load(a["sid1"])
    check("new session: saved as empty", not data.get("entries") and "centimetres" in json.dumps(data))
    sent.clear()
    reply = say(ASK)
    check("new session: model has forgotten", not knows(reply, "otter"), reply)
    check("new session: project notes still reach the model", "centimetres" in sent[-1]["system"])

mainthread.stop()
print("\nFAILS ({:s}):".format(PHASE), fails or "none", flush=True)
sys.exit(1 if fails else 0)
